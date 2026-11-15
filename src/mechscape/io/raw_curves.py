"""Bounded read-only access to normalized variable-length force curves."""
from pathlib import Path
import json
import numpy as np

def normalized_curve(directory, curve_index):
    import zarr

    from mechscape._backends.afm_microrheology.io import FileMetadata, ForceCurveData, SegmentData

    directory = Path(directory)
    packed = directory if directory.suffix == ".zip" else directory.with_suffix(".zip")
    backing = zarr.ZipStore(str(packed), mode="r") if packed.exists() else zarr.DirectoryStore(str(directory))
    try:
        root = zarr.open_group(backing, mode="r")
        metadata = FileMetadata(**dict(root.attrs["metadata"]))
        info = next((dict(item) for item in root.attrs["curves"] if item["curve_index"] == curve_index), None)
        if info is None:
            raise ValueError("Normalized curve is not available")
        parse_error = info.pop("parse_error", None)
        curve = ForceCurveData(**info)
        if parse_error:
            curve.parse_error = parse_error
        protocol_path = packed.parent / "protocol.json"
        protocol = json.loads(protocol_path.read_text()).get(str(curve_index), {}) if protocol_path.is_file() else {}
        for index in np.flatnonzero(np.asarray(root["site_index"]) == curve_index):
            segment = SegmentData(**root.attrs["segments"][int(index)])
            if segment.control_mode == "unknown":
                for key in ("control_mode", "control_type", "pause_option"):
                    if key in protocol.get(str(segment.segment_id), {}):
                        setattr(segment, key, protocol[str(segment.segment_id)][key])
            start, end = int(root["offsets"][index]), int(root["offsets"][index + 1])
            segment.time = np.asarray(root["time"][start:end])
            segment.height = np.asarray(root["height"][start:end])
            segment.vdeflection = np.asarray(root["deflection"][start:end])
            curve.segments.append(segment)
        return metadata, curve
    finally:
        backing.close()

def managed_curve_path(store, source_file, curve_index):
    for item in store.manifest.get("preprocess_raw_sources", []):
        if item["path"] == str(source_file):
            path = store.path / "preprocessing" / "raw" / item["sha256"] / str(curve_index)
            if path.with_suffix(".zip").is_file():
                return path.with_suffix(".zip")
            if path.is_dir():
                return path
    return None
