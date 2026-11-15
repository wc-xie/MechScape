"""
Stage 3 — coordinate registration.

Pure op over the store: compute a transform that brings the tissue image into
alignment with the measurement sites, and attach it to the coordinate graph as
the ``registered`` system.  Interactive landmark picking in the web app produces
exactly the ``image_landmarks_px`` / ``site_landmarks_um`` arrays this op
consumes, so an interactive run and ``mechscape run`` converge.
"""

from __future__ import annotations

import json
import warnings
from typing import Any

import numpy as np

from mechscape.science.registration.contour import icp, image_contour, points_hull
from mechscape.science.registration.landmark import fit_affine, fit_tps, jacobian_stats, landmark_residuals
from mechscape.science.registration.manual import manual_correction
from mechscape.io.hashing import combined_hash, hash_config
from mechscape.models.provenance import OpRecord
from mechscape.science.spatial import affine_2d, pixel_to_stage_um
from mechscape.io.store import IMAGE_KEY, TABLE_KEY, MechStore
from mechscape.models.config import RegisterConfig
from mechscape.application.processing.qc import register_report

OP_VERSION = "0.1.0"
OP_NAME = "register"


def register(store: MechStore, cfg: RegisterConfig, *, force: bool = False, qc: bool = True) -> dict:
    """Run stage 3 against ``store``.  Returns metrics incl. residuals."""
    if IMAGE_KEY not in store.sdata.images or TABLE_KEY not in store.sdata.tables:
        raise RuntimeError("register needs both a tissue image (stage 1) and a table (stage 2)")

    chash = combined_hash(hash_config(cfg), _store_state_hash(store))
    prior = _last_run(store)
    if prior and prior.get("content_hash") == chash and not force:
        return {**prior.get("metrics", {}), "skipped": True}

    su = store.manifest["stage_um"]
    upp, ox, oy = su["um_per_pixel"], su["origin_x_um"], su["origin_y_um"]
    pix2stage = np.array([[upp, 0, ox], [0, upp, oy], [0, 0, 1]], float)  # (x,y) px -> stage µm
    sites_um = np.asarray(store.sdata.tables[TABLE_KEY].obsm["spatial"], dtype=float)

    tps_dict: dict | None = None
    metrics: dict[str, Any] = {"method": cfg.method}

    if cfg.method == "manual":
        correction = manual_correction(
            tuple(cfg.translate_um), tuple(cfg.scale), cfg.rotation_deg,
            about=tuple(sites_um.mean(0)) if len(sites_um) else None,
        )
        image_to_registered = correction @ pix2stage

    elif cfg.method in ("landmark_affine", "landmark_tps"):
        src = np.asarray(cfg.image_landmarks_px, dtype=float)
        dst = np.asarray(cfg.site_landmarks_um, dtype=float)
        if len(src) < 3 or len(src) != len(dst):
            raise ValueError("landmark methods need >= 3 matched image/site landmark pairs")
        if cfg.method == "landmark_affine":
            image_to_registered = fit_affine(src, dst, model="affine")
            metrics.update(landmark_residuals(image_to_registered, src, dst))
        else:
            tps = fit_tps(src, dst, smoothing=cfg.tps_smoothing)
            image_to_registered = tps.affine_part
            tps_dict = tps.to_dict()
            metrics.update(landmark_residuals(tps, src, dst))
            metrics["note"] = (
                "TPS non-linear component recorded in manifest['registration']; "
                "the `registered` graph transform is its affine part"
            )
        metrics.update(jacobian_stats(image_to_registered, dst))

    elif cfg.method == "contour_icp":
        img = _coarsest_image(store)
        img_contour_px = image_contour(img)
        # contour pixels are at the coarsest level -> rescale to full-res, then to stage µm
        full_w = _full_width(store)
        scale_to_full = full_w / img.shape[1]
        cont_stage = (pix2stage @ np.c_[
            img_contour_px * scale_to_full, np.ones(len(img_contour_px))
        ].T).T[:, :2]
        try:
            hull = points_hull(sites_um, alpha=None)
        except Exception:
            hull = sites_um
        correction, err, iters = icp(
            cont_stage, hull, max_iterations=cfg.icp_max_iterations, tolerance=cfg.icp_tolerance
        )
        image_to_registered = correction @ pix2stage
        metrics.update({"icp_mean_nn_um": err, "icp_iterations": iters,
                        "n_contour_pts": int(len(img_contour_px))})
    else:  # pragma: no cover - guarded by pydantic
        raise ValueError(f"unknown method {cfg.method!r}")

    store.set_registered_transform(affine_2d(image_to_registered))

    reg_record = {
        "method": cfg.method,
        "image_to_registered": np.asarray(image_to_registered).tolist(),
        "params": cfg.model_dump(mode="json"),
    }
    if tps_dict:
        reg_record["thin_plate_spline"] = tps_dict
    store.manifest["registration"] = reg_record
    store.persist_attrs()

    if qc:
        overlay = _overlay(store, image_to_registered, sites_um)
        metrics["qc_report"] = str(
            register_report(store.sample_id, metrics, overlay, store.qc_dir)
        )

    store.add_provenance(
        OpRecord(
            op=OP_NAME, op_version=OP_VERSION,
            params=cfg.model_dump(mode="json"),
            inputs={"n_sites": int(len(sites_um)), "n_landmarks": len(cfg.image_landmarks_px)},
            outputs={"coordinate_system": "registered"},
            metrics=metrics, content_hash=chash,
        )
    )
    return metrics


