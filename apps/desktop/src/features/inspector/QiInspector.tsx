import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, ImageOff, MapPin, RefreshCw, RotateCcw, RotateCw, ScanLine } from "lucide-react";
import { ProjectSummary, QiImageMeta, QiRoiCollection, api } from "../../api/client";

type CoordinateSystem = "stage_um" | "registered";
export const DEFAULT_QI_ROTATION = -180;

export function QiInspector({
  summary,
  catalog,
  roiId,
  channel,
  onChannel,
  coordSystem,
  showOverlay,
  onShowOverlay,
  rotation,
  onRotation,
  onSelectRoi,
  onImage,
}: {
  summary: ProjectSummary;
  catalog: QiRoiCollection | null;
  roiId: string | null;
  channel: string;
  onChannel: (channel: string) => void;
  coordSystem: CoordinateSystem;
  showOverlay: boolean;
  onShowOverlay: (show: boolean) => void;
  rotation: number;
  onRotation: (angle: number) => void;
  onSelectRoi: (roiId: string) => void;
  onImage: (image: { meta: QiImageMeta; url: string } | null) => void;
}) {
  const [image, setImage] = useState<{ meta: QiImageMeta; url: string } | null>(null);
  const [low, setLow] = useState(2);
  const [high, setHigh] = useState(98);
  const [palette, setPalette] = useState("viridis");
  const [error, setError] = useState("");
  const roi = catalog?.rois.find((item) => item.id === roiId) ?? null;
  const index = roi && catalog ? catalog.rois.findIndex((item) => item.id === roi.id) : -1;
  const activeChannel = roi?.channels.includes(channel) ? channel : (roi?.default_channel || roi?.channels[0] || "");

  useEffect(() => {
    if (activeChannel && activeChannel !== channel) onChannel(activeChannel);
  }, [activeChannel, channel, onChannel]);

  useEffect(() => {
    let objectUrl: string | null = null;
    setImage(null);
    onImage(null);
    setError("");
    if (!roi || !activeChannel) return;
    api.qiImage(summary.key, roi.id, activeChannel, coordSystem, low, high, palette)
      .then((result) => {
        objectUrl = result.url;
        setImage(result);
        onImage(result);
      })
      .catch((cause) => setError(String(cause)));
    return () => {
      onImage(null);
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [activeChannel, coordSystem, high, low, onImage, palette, roi?.id, summary.key]);

  const channelOptions = useMemo(() => roi?.channels.map((name) => ({
    name,
    label: catalog?.channel_meta[name]?.label || readable(name),
    unit: catalog?.channel_meta[name]?.unit || "",
    source: catalog?.channel_meta[name]?.source || "",
  })) ?? [], [catalog, roi]);

  if (!roi) {
    return (
      <div className="inspector-empty">
        <ScanLine />
        <strong>No QI map selected</strong>
        <span>Select a colored QI footprint or an entry in the QI map list.</span>
      </div>
    );
  }

  const navigate = (offset: number) => {
    if (!catalog?.rois.length || index < 0) return;
    const next = (index + offset + catalog.rois.length) % catalog.rois.length;
    onSelectRoi(catalog.rois[next].id);
  };

  return (
    <div className="niche-inspector qi-inspector">
      <div className="inspector-title qi-inspector-title">
        <div><span className="eyebrow">High-resolution QI</span><h2>{roi.label}</h2><small>{roi.timestamp}</small></div>
        <div className="qi-navigation">
          <button className="icon-button" aria-label="Previous QI map" title="Previous QI map" onClick={() => navigate(-1)}><ChevronLeft /></button>
          <span>{index + 1} / {catalog?.rois.length ?? 0}</span>
          <button className="icon-button" aria-label="Next QI map" title="Next QI map" onClick={() => navigate(1)}><ChevronRight /></button>
        </div>
      </div>

      <div className="inspector-scroll qi-inspector-scroll">
        {error && <div className="panel-error" role="alert">{error}</div>}
        <section className="inspector-section qi-image-section">
          <div className="qi-channel-controls">
            <label>Channel<select value={activeChannel} onChange={(event) => onChannel(event.target.value)}>{channelOptions.map((option) => <option key={option.name} value={option.name}>{option.label}{option.source ? ` · ${option.source}` : ""}</option>)}</select></label>
            <label>Palette<select value={palette} onChange={(event) => setPalette(event.target.value)}><option value="viridis">Viridis</option><option value="cividis">Cividis</option><option value="magma">Magma</option><option value="gray">Gray</option></select></label>
          </div>
          <div className="qi-rotation-controls">
            <label><span>Preview rotation</span><input type="range" min="-180" max="180" step="1" value={rotation} onChange={(event) => onRotation(normalizeAngle(Number(event.target.value)))} /></label>
            <div>
              <button className="icon-button" aria-label="Rotate QI preview left 90 degrees" title="Rotate left 90°" onClick={() => onRotation(normalizeAngle(rotation - 90))}><RotateCcw /></button>
              <label><input type="number" min="-180" max="180" step="1" value={rotation} aria-label="QI preview rotation angle" onChange={(event) => onRotation(normalizeAngle(Number(event.target.value)))} /><span>°</span></label>
              <button className="icon-button" aria-label="Rotate QI preview right 90 degrees" title="Rotate right 90°" onClick={() => onRotation(normalizeAngle(rotation + 90))}><RotateCw /></button>
              <button className="button quiet compact" disabled={rotation === DEFAULT_QI_ROTATION} onClick={() => onRotation(DEFAULT_QI_ROTATION)}>Reset</button>
            </div>
          </div>
          <div className="qi-image-frame">
            {!image && !error && <div className="loading-row"><RefreshCw className="spin" /> Loading selected map</div>}
            {image && <img src={image.url} alt={`${roi.label} ${image.meta.channel_label}`} style={{ transform: `rotate(${rotation}deg)` }} />}
            {!activeChannel && <div className="compact-empty"><ImageOff /><span>No displayable channels</span></div>}
          </div>
          {image && (
            <div className="qi-colorbar-block">
              <div className={`qi-colorbar ${palette}`} />
              <div><span>{format(image.meta.value_min)} {image.meta.unit}</span><strong>{image.meta.channel_label}</strong><span>{format(image.meta.value_max)} {image.meta.unit}</span></div>
            </div>
          )}
          <div className="clip-controls qi-clip-controls">
            <label>Low P<input type="number" min="0" max={high - 1} value={low} onChange={(event) => setLow(clamp(Number(event.target.value), 0, high - 1))} /></label>
            <label>High P<input type="number" min={low + 1} max="100" value={high} onChange={(event) => setHigh(clamp(Number(event.target.value), low + 1, 100))} /></label>
          </div>
          <label className="layer-row qi-overlay-toggle"><input type="checkbox" checked={showOverlay} disabled={!roi.positioned || !activeChannel} onChange={(event) => onShowOverlay(event.target.checked)} /><span className="layer-swatch qi-swatch" />Show selected QI on tissue</label>
          {!roi.positioned && <div className="notice compact-notice"><MapPin /> This map is unplaced and is shown in ROI-local coordinates only.</div>}
        </section>

        <section className="inspector-section">
          <h3>Acquisition</h3>
          <dl className="metadata-list">
            <div><dt>ROI</dt><dd>{roi.id}</dd></div>
            <div><dt>Group</dt><dd>{roi.label}</dd></div>
            {roi.source_label && <div><dt>Source label</dt><dd>{roi.source_label}</dd></div>}
            <div><dt>Status</dt><dd>{roi.source_status.length ? roi.source_status.join(" + ") : "No image"}</dd></div>
            <div><dt>Position</dt><dd>{roi.position_um ? `${format(roi.position_um.x)}, ${format(roi.position_um.y)} µm` : "Unplaced"}</dd></div>
            <div><dt>Scan size</dt><dd>{roi.size_um ? `${format(roi.size_um.width)} × ${format(roi.size_um.height)} µm` : "Unknown"}</dd></div>
            <div><dt>Preview rotation</dt><dd>{rotation.toFixed(0)}°</dd></div>
          </dl>
        </section>
        {roi.warnings.length > 0 && <section className="inspector-section"><h3>Source warnings</h3>{roi.warnings.map((warning) => <div className="notice compact-notice" key={warning}>{warning}</div>)}</section>}
      </div>
    </div>
  );
}

function format(value: number) {
  if (!Number.isFinite(value)) return "Missing";
  const absolute = Math.abs(value);
  if (absolute !== 0 && (absolute >= 10000 || absolute < 0.001)) return value.toExponential(3);
  return value.toLocaleString(undefined, { maximumFractionDigits: 3 });
}

function clamp(value: number, low: number, high: number) {
  return Number.isFinite(value) ? Math.max(low, Math.min(high, value)) : low;
}

function normalizeAngle(value: number) {
  if (!Number.isFinite(value)) return 0;
  const wrapped = ((value + 180) % 360 + 360) % 360 - 180;
  return Object.is(wrapped, -0) ? 0 : wrapped;
}

function readable(value: string) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}
