import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Grid3X3, TriangleAlert } from "lucide-react";
import { ProjectSummary, ScanCatalog, ScanImageMeta, api } from "../../api/client";

export function ScanInspector({
  summary,
  catalog,
  scanId,
  quantity,
  frequencyHz,
  coordSystem,
  onQuantity,
  onFrequency,
  onSelectScan,
  onImage,
  refreshToken = 0,
}: {
  summary: ProjectSummary;
  catalog: ScanCatalog;
  scanId: string;
  quantity: string;
  frequencyHz?: number;
  coordSystem: "stage_um" | "registered";
  onQuantity: (quantity: string) => void;
  onFrequency: (frequency: number | undefined) => void;
  onSelectScan: (scanId: string) => void;
  onImage: (image: { meta: ScanImageMeta; url: string } | null) => void;
  refreshToken?: number;
}) {
  const [image, setImage] = useState<{ meta: ScanImageMeta; url: string } | null>(null);
  const [error, setError] = useState("");
  const scan = catalog.acquisitions.find((item) => item.id === scanId);
  const peers = catalog.acquisitions.filter((item) => item.collection_id === scan?.collection_id);
  const index = peers.findIndex((item) => item.id === scanId);
  const quantities = useMemo(
    () => [...new Set((scan?.channels ?? []).map((item) => item.quantity).filter((item) => item !== "empty"))],
    [scan],
  );
  const frequencies = useMemo(
    () => [...new Set((scan?.channels ?? []).filter((item) => item.quantity === quantity && item.frequency_hz !== null).map((item) => Number(item.frequency_hz)))].sort((a, b) => a - b),
    [quantity, scan],
  );

  useEffect(() => {
    if (!scan || !quantities.length) return;
    if (!quantities.includes(quantity)) onQuantity(scan.default_quantity || quantities[0]);
  }, [onQuantity, quantities, quantity, scan]);

  useEffect(() => {
    // Keep the collection-level frequency while viewing a static quantity.
    // Clearing it here made the parent immediately restore the collection
    // default, producing an update loop between the browser and inspector.
    if (!frequencies.length) return;
    if (frequencyHz === undefined || !frequencies.includes(frequencyHz)) onFrequency(frequencies[0]);
  }, [frequencies, frequencyHz, onFrequency]);

  useEffect(() => {
    if (!scan || !quantity) return;
    const needsFrequency = frequencies.length > 0;
    if (needsFrequency && frequencyHz === undefined) return;
    let objectUrl = "";
    setError("");
    api.scanImage(summary.key, scan.id, quantity, coordSystem, needsFrequency ? frequencyHz : undefined)
      .then((result) => {
        objectUrl = result.url;
        setImage(result);
        onImage(result);
      })
      .catch((cause) => {
        setImage(null);
        onImage(null);
        setError(String(cause));
      });
    return () => { if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [coordSystem, frequencies.length, frequencyHz, onImage, quantity, scan?.id, summary.key, refreshToken]);

  if (!scan) return <div className="inspector-empty"><Grid3X3 /><strong>Scan unavailable</strong></div>;
  const collection = catalog.collections.find((item) => item.id === scan.collection_id);
  return <div className="niche-inspector scan-inspector">
    <div className="inspector-title"><div><span className="eyebrow">AFM scan</span><h2>{collection?.label ?? scan.source_label}</h2></div><span className="coordinate-chip">{index + 1} / {peers.length}</span></div>
    <div className="inspector-scroll">
      <div className="scan-preview">{image ? <img src={image.url} alt={`${quantity} scan map`} /> : <div className="loading-row">Loading map…</div>}</div>
      {error && <div className="panel-error" role="alert">{error}</div>}
      <div className="form-grid two-column">
        <label>Quantity<select value={quantity} onChange={(event) => onQuantity(event.target.value)}>{quantities.map((name) => <option value={name} key={name}>{catalog.channel_specs.find(item => item.quantity === name)?.label ?? readable(name)}</option>)}</select></label>
        {frequencies.length > 0 && <label>Frequency<select value={frequencyHz ?? frequencies[0]} onChange={(event) => onFrequency(Number(event.target.value))}>{frequencies.map((value) => <option value={value} key={value}>{value} Hz</option>)}</select></label>}
      </div>
      {image && <div className="qi-colorbar"><span style={{ background: "linear-gradient(90deg,#440154,#21918c,#fde725)" }} /><small>{format(image.meta.value_min)}–{format(image.meta.value_max)} {image.meta.unit}</small></div>}
      <dl className="metadata-list">
        <div><dt>Timestamp</dt><dd>{scan.timestamp.replace("T", " ")}</dd></div>
        <div><dt>Grid</dt><dd>{scan.grid.x} × {scan.grid.y}</dd></div>
        <div><dt>Measured sampling</dt><dd>{format(scan.sampling_um.x)} × {format(scan.sampling_um.y)} µm</dd></div>
        <div><dt>Method</dt><dd>{readable(scan.method)}</dd></div>
        <div><dt>Source label</dt><dd>{scan.source_label}</dd></div>
        <div><dt>Status</dt><dd>{scan.processed ? "Processed" : "Incomplete"} · {scan.positioned ? "Positioned" : "Local only"}</dd></div>
      </dl>
      {scan.warnings.map((warning) => <div className="notice compact-notice" key={warning}><TriangleAlert />{warning}</div>)}
      <div className="qi-navigation"><button disabled={index <= 0} onClick={() => onSelectScan(peers[index - 1].id)}><ChevronLeft /> Previous</button><button disabled={index < 0 || index >= peers.length - 1} onClick={() => onSelectScan(peers[index + 1].id)}>Next <ChevronRight /></button></div>
    </div>
  </div>;
}

function readable(value: string) {
  if (value.toLowerCase() === "qi") return "QI";
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}
function format(value: number) {
  if (!Number.isFinite(value)) return "—";
  const absolute = Math.abs(value);
  if (absolute > 0 && (absolute < 0.001 || absolute >= 1_000_000)) return value.toExponential(3);
  return Number(value.toPrecision(4)).toLocaleString();
}