# --------------------------------------------------------------------------- #
def _coarsest_image(store: MechStore) -> np.ndarray:
    img = store.sdata.images[IMAGE_KEY]
    node = img[list(img.keys())[-1]] if hasattr(img, "keys") else img
    arr = node["image"] if hasattr(node, "__getitem__") and not hasattr(node, "data") else node
    data = np.asarray(getattr(arr, "data", arr))
    return np.moveaxis(data, 0, -1) if data.ndim == 3 else data


def _full_width(store: MechStore) -> int:
    img = store.sdata.images[IMAGE_KEY]
    if hasattr(img, "keys"):
        return int(np.asarray(img["scale0"]["image"].shape)[-1])
    return int(np.asarray(img.shape)[-1])


def _overlay(store: MechStore, image_to_registered: np.ndarray, sites_um: np.ndarray):
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        img = _coarsest_image(store)
        h, w = img.shape[:2]
        sf = _full_width(store) / w
        # map the 4 image corners (coarse px * sf) into registered µm
        corners = np.array([[0, 0], [w, 0], [w, h], [0, h]], float) * sf
        m = np.asarray(image_to_registered)
        reg = (m @ np.c_[corners, np.ones(4)].T).T[:, :2]
        extent = (reg[:, 0].min(), reg[:, 0].max(), reg[:, 1].max(), reg[:, 1].min())
        fig, ax = plt.subplots(figsize=(5, 5))
        ax.imshow(img, extent=extent, origin="upper", alpha=0.7)
        ax.scatter(sites_um[:, 0], sites_um[:, 1], s=10, c="#a00000", edgecolors="white", lw=0.3)
        ax.set_aspect("equal")
        ax.set_axis_off()
        import io as _io

        buf = _io.BytesIO()
        fig.savefig(buf, format="png", bbox_inches="tight")
        plt.close(fig)
        from PIL import Image

        buf.seek(0)
        return np.asarray(Image.open(buf).convert("RGB"))
    except Exception as exc:  # QC overlay is best-effort
        warnings.warn(f"registration overlay failed: {exc}")
        return None


def _store_state_hash(store: MechStore) -> str:
    prov = store.provenance()
    parts = [json.dumps(prov.get(op, []), sort_keys=True, default=str)
             for op in ("tilt_merge", "build_layer", "migrate")]
    return combined_hash(*parts)


def _last_run(store: MechStore) -> dict | None:
    runs = store.provenance().get(OP_NAME, [])
    return runs[-1] if runs else None
