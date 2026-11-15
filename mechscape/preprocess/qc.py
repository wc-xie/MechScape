"""
Per-stage QC figures + a self-contained HTML report.

Style follows ``analysis/graphical-style.md``: cividis sequential, thin axes,
no frame/grid, editable-PDF font types.  Reports land in ``<store>.qc/`` next to
the zarr store.
"""

from __future__ import annotations

import base64
import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

GROUP_COLORS = {"wt": "#717171", "green": "#1e5c2e", "blue": "#074e61", "experi": "#a00000"}


def apply_style() -> None:
    plt.rcParams.update(
        {
            "figure.dpi": 110,
            "savefig.dpi": 110,
            "font.size": 8,
            "axes.linewidth": 0.25,
            "axes.grid": False,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "xtick.major.width": 0.25,
            "ytick.major.width": 0.25,
            "image.cmap": "cividis",
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
        }
    )


def _fig_to_uri(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _write_html(out_dir: Path, stage: str, sample_id: str, figures: list[tuple[str, str]],
                stats: dict[str, Any]) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in stats.items())
    imgs = "".join(
        f"<figure><img src='{uri}'><figcaption>{cap}</figcaption></figure>" for cap, uri in figures
    )
    html = f"""<!doctype html><meta charset=utf-8>
<title>{sample_id} — {stage} QC</title>
<style>
 body{{font:13px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;margin:2rem;max-width:960px;color:#1a1a1a}}
 h1{{font-size:1.3rem}} table{{border-collapse:collapse;margin:1rem 0}}
 th,td{{border:1px solid #ddd;padding:.3rem .6rem;text-align:left}} th{{background:#f6f6f6}}
 figure{{margin:1.5rem 0}} img{{max-width:100%;border:1px solid #eee}}
 figcaption{{color:#666;font-size:.85rem;margin-top:.3rem}}
</style>
<h1>{sample_id} &mdash; {stage} QC</h1>
<p>generated {datetime.now(timezone.utc).isoformat(timespec='seconds')}</p>
<table>{rows}</table>
{imgs}
"""
    path = out_dir / f"{stage}.html"
    path.write_text(html, encoding="utf-8")
    return path


