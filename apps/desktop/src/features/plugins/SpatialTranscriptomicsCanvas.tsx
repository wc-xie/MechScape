import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import DeckGL from "@deck.gl/react";
import { OrthographicView } from "@deck.gl/core";
import { ScatterplotLayer } from "@deck.gl/layers";
import { Focus, Info, Layers3, Search, X } from "lucide-react";
import { SpatialFeatureValues, ModalityLayer, SpatialSpot, SpatialSpotsPage, api } from "../../api/client";
import { spatialModalityLabel, spatialSourceUnit } from "./spatialPointLayers";
import { useAnnotations } from "../annotations/useAnnotations";

export type SelectedSpatialSpot = SpatialSpot & { feature_name?: string; feature_value?: number; feature_unit?: string };

const PALETTE: Array<[number, number, number, number]> = [
  [0, 32, 76, 230], [63, 74, 104, 230], [117, 119, 109, 230],
  [181, 169, 99, 230], [254, 232, 56, 240],
];

export function SpatialTranscriptomicsCanvas({ projectKey, layer, selectedSpot, onSelectSpot, onBack, onDetails, readOnly = false }: {
  projectKey: string;
  layer: ModalityLayer;
  selectedSpot: SelectedSpatialSpot | null;
  onSelectSpot: (spot: SelectedSpatialSpot | null) => void;
  onBack: () => void;
  onDetails: () => void;
  readOnly?: boolean;
}) {
  const surfaceRef = useRef<HTMLDivElement>(null);
  const fitted = useRef(false);
  const [surfaceSize, setSurfaceSize] = useState({ width: 700, height: 500 });
  const [viewState, setViewState] = useState<any>({ target: [0, 0, 0], zoom: 0 });
  const [page, setPage] = useState<SpatialSpotsPage | null>(null);
  const isMsi = layer.modality === "spatial_metabolomics";
  const [geneInput, setGeneInput] = useState(isMsi ? String(layer.metadata.mz_min ?? "") : "");
  const [expression, setExpression] = useState<SpatialFeatureValues | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const surface = surfaceRef.current;
    if (!surface) return;
    const observer = new ResizeObserver(([entry]) => {
      setSurfaceSize({ width: entry.contentRect.width, height: entry.contentRect.height });
    });
    observer.observe(surface);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    let cancelled = false;
    setPage(null);
    setError("");
    fitted.current = false;
    api.spatialTranscriptomicsSpots(projectKey, layer.id).then((result) => {
      if (!cancelled) setPage(result);
    }).catch((cause) => { if (!cancelled) setError(String(cause)); });
    return () => { cancelled = true; };
  }, [projectKey, layer.id]);

  const spots = page?.spots ?? [];
  const bounds = useMemo(() => {
    if (!spots.length) return null;
    return {
      minX: Math.min(...spots.map((spot) => spot.x)),
      maxX: Math.max(...spots.map((spot) => spot.x)),
      minY: Math.min(...spots.map((spot) => spot.y)),
      maxY: Math.max(...spots.map((spot) => spot.y)),
    };
  }, [spots]);
  const fitView = () => {
    if (!bounds) return;
    const spanX = Math.max(1, bounds.maxX - bounds.minX);
    const spanY = Math.max(1, bounds.maxY - bounds.minY);
    const zoom = Math.log2(Math.min(surfaceSize.width * 0.84 / spanX, surfaceSize.height * 0.84 / spanY));
    setViewState({ target: [(bounds.minX + bounds.maxX) / 2, -(bounds.minY + bounds.maxY) / 2, 0], zoom });
  };
  useEffect(() => {
    if (!bounds || !surfaceSize.width || !surfaceSize.height || fitted.current) return;
    fitted.current = true;
    fitView();
  }, [bounds, surfaceSize.width, surfaceSize.height]);

  const values = useMemo(() => new Map(expression?.spots.map((spot) => [spot.barcode, spot.value]) ?? []), [expression]);
  const high = useMemo(() => {
    const sorted = [...values.values()].sort((a, b) => a - b);
    return Math.max(1, sorted[Math.floor(sorted.length * 0.98)] ?? 1);
  }, [values]);
  const layers = useMemo(() => [new ScatterplotLayer<SpatialSpot>({
    id: `st-spots-${layer.id}`,
    data: spots,
    pickable: true,
    radiusUnits: "pixels",
    getRadius: (spot) => selectedSpot?.barcode === spot.barcode ? 6 : 4,
    getPosition: (spot) => [spot.x, -spot.y],
    getFillColor: (spot) => {
      if (!expression) return [69, 177, 166, 225];
      const value = values.get(spot.barcode) ?? 0;
      return value <= 0 ? [75, 89, 102, 175] : PALETTE[Math.min(4, Math.floor(value / high * 5))];
    },
    stroked: true,
    lineWidthUnits: "pixels",
    getLineWidth: (spot) => selectedSpot?.barcode === spot.barcode ? 2 : 1,
    getLineColor: (spot) => selectedSpot?.barcode === spot.barcode ? [255, 255, 255, 255] : [14, 26, 28, 210],
    updateTriggers: { getRadius: [selectedSpot?.barcode], getFillColor: [expression, high], getLineWidth: [selectedSpot?.barcode], getLineColor: [selectedSpot?.barcode] },
  })], [expression, high, isMsi, layer.id, selectedSpot?.barcode, spots, values]);

  const annotationPopulations = useMemo(() => [{ id: layer.id, name: layer.name,
    points: spots.map(spot => ({ id: spot.barcode, point: [spot.x, spot.y] as [number, number] })) }], [layer.id, layer.name, spots]);
  const annotations = useAnnotations({ projectKey, frame: `source:${layer.id}`, readOnly, ySign: -1,
    viewState, size: surfaceSize, populations: annotationPopulations, layerOptions: [{ id: layer.id, name: layer.name }] });

  const showGene = async (event: FormEvent) => {
    event.preventDefault();
    if (!geneInput.trim()) return;
    setBusy(true); setError("");
    try {
      const result = await api.spatialFeatureValues(projectKey, layer, geneInput.trim(), 20000);
      setExpression(result);
      onSelectSpot(null);
    } catch (cause) { setError(String(cause)); }
    finally { setBusy(false); }
  };

  return <div className="st-deck-workspace">
    <div className="st-deck-toolbar">
      <button className="compact-control" onClick={() => { if (annotations.canLeave()) onBack(); }} title="Return to mechanomics map"><Layers3 /> Mechanomics</button>
      <span className="st-deck-title" title={layer.name}>{layer.name}</span>
      <span className="st-deck-frame">{spatialSourceUnit(layer)} · source view{layer.active_transform_id ? " · overlay registered" : ""}</span>
      <form className="st-deck-gene" onSubmit={(event) => void showGene(event)}><input aria-label={isMsi ? "m/z" : "Gene symbol or ID"} placeholder={isMsi ? "m/z" : "Gene"} value={geneInput} onChange={(event) => setGeneInput(event.target.value)} /><button className="compact-control" disabled={busy || !geneInput.trim()} title={isMsi ? "Color spots by ion intensity (10 ppm)" : "Color spots by gene expression"} aria-label={isMsi ? "Show ion intensity" : "Show gene expression"}><Search /></button></form>
      {expression && <button className="compact-control" title={isMsi ? "Clear ion coloring" : "Clear gene coloring"} aria-label={isMsi ? "Clear ion coloring" : "Clear gene coloring"} onClick={() => { setExpression(null); setGeneInput(""); onSelectSpot(null); }}><X /></button>}
      <button className="compact-control" title="Fit spots to view" aria-label="Fit spots to view" disabled={!bounds} onClick={fitView}><Focus /></button>
      {annotations.toolbar}
      <button className="compact-control" title={isMsi ? "Inspect m/z intensities" : "Inspect genes and reference image"} aria-label={isMsi ? "Inspect m/z intensities" : "Inspect genes and reference image"} onClick={onDetails}><Info /></button>
    </div>
    <div className="st-deck-surface" ref={surfaceRef}>
      <DeckGL
        views={new OrthographicView({ id: "st-ortho" })}
        viewState={viewState}
        onViewStateChange={({ viewState: nextViewState }) => setViewState(nextViewState)}
        controller={{ dragPan: !annotations.drawing, scrollZoom: !annotations.drawing, doubleClickZoom: !annotations.active }}
        layers={[...layers, ...annotations.layers]}
        pickingRadius={4}
        getCursor={({ isDragging, isHovering }: { isDragging: boolean; isHovering: boolean }) => isDragging ? "grabbing" : isHovering ? "pointer" : "grab"}
        getTooltip={({ object, layer: pickedLayer }: any) => pickedLayer?.id?.startsWith("annotation-") ? object?.name ?? null : object ? `${object.barcode}\n${expression ? `${values.get(object.barcode) ?? 0} ${expression.feature_name} ${expression.unit}` : isMsi ? `${object.total_intensity ?? 0} total intensity` : `${Math.round(object.total_counts ?? 0)} total counts`}` : null}
        onClick={({ object }: { object?: SpatialSpot }) => { if (!annotations.active) onSelectSpot(object ? { ...object, feature_name: expression?.feature_name, feature_value: expression ? values.get(object.barcode) ?? 0 : undefined, feature_unit: expression?.unit } : null); }}
      />
      {annotations.overlay}
      {annotations.panel}
      {!page && !error && <div className="st-deck-message" role="status">Loading spots…</div>}
      {error && <div className="st-deck-message error" role="alert">{error}</div>}
      {page && !spots.length && <div className="st-deck-message">No positioned spots to display</div>}
    </div>
    <div className="st-deck-status" role="status"><span>{spots.length.toLocaleString()} / {page?.positioned_spots.toLocaleString() ?? "—"} spots shown</span><span>{expression ? `${expression.feature_name} · ${expression.unit}` : "Spot positions"}</span><span>{selectedSpot ? selectedSpot.barcode : `Source X/Y (${spatialSourceUnit(layer)})`}</span></div>
  </div>;
}

