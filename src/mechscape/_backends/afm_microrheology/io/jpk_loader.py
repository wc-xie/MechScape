"""
Self-contained JPK force-map loader for AFM microrheology data.

Reads .jpk-force-map ZIP archives directly, without depending on
the tools/mechscape._backends.jpkreader package. Handles the full 10-segment microrheology
protocol: extend → pause → retract(s) → pause → modulation(×N) → retract.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from struct import unpack
from typing import Dict, List, Optional, Tuple
from zipfile import ZipFile

import numpy as np


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class ChannelConversion:
    """Holds encoder + calibration chain for one data channel."""
    name: str
    encoder_multiplier: float
    encoder_offset: float
    # Optional calibration steps applied after encoder (in order)
    # Each step: (multiplier, offset)
    calibration_chain: List[Tuple[float, float]] = field(default_factory=list)

    def apply(self, raw_ints: np.ndarray) -> np.ndarray:
        """Convert raw signed integers to physical units via the calibration chain."""
        values = raw_ints.astype(np.float64) * self.encoder_multiplier + self.encoder_offset
        for mult, off in self.calibration_chain:
            values = values * mult + off
        return values


@dataclass
class SegmentData:
    """Calibrated data for one measurement segment."""
    segment_id: int
    segment_type: str           # 'extend' | 'pause' | 'retract' | 'modulation'
    num_points: int
    duration: float             # seconds
    velocity: float             # m/s (ramp speed, 0 for pause/modulation)
    z_displacement: float       # m (ramp size)
    force_setpoint_raw: float   # raw setpoint value (V or N depending on slot)
    baseline_measured: bool
    baseline_volts: float       # measured baseline in volts

    # Modulation-specific (None for non-modulation segments)
    modulation_frequency: Optional[float] = None   # Hz
    modulation_amplitude: Optional[float] = None   # m

    # Physical data arrays (populated after loading)
    time: Optional[np.ndarray] = None          # seconds
    height: Optional[np.ndarray] = None        # piezo height, meters
    vdeflection: Optional[np.ndarray] = None   # vertical deflection, meters
    channels: Dict[str, np.ndarray] = field(default_factory=dict)
    control_mode: str = 'unknown'  # constant_force | constant_height | unknown
    control_type: str = ''
    pause_option: str = ''


@dataclass
class FileMetadata:
    """Instrument and calibration metadata extracted from the JPK file."""
    filepath: str
    filename: str                 # bare filename without path
    spring_constant: float        # N/m
    deflection_sensitivity: float # m/V
    x_center: float               # scan center X, m
    y_center: float               # scan center Y, m
    scan_size_x: float            # m
    scan_size_y: float            # m
    grid_i: int                   # number of points in X
    grid_j: int                   # number of points in Y
    total_curves: int
    num_segments: int
    # Raw conversion tables indexed by channel name
    channel_conversions: Dict[str, ChannelConversion] = field(default_factory=dict)


@dataclass
class ForceCurveData:
    """All segments for a single spatial position in a force map."""
    curve_index: int
    position_index: int
    x_pos: float   # meters
    y_pos: float   # meters
    segments: List[SegmentData] = field(default_factory=list)

    # ------- convenience segment accessors -------
    @property
    def extend_segments(self) -> List[SegmentData]:
        return [s for s in self.segments if s.segment_type == 'extend']

    @property
    def pause_segments(self) -> List[SegmentData]:
        return [s for s in self.segments if s.segment_type == 'pause']

    @property
    def modulation_segments(self) -> List[SegmentData]:
        return [s for s in self.segments if s.segment_type == 'modulation']

    @property
    def retract_segments(self) -> List[SegmentData]:
        return [s for s in self.segments if s.segment_type == 'retract']

    @property
    def extend(self) -> Optional[SegmentData]:
        segs = self.extend_segments
        return segs[0] if segs else None

    @property
    def final_retract(self) -> Optional[SegmentData]:
        """Last retract segment (the full pull-away)."""
        segs = self.retract_segments
        return segs[-1] if segs else None


# ---------------------------------------------------------------------------
# Helper: properties file parser
# ---------------------------------------------------------------------------

def _parse_properties(raw_bytes: bytes) -> Dict[str, str]:
    """Parse a Java .properties file (key=value, # comments) into a dict."""
    result = {}
    for line in raw_bytes.decode(errors='replace').splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if '=' in line:
            key, _, value = line.partition('=')
            result[key.strip()] = value.strip()
    return result


def _float(props: Dict[str, str], key: str, default: float = 0.0) -> float:
    v = props.get(key, str(default))
    try:
        return float(v)
    except (ValueError, TypeError):
        return default


def _int(props: Dict[str, str], key: str, default: int = 0) -> int:
    v = props.get(key, str(default))
    try:
        return int(float(v))
    except (ValueError, TypeError):
        return default


# ---------------------------------------------------------------------------
# Channel conversion builder
# ---------------------------------------------------------------------------

def _build_channel_conversions(shared_props: Dict[str, str]) -> Dict[str, ChannelConversion]:
    """
    Build ChannelConversion objects for each lcd-info channel.

    For vDeflection, the final physical unit we want is METERS (deflection in m).
    Conversion chain: raw_int → V (encoder) → m (distance conversion).

    For measuredHeight, unit is already meters in the nominal calibration.
    Chain: raw_int → absolute (m) → nominal (m).

    Returns a dict keyed by channel name.
    """
    # Find how many lcd-infos there are
    count = _int(shared_props, 'lcd-infos.count', 0)
    conversions: Dict[str, ChannelConversion] = {}

    for i in range(count):
        pref = f'lcd-info.{i}'
        channel_name = shared_props.get(f'{pref}.channel.name', '')
        if not channel_name:
            continue

        enc_mult = _float(shared_props, f'{pref}.encoder.scaling.multiplier', 1.0)
        enc_off  = _float(shared_props, f'{pref}.encoder.scaling.offset',     0.0)

        chain: List[Tuple[float, float]] = []

        if channel_name == 'vDeflection':
            # encoder → V, then distance conversion → m
            dist_mult = _float(shared_props,
                f'{pref}.conversion-set.conversion.distance.scaling.multiplier', 1.0)
            dist_off  = _float(shared_props,
                f'{pref}.conversion-set.conversion.distance.scaling.offset',     0.0)
            chain.append((dist_mult, dist_off))

        elif channel_name in ('height', 'measuredHeight', 'capacitiveSensorHeight'):
            # encoder → V (or absolute), then nominal calibration → m
            nom_mult = _float(shared_props,
                f'{pref}.conversion-set.conversion.nominal.scaling.multiplier', 1.0)
            nom_off  = _float(shared_props,
                f'{pref}.conversion-set.conversion.nominal.scaling.offset',     0.0)
            # For height there is also a calibrated step
            cal_defined = shared_props.get(
                f'{pref}.conversion-set.conversion.calibrated.defined', 'false')
            if cal_defined == 'true':
                cal_mult = _float(shared_props,
                    f'{pref}.conversion-set.conversion.calibrated.scaling.multiplier', 1.0)
                cal_off  = _float(shared_props,
                    f'{pref}.conversion-set.conversion.calibrated.scaling.offset',     0.0)
                chain.append((nom_mult, nom_off))
                chain.append((cal_mult, cal_off))
            else:
                chain.append((nom_mult, nom_off))

        conversions[channel_name] = ChannelConversion(
            name=channel_name,
            encoder_multiplier=enc_mult,
            encoder_offset=enc_off,
            calibration_chain=chain,
        )

    return conversions


def _get_spring_constant(shared_props: Dict[str, str]) -> float:
    """Extract spring constant (N/m) from vDeflection force conversion."""
    count = _int(shared_props, 'lcd-infos.count', 0)
    for i in range(count):
        pref = f'lcd-info.{i}'
        if shared_props.get(f'{pref}.channel.name') == 'vDeflection':
            return _float(shared_props,
                f'{pref}.conversion-set.conversion.force.scaling.multiplier', 0.0)
    return 0.0


def _get_deflection_sensitivity(shared_props: Dict[str, str]) -> float:
    """Deflection sensitivity in m/V from vDeflection distance conversion."""
    count = _int(shared_props, 'lcd-infos.count', 0)
    for i in range(count):
        pref = f'lcd-info.{i}'
        if shared_props.get(f'{pref}.channel.name') == 'vDeflection':
            return _float(shared_props,
                f'{pref}.conversion-set.conversion.distance.scaling.multiplier', 0.0)
    return 0.0


# ---------------------------------------------------------------------------
# Segment settings parser from global header
# ---------------------------------------------------------------------------

def _parse_global_segments(props: Dict[str, str],
                            prefix: str = 'force-scan-map.settings.force-settings'
                            ) -> Dict[int, Dict]:
    """
    Parse global segment settings from header.properties or index/N/header.properties.
    Returns dict[segment_index → segment_info_dict].
    """
    n_segs = _int(props, f'{prefix}.segments.size', 0)
    segments = {}
    for i in range(n_segs):
        sp = f'{prefix}.segment.{i}'
        style = props.get(f'{sp}.style', 'unknown')
        duration = _float(props, f'{sp}.duration', 0.0)
        num_pts  = _int(props,   f'{sp}.num-points', 0)
        z_start  = _float(props, f'{sp}.z-start', 0.0)
        z_end    = _float(props, f'{sp}.z-end',   0.0)
        setpoint = _float(props, f'{sp}.setpoint', 0.0)
        freq     = _float(props, f'{sp}.frequency', 0.0) if style == 'modulation' else None
        amp      = _float(props, f'{sp}.amplitude', 0.0) if style == 'modulation' else None
        control_type = props.get(f'{sp}.type', '')
        pause_option = props.get(f'{sp}.pause-option.type', '')
        modes = set()
        if style == 'pause':
            if control_type == 'constant-force-pause' or pause_option == 'feedback-on':
                modes.add('constant_force')
            if control_type == 'constant-height-pause' or pause_option == 'constant-height':
                modes.add('constant_height')
        control_mode = next(iter(modes)) if len(modes) == 1 else 'unknown'

        ramp_size = abs(z_start - z_end) if style in ('extend', 'retract') else 0.0
        velocity  = (ramp_size / duration) if duration > 0 and ramp_size > 0 else 0.0

        segments[i] = {
            'style':     style,
            'duration':  duration,
            'num_points': num_pts,
            'z_start':   z_start,
            'z_end':     z_end,
            'setpoint':  setpoint,
            'ramp_size': ramp_size,
            'velocity':  velocity,
            'modulation_frequency': freq,
            'modulation_amplitude': amp,
            'control_mode': control_mode,
            'control_type': control_type,
            'pause_option': pause_option,
        }
    return segments


# ---------------------------------------------------------------------------
# Binary data reader
# ---------------------------------------------------------------------------

def _read_channel_dat(afm_zip: ZipFile,
                      dat_path: str,
                      num_points: int) -> np.ndarray:
    """Read a raw signed-integer big-endian .dat file and return array of ints."""
    data = afm_zip.read(dat_path)
    divider = len(data) // num_points
    if divider not in (2, 4):
        # Fall back to 4 bytes
        divider = 4
    fmt = 'h' if divider == 2 else 'i'
    count = len(data) // divider
    raw = np.array(unpack(f'>{count}{fmt}', data[:count * divider]), dtype=np.float64)
    return raw


# ---------------------------------------------------------------------------
# Main loader class
# ---------------------------------------------------------------------------

class JPKForceMapLoader:
    """
    Load JPK .jpk-force-map files into ForceCurveData objects.

    Usage::

        loader = JPKForceMapLoader()
        metadata, curves = loader.load('path/to/file.jpk-force-map')
        # curves is a list[ForceCurveData] with .time, .height, .vdeflection populated
    """

    # Height channels in priority order
    HEIGHT_CHANNELS = ['measuredHeight', 'capacitiveSensorHeight', 'height']

    def load(self, filepath: str) -> Tuple[FileMetadata, List[ForceCurveData]]:
        """
        Load all force curves from a JPK force-map file.

        Parameters
        ----------
        filepath : str
            Path to the .jpk-force-map file.

        Returns
        -------
        metadata : FileMetadata
        curves   : list[ForceCurveData]
        """
        filepath = str(filepath)
        with open(filepath, 'rb') as fh:
            zf = ZipFile(fh)
            metadata = self._parse_metadata(zf, filepath)
            curves = self._load_all_curves(zf, metadata)

        return metadata, curves

    # ------------------------------------------------------------------
    # Metadata parsing
    # ------------------------------------------------------------------

    def _parse_metadata(self, zf: ZipFile, filepath: str) -> FileMetadata:
        header_props  = _parse_properties(zf.read('header.properties'))
        shared_props  = _parse_properties(zf.read('shared-data/header.properties'))

        spring_k  = _get_spring_constant(shared_props)
        defl_sens = _get_deflection_sensitivity(shared_props)
        ch_conv   = _build_channel_conversions(shared_props)

        prefix = 'force-scan-map.position-pattern.grid'
        x_ctr   = _float(header_props, f'{prefix}.xcenter', 0.0)
        y_ctr   = _float(header_props, f'{prefix}.ycenter', 0.0)
        ul      = _float(header_props, f'{prefix}.ulength', 0.0)
        vl      = _float(header_props, f'{prefix}.vlength', 0.0)
        gi      = _int(header_props,   f'{prefix}.ilength', 1)
        gj      = _int(header_props,   f'{prefix}.jlength', 1)

        # Indices range
        idx_min = _int(header_props, 'force-scan-map.indexes.min', 0)
        idx_max = _int(header_props, 'force-scan-map.indexes.max', 0)
        total_curves = idx_max - idx_min + 1

        n_segs = _int(shared_props, 'force-segment-header-infos.count',
                      _int(header_props,
                           'force-scan-map.settings.force-settings.segments.size', 0))

        return FileMetadata(
            filepath=filepath,
            filename=Path(filepath).stem,
            spring_constant=spring_k,
            deflection_sensitivity=defl_sens,
            x_center=x_ctr,
            y_center=y_ctr,
            scan_size_x=ul,
            scan_size_y=vl,
            grid_i=gi,
            grid_j=gj,
            total_curves=total_curves,
            num_segments=n_segs,
            channel_conversions=ch_conv,
        )

    # ------------------------------------------------------------------
    # Curve loading
    # ------------------------------------------------------------------

    def _load_all_curves(self,
                         zf: ZipFile,
                         metadata: FileMetadata) -> List[ForceCurveData]:
        all_names = set(zf.namelist())
        curves: List[ForceCurveData] = []

        indexes = sorted({int(name.split('/')[1]) for name in all_names
                          if name.startswith('index/') and name.endswith('/header.properties') and name.count('/') == 2})
        for curve_idx in indexes:
            curve_dir = f'index/{curve_idx}/'
            if (curve_dir + 'header.properties') not in all_names:
                continue

            curve = self._load_curve(zf, curve_idx, metadata, all_names)
            if curve is not None:
                curves.append(curve)

        return curves

    def _load_curve(self,
                    zf: ZipFile,
                    curve_idx: int,
                    metadata: FileMetadata,
                    all_names: set) -> Optional[ForceCurveData]:
        curve_hdr_path = f'index/{curve_idx}/header.properties'
        curve_props = _parse_properties(zf.read(curve_hdr_path))

        # Position
        pos_x = _float(curve_props,
            'force-scan-series.header.position.x', 0.0)
        pos_y = _float(curve_props,
            'force-scan-series.header.position.y', 0.0)
        pos_idx = _int(curve_props,
            'force-scan-series.header.position-index', curve_idx)

        # Parse global segment settings from this curve's header
        global_segs = _parse_global_segments(
            curve_props,
            prefix='force-scan-series.header.force-settings'
        )

        curve = ForceCurveData(
            curve_index=curve_idx,
            position_index=pos_idx,
            x_pos=pos_x,
            y_pos=pos_y,
        )

        # Load each segment
        seg_idx = 0
        while True:
            seg_dir = f'index/{curve_idx}/segments/{seg_idx}/'
            seg_hdr_path = seg_dir + 'segment-header.properties'
            if seg_hdr_path not in all_names:
                break

            seg_data = self._load_segment(
                zf, curve_idx, seg_idx,
                seg_hdr_path, seg_dir,
                global_segs, metadata, all_names
            )
            if seg_data is not None:
                curve.segments.append(seg_data)
            seg_idx += 1

        return curve

    def _load_segment(self,
                      zf: ZipFile,
                      curve_idx: int,
                      seg_idx: int,
                      seg_hdr_path: str,
                      seg_dir: str,
                      global_segs: Dict[int, Dict],
                      metadata: FileMetadata,
                      all_names: set) -> Optional[SegmentData]:
        seg_props = _parse_properties(zf.read(seg_hdr_path))

        # Actual num_points and duration come from the segment header
        num_pts  = _int(seg_props,   'force-segment-header.num-points', 0)
        duration = _float(seg_props, 'force-segment-header.duration',   0.0)
        baseline_measured = seg_props.get(
            'force-segment-header.baseline.measured', 'false') == 'true'
        baseline_volts = _float(seg_props, 'force-segment-header.baseline.baseline', 0.0)

        if num_pts == 0:
            return None

        # Style and other settings from global header (more reliable)
        gs = global_segs.get(seg_idx, {})
        style    = gs.get('style', 'unknown')
        velocity = gs.get('velocity', 0.0)
        z_disp   = gs.get('ramp_size', 0.0)
        setpoint = gs.get('setpoint', 0.0)
        mod_freq = gs.get('modulation_frequency')
        mod_amp  = gs.get('modulation_amplitude')

        seg = SegmentData(
            segment_id=seg_idx,
            segment_type=style,
            num_points=num_pts,
            duration=duration,
            velocity=velocity,
            z_displacement=z_disp,
            force_setpoint_raw=setpoint,
            baseline_measured=baseline_measured,
            baseline_volts=baseline_volts,
            modulation_frequency=mod_freq,
            modulation_amplitude=mod_amp,
            control_mode=gs.get('control_mode', 'unknown'),
            control_type=gs.get('control_type', ''),
            pause_option=gs.get('pause_option', ''),
        )

        # Load binary channel data
        seg.time = np.linspace(0.0, duration, num_pts, endpoint=False)
        seg.height      = self._load_channel(zf, seg_dir, seg_props, num_pts,
                                             'measuredHeight', metadata)
        seg.vdeflection = self._load_channel(zf, seg_dir, seg_props, num_pts,
                                             'vDeflection', metadata)
        for channel in seg_props.get('channels.list', '').split():
            values = self._load_channel(zf, seg_dir, seg_props, num_pts, channel, metadata)
            if values is not None:
                seg.channels[channel] = values

        # Fallback height channels
        if seg.height is None:
            for ch in ('capacitiveSensorHeight', 'height'):
                seg.height = self._load_channel(zf, seg_dir, seg_props, num_pts,
                                                ch, metadata)
                if seg.height is not None:
                    break

        return seg

    def _load_channel(self,
                      zf: ZipFile,
                      seg_dir: str,
                      seg_props: Dict[str, str],
                      num_pts: int,
                      channel_name: str,
                      metadata: FileMetadata) -> Optional[np.ndarray]:
        """Load and convert one channel from a segment directory."""
        # Find lcd-info index for this channel from segment header
        lcd_key = f'channel.{channel_name}.lcd-info.*'
        lcd_idx_str = seg_props.get(lcd_key)

        # Build dat path
        dat_path = seg_dir + f'channels/{channel_name}.dat'
        if dat_path not in set(zf.namelist()):
            return None

        try:
            raw = _read_channel_dat(zf, dat_path, num_pts)
        except Exception:
            return None

        # Apply conversion from metadata channel_conversions
        conv = metadata.channel_conversions.get(channel_name)
        if conv is None:
            return raw  # Return raw if no conversion found

        return conv.apply(raw)