# --------------------------------------------------------------------------- #
# stage 1
# --------------------------------------------------------------------------- #
def tilt_merge_report(sample_id: str, merge_result, out_dir: Path) -> Path:
    apply_style()
    figs: list[tuple[str, str]] = []

    ci = merge_result.coord_info
    tiles = ci.get("tile_positions", [])
    if tiles:
        fig, ax = plt.subplots(figsize=(5, 4))
        b = ci["canvas_bounds_mm"]
        for t in tiles:
            ax.plot(t["stage_x_mm"], t["stage_y_mm"], "o", ms=3, color=GROUP_COLORS["blue"])
        ax.add_patch(
            plt.Rectangle((b["min_x"], b["min_y"]), b["max_x"] - b["min_x"], b["max_y"] - b["min_y"],
                          fill=False, lw=0.5, ec=GROUP_COLORS["experi"])
        )
        ax.set_aspect("equal")
        ax.set_xlabel("stage x (mm)")
        ax.set_ylabel("stage y (mm)")
        ax.set_title(f"{len(tiles)} tiles")
        figs.append(("Tile stage positions and merged canvas bounds.", _fig_to_uri(fig)))

    thumb = merge_result.downscales.get(
        max(merge_result.downscales) if merge_result.downscales else None
    )
    if thumb is None:
        thumb = merge_result.image[:: max(1, merge_result.image.shape[0] // 800)]
    fig, ax = plt.subplots(figsize=(5, 5))
    ax.imshow(thumb)
    ax.set_axis_off()
    ax.set_title("merged tissue image")
    figs.append(("Merged optical image (downscaled preview).", _fig_to_uri(fig)))

    px = ci.get("image_size_pixels", {})
    stats = {
        "tiles": merge_result.n_tiles,
        "merged size (px)": f"{px.get('width', '?')} x {px.get('height', '?')}",
        "physical size (mm)": (
            f"{merge_result.summary.get('physical_size_mm', {}).get('width', 0):.2f} x "
            f"{merge_result.summary.get('physical_size_mm', {}).get('height', 0):.2f}"
        ),
        "µm / pixel": f"{1e6 / ci['pixel_to_meter_ratio']:.4f}",
        "downscales": ", ".join(f"{f}x" for f in merge_result.downscales) or "none",
    }
    return _write_html(out_dir, "tilt_merge", sample_id, figs, stats)


# --------------------------------------------------------------------------- #
# stage 2
# --------------------------------------------------------------------------- #
def build_layer_report(sample_id: str, adata, tissue_thumb: Optional[np.ndarray], out_dir: Path,
                       extent_um: Optional[tuple[float, float, float, float]] = None) -> Path:
    apply_style()
    figs: list[tuple[str, str]] = []
    sp = adata.obsm["spatial"]

    fig, ax = plt.subplots(figsize=(5, 5))
    if tissue_thumb is not None and extent_um is not None:
        ax.imshow(tissue_thumb, extent=extent_um, origin="upper", alpha=0.7)
    ax.scatter(sp[:, 0], sp[:, 1], s=14, c=GROUP_COLORS["experi"], edgecolors="white", linewidths=0.3)
    ax.set_aspect("equal")
    ax.set_xlabel("x (µm)")
    ax.set_ylabel("y (µm)")
    ax.set_title(f"{adata.n_obs} sites")
    figs.append(("Measurement-site positions over the tissue image.", _fig_to_uri(fig)))

    finite = [v for v in adata.var_names if np.isfinite(adata[:, v].X).any()]
    if finite:
        fig, axes = plt.subplots(1, min(4, len(finite)), figsize=(3 * min(4, len(finite)), 2.6))
        axes = np.atleast_1d(axes)
        for ax, v in zip(axes, finite[:4]):
            vals = np.asarray(adata[:, v].X).ravel()
            vals = vals[np.isfinite(vals)]
            ax.hist(vals, bins=24, color=GROUP_COLORS["blue"])
            ax.set_title(f"{v}\n({adata.var.loc[v, 'unit'] or '–'})", fontsize=7)
        figs.append(("Per-channel value distributions.", _fig_to_uri(fig)))

    n_missing = int(np.isnan(np.asarray(adata.X)).all(axis=1).sum())
    stats = {
        "sites": adata.n_obs,
        "channels": adata.n_vars,
        "channels with data": len(finite),
        "sites with no channel data": n_missing,
        "x range (µm)": f"{sp[:, 0].min():.0f} .. {sp[:, 0].max():.0f}",
        "y range (µm)": f"{sp[:, 1].min():.0f} .. {sp[:, 1].max():.0f}",
    }
    return _write_html(out_dir, "build_layer", sample_id, figs, stats)


# --------------------------------------------------------------------------- #
# stage 3
# --------------------------------------------------------------------------- #
def register_report(sample_id: str, metrics: dict[str, Any], overlay: Optional[np.ndarray],
                    out_dir: Path) -> Path:
    apply_style()
    figs: list[tuple[str, str]] = []
    if overlay is not None:
        fig, ax = plt.subplots(figsize=(5, 5))
        ax.imshow(overlay)
        ax.set_axis_off()
        ax.set_title("sites on registered image")
        figs.append(("Sites overlaid on the registered tissue image.", _fig_to_uri(fig)))

    resid = metrics.get("residuals_px")
    if resid is not None and len(resid):
        fig, ax = plt.subplots(figsize=(4, 2.6))
        ax.bar(range(len(resid)), resid, color=GROUP_COLORS["experi"])
        ax.set_xlabel("landmark")
        ax.set_ylabel("residual (px)")
        figs.append(("Per-landmark registration residual.", _fig_to_uri(fig)))

    stats = {k: v for k, v in metrics.items() if k != "residuals_px"}
    return _write_html(out_dir, "register", sample_id, figs, stats)
