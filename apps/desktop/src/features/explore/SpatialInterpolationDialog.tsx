import { useEffect, useMemo, useState } from "react";
import { Sparkles, TriangleAlert, X } from "lucide-react";
import { InterpolationProvider, ProjectSummary, ScanCatalog, api } from "../../api/client";

type InterpolationMethod = "idw" | "nearest" | "gaussian";

export function SpatialInterpolationDialog({
  summary,
  catalog,
  activeCollectionId,
  activeQuantity,
  activeFrequency,
  onClose,
  onJob,
}: {
  summary: ProjectSummary;
  catalog: ScanCatalog;
  activeCollectionId: string;
  activeQuantity: string;
  activeFrequency?: number;
  onClose: () => void;
  onJob: (jobId: string) => void;
}) {
  const [provider, setProvider] = useState<InterpolationProvider | null>(null);
  const [collectionId, setCollectionId] = useState(activeCollectionId || catalog.collections[0]?.id || "");
  const collection = catalog.collections.find((item) => item.id === collectionId);
  const channels = useMemo(
    () => collection ? [...new Set([...collection.channels, ...collection.dynamic_channels])] : [],
    [collection],
  );
  const [quantity, setQuantity] = useState(activeQuantity);
  const [frequency, setFrequency] = useState<number | undefined>(activeFrequency);
  const [method, setMethod] = useState<InterpolationMethod>("idw");
  const [name, setName] = useState("");
  const [pixelSize, setPixelSize] = useState("");
  const [maxDistance, setMaxDistance] = useState("");
  const [neighbors, setNeighbors] = useState(8);
  const [power, setPower] = useState(2);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const dynamic = Boolean(collection?.dynamic_channels.includes(quantity));
  const measuredSampling = collection ? Math.min(collection.sampling_x_um, collection.sampling_y_um) : 1;

  useEffect(() => {
    let stopped = false;
    api.interpolationProviders().then(({ providers }) => {
      if (stopped) return;
      const next = providers.find((item) => item.id === "spatial_interpolation_v1") ?? providers[0] ?? null;
      setProvider(next);
      if (next?.defaults.method) setMethod(next.defaults.method);
    }).catch((cause) => { if (!stopped) setMessage(String(cause)); });
    return () => { stopped = true; };
  }, []);

  useEffect(() => {
    if (!channels.includes(quantity)) setQuantity(channels[0] ?? "");
  }, [channels, quantity]);

  useEffect(() => {
    if (!collection?.frequencies_hz.length) {
      setFrequency(undefined);
      return;
    }
    if (frequency === undefined || !collection.frequencies_hz.includes(frequency)) {
      setFrequency(collection.frequencies_hz[0]);
    }
  }, [collection, frequency]);

  const submit = async () => {
    if (!collection || !quantity || !provider) return;
    setBusy(true); setMessage("");
    try {
      const result = await api.createInterpolation(summary.key, {
        provider_id: provider.id,
        collection_id: collection.id,
        quantity,
        frequency_hz: dynamic ? frequency : null,
        method,
        name: name.trim(),
        pixel_size_um: optionalPositive(pixelSize, "Output spacing"),
        max_distance_um: optionalPositive(maxDistance, "Support radius"),
        neighbors,
        power,
      });
      onJob(result.job_id);
      onClose();
    } catch (cause) {
      setMessage(String(cause));
      setBusy(false);
    }
  };

  return <div className="modal-backdrop" onClick={onClose}>
    <section className="interpolation-dialog" role="dialog" aria-modal="true" aria-labelledby="interpolation-title" onClick={(event) => event.stopPropagation()}>
      <header><div><span className="eyebrow">Explore plugin</span><h2 id="interpolation-title"><Sparkles /> Spatial interpolation</h2></div><button className="icon-button" onClick={onClose} aria-label="Close"><X /></button></header>
      <p className="interpolation-intro">Create a smooth, distance-limited visualization from one scan collection. Measured niches and their values remain unchanged.</p>
      {message && <p className="form-error" role="alert">{message}</p>}
      {provider && !provider.available && <p className="form-warning"><TriangleAlert /> {provider.unavailable_reason}</p>}
      <div className="interpolation-form-grid">
        <label>Scan collection<select value={collectionId} onChange={(event) => setCollectionId(event.target.value)}>{catalog.collections.map((item) => <option value={item.id} key={item.id}>{item.label}</option>)}</select></label>
        <label>Quantity<select value={quantity} onChange={(event) => setQuantity(event.target.value)}>{channels.map((item) => <option value={item} key={item}>{readable(item)}</option>)}</select></label>
        {dynamic && <label>Frequency<select value={frequency ?? collection?.frequencies_hz[0]} onChange={(event) => setFrequency(Number(event.target.value))}>{collection?.frequencies_hz.map((value) => <option value={value} key={value}>{value} Hz</option>)}</select></label>}
        <label>Method<select value={method} onChange={(event) => setMethod(event.target.value as InterpolationMethod)}>{provider?.methods.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</select></label>
        <label>Layer name <span>(optional)</span><input value={name} onChange={(event) => setName(event.target.value)} placeholder="Automatic scientific label" /></label>
        <label>Output spacing, µm <span>(auto: {format(measuredSampling)})</span><input type="number" min="0.001" step="any" value={pixelSize} onChange={(event) => setPixelSize(event.target.value)} placeholder="Auto" /></label>
        <label>Support radius, µm <span>(auto: {format(measuredSampling * 3)})</span><input type="number" min="0.001" step="any" value={maxDistance} onChange={(event) => setMaxDistance(event.target.value)} placeholder="Auto" /></label>
        {method !== "nearest" && <label>Neighbors<input type="number" min="1" max="64" value={neighbors} onChange={(event) => setNeighbors(Number(event.target.value))} /></label>}
        {method === "idw" && <label>Distance power<input type="number" min="0.25" max="8" step="0.25" value={power} onChange={(event) => setPower(Number(event.target.value))} /></label>}
      </div>
      <div className="interpolation-method-note"><strong>{provider?.methods.find((item) => item.id === method)?.name ?? "Interpolation"}</strong><span>{provider?.methods.find((item) => item.id === method)?.description}</span></div>
      <div className="interpolation-safety"><TriangleAlert /><span>Pixels farther than the support radius remain transparent, preventing interpolation across unsupported tissue gaps. Output is automatically capped at 2,048 pixels per side.</span></div>
      <footer><button className="button quiet" onClick={onClose}>Cancel</button><button className="button primary" disabled={!provider?.available || !collection || !quantity || busy} onClick={submit}>{busy ? "Starting…" : "Create interpolation layer"}</button></footer>
    </section>
  </div>;
}

function optionalPositive(value: string, label: string): number | null {
  if (!value.trim()) return null;
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed <= 0) throw new Error(`${label} must be a positive number`);
  return parsed;
}

function readable(value: string) { return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase()); }
function format(value: number) { return Number(value.toFixed(3)).toLocaleString(); }