export function SpatialSpotInspector({ layer, spot, frame = "source" }: { layer: ModalityLayer; spot: SelectedSpatialSpot | null; frame?: "source" | "stage_um" }) {
  const unit = frame === "stage_um" ? "µm" : spatialSourceUnit(layer);
  const isMsi = layer.modality === "spatial_metabolomics";
  const label = frame === "stage_um" ? "Stage" : "Source";
  return <div className="st-spot-inspector"><span className="eyebrow">{spatialModalityLabel(layer)}</span><h2>{spot ? spot.barcode : layer.name}</h2><p>{frame === "stage_um" ? "Registered overlay · stage µm" : `${unit} · source coordinates`}</p>{spot ? <dl>
    <div><dt>{label} X</dt><dd>{spot.x.toLocaleString()} {unit}</dd></div>
    <div><dt>{label} Y</dt><dd>{spot.y.toLocaleString()} {unit}</dd></div>
    <div><dt>{isMsi ? "Total intensity" : "Total counts"}</dt><dd>{(isMsi ? spot.total_intensity : spot.total_counts)?.toLocaleString() ?? "—"}</dd></div>
    <div><dt>{isMsi ? "Detected features" : "Detected genes"}</dt><dd>{(isMsi ? spot.detected_features : spot.detected_genes)?.toLocaleString() ?? "—"}</dd></div>
    {isMsi && <div><dt>Normalization</dt><dd>{String(layer.metadata.normalization ?? "Unspecified")}</dd></div>}
    {spot.feature_name && <div><dt>{spot.feature_name}</dt><dd>{spot.feature_value?.toLocaleString(undefined, {maximumSignificantDigits: 6}) ?? 0} {spot.feature_unit}</dd></div>}
  </dl> : <p>No spot selected</p>}</div>;
}
