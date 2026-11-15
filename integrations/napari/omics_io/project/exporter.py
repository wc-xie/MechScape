"""
MechScape Project Exporter

Exports registered and labelled OmicsLayer data from a MechScapeProject to
YAML, CSV, and/or JSON formats in the configured output directory.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .project import MechScapeProject, ProjectLayer, ProjectSample


class ProjectExporter:
    """
    Export all loaded OmicsLayers in a project to the output directory.

    Args:
        project:    The MechScapeProject to export.
        output_dir: Override project.output_dir if provided.
    """

    def __init__(
        self,
        project: MechScapeProject,
        output_dir: Optional[Path] = None,
    ) -> None:
        self.project = project
        self.output_dir = Path(output_dir) if output_dir else project.project_dir / project.output_dir

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def export_all(self, formats: Optional[List[str]] = None) -> Dict[str, List[str]]:
        """
        Export in all requested formats.

        Args:
            formats: List of formats to export. None = use project.export_formats.

        Returns:
            Dict mapping format name to list of written file paths.
        """
        fmt_list = formats if formats is not None else self.project.export_formats
        results: Dict[str, List[str]] = {}
        if "yaml" in fmt_list:
            results["yaml"] = self.export_yaml()
        if "csv" in fmt_list:
            results["csv"] = self.export_csv()
        if "json" in fmt_list:
            results["json"] = self.export_json()
        return results

    def export_yaml(self) -> List[str]:
        """
        Save each loaded OmicsLayer back to YAML in the output directory.

        Returns:
            List of written file paths.
        """
        from omics_io.plugins import get_omics_registry
        registry = get_omics_registry()
        written: List[str] = []

        for sample in self.project.samples:
            sample_dir = self.output_dir / sample.id
            sample_dir.mkdir(parents=True, exist_ok=True)

            for pl in sample.layers:
                if not pl.is_loaded():
                    continue
                omics_layer = pl._loaded
                # Derive filename from source path stem
                src_stem = pl.path.stem
                out_path = sample_dir / f"{src_stem}.yaml"
                try:
                    # Try the loader registered for this layer type, fall back
                    # to the layer's own save_to_yaml() method.
                    saved = False
                    try:
                        loader = registry.get_loader(pl.type)
                        loader.save(omics_layer, out_path)
                        saved = True
                    except (ValueError, AttributeError):
                        pass

                    if not saved:
                        if hasattr(omics_layer, "save_to_yaml"):
                            omics_layer.save_to_yaml(out_path)
                        else:
                            continue
                    written.append(str(out_path))
                except Exception as exc:
                    print(f"[MechScape] Warning: YAML export failed for {pl.path}: {exc}")

        return written

    def export_csv(self) -> List[str]:
        """
        Write one CSV per sample with per-niche measurements.

        Columns: niche_id, sample_id, layer_type, pos_y, pos_x, label, <channel names>

        Returns:
            List of written file paths.
        """
        import pandas as pd  # imported here to keep pandas optional at module level

        written: List[str] = []
        self.output_dir.mkdir(parents=True, exist_ok=True)

        for sample in self.project.samples:
            rows = []
            for pl in sample.layers:
                rows.extend(self._build_niche_rows(sample, pl))

            if not rows:
                continue

            df = pd.DataFrame(rows)
            out_path = self.output_dir / f"{sample.id}_niches.csv"
            df.to_csv(out_path, index=False)
            written.append(str(out_path))

        return written

    def export_json(self) -> List[str]:
        """
        Write a single project_summary.json with step results and per-layer niche statistics.

        Returns:
            Single-element list with the output file path, or empty list on failure.
        """
        self.output_dir.mkdir(parents=True, exist_ok=True)

        summary: Dict[str, Any] = {
            "project": self.project.name,
            "version": self.project.version,
            "exported_at": __import__("datetime").datetime.now().isoformat(),
            "steps": [
                {
                    "id": s.id,
                    "type": s.type,
                    "status": s.status.value,
                    "result": s.result,
                }
                for s in self.project.steps
            ],
            "samples": [],
        }

        for sample in self.project.samples:
            sample_entry: Dict[str, Any] = {
                "id": sample.id,
                "label": sample.label,
                "group": sample.group,
                "layers": [],
            }
            for pl in sample.layers:
                layer_entry: Dict[str, Any] = {
                    "type": pl.type,
                    "path": str(pl.path),
                    "role": pl.role,
                    "loaded": pl.is_loaded(),
                }
                if pl.is_loaded():
                    omics_layer = pl._loaded
                    layer_entry["niche_count"] = omics_layer.get_niche_count()
                    layer_entry["channels"] = omics_layer.get_channel_names()
                sample_entry["layers"].append(layer_entry)
            summary["samples"].append(sample_entry)

        out_path = self.output_dir / "project_summary.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, default=str)

        return [str(out_path)]

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _build_niche_rows(
        self, sample: ProjectSample, pl: ProjectLayer
    ) -> List[Dict[str, Any]]:
        """Build a list of flat dicts (one per niche) for CSV output."""
        if not pl.is_loaded():
            return []
        omics_layer = pl._loaded
        rows: List[Dict[str, Any]] = []
        for niche in omics_layer.niches:
            pos = niche.position
            row: Dict[str, Any] = {
                "niche_id": niche.id,
                "sample_id": sample.id,
                "layer_type": pl.type,
                "pos_y": float(pos[0]) if len(pos) > 0 else 0.0,
                "pos_x": float(pos[1]) if len(pos) > 1 else 0.0,
                "label": niche.metadata.get("label", ""),
            }
            # Flatten scalar channel values
            for ch_name, ch_val in niche.channels.items():
                if isinstance(ch_val, (int, float, str, bool)) or ch_val is None:
                    row[f"ch_{ch_name}"] = ch_val
            rows.append(row)
        return rows
