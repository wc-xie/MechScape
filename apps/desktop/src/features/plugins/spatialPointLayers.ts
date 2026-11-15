import type { ModalityLayer } from "../../api/client";

export function isSpatialPointLayer(layer: ModalityLayer): boolean {
  return layer.modality === "spatial_transcriptomics" || layer.modality === "spatial_metabolomics";
}

export function spatialModalityLabel(layer: ModalityLayer): string {
  return layer.modality === "spatial_metabolomics" ? "Spatial metabolomics" : "Spatial transcriptomics";
}

export function spatialSourceUnit(layer: ModalityLayer): string {
  return layer.unit === "um" ? "\u00b5m" : layer.unit === "source pixels" ? "px" : "source units";
}
