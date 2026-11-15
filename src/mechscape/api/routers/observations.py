from __future__ import annotations
from mechscape.api.context import (
    _unkey,
    coarsest_image_png,
    delete_sites,
    deleted_sites_json,
    observation_matrix,
    parameter_table,
    qi_channel_range,
    qi_image_png,
    qi_rois_json,
    reset_site_positions,
    restore_deleted_sites,
    scan_image_png,
    scans_json,
    sites_geojson,
    update_site_positions,
)
import json
from typing import Any, Optional
from fastapi import Depends, HTTPException
from fastapi.responses import Response


def register_routes(app, context):
    auth = context.auth

    @app.get("/projects/{key}/image", dependencies=[Depends(auth)])
    def image(key: str, cs: str = "stage_um") -> Response:
        store = context.srv.get_store(_unkey(key))
        if "tissue" not in store.sdata.images:
            raise HTTPException(
                404,
                "This project has no tissue image. AFM scans and derived layers remain available.",
            )
        (png, meta) = coarsest_image_png(store, cs)
        return Response(
            png,
            media_type="image/png",
            headers={
                "X-Image-Meta": json.dumps(meta),
                "Access-Control-Expose-Headers": "X-Image-Meta",
            },
        )

    context.image = image

    @app.get("/projects/{key}/sites", dependencies=[Depends(auth)])
    def sites(
        key: str,
        collection_id: str = "",
        frequency_hz: Optional[float] = None,
        bbox: str = "",
        channels: str = "",
        limit: int = 100000,
    ) -> dict:
        if not 1 <= limit <= 100000:
            raise HTTPException(400, "limit must be 1..100000")
        parsed_bbox = None
        if bbox:
            try:
                parsed_bbox = tuple((float(item) for item in bbox.split(",")))
                if len(parsed_bbox) != 4:
                    raise ValueError
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, "bbox must be x0,y0,x1,y1") from exc
        try:
            requested_channels = [
                item.strip() for item in channels.split(",") if item.strip()
            ] or None
            return sites_geojson(
                context.srv.get_store(_unkey(key)),
                collection_id=collection_id,
                frequency_hz=frequency_hz,
                bbox=parsed_bbox,
                channels=requested_channels,
                limit=limit,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    context.sites = sites

    @app.get("/projects/{key}/qi-rois", dependencies=[Depends(auth)])
    def qi_rois(key: str, cs: str = "stage_um") -> dict:
        if cs not in {"stage_um", "registered"}:
            raise HTTPException(400, "cs must be stage_um or registered")
        try:
            return qi_rois_json(context.srv.get_store(_unkey(key)), cs)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    context.qi_rois = qi_rois

    @app.get("/projects/{key}/qi-rois/range", dependencies=[Depends(auth)])
    def qi_roi_range(
        key: str, channel: str, low: float = 2.0, high: float = 98.0, log: bool = False
    ) -> dict:
        """Shared contrast limits for displaying every QI map of one channel."""
        if not 0 <= low < high <= 100:
            raise HTTPException(400, "QI contrast percentiles must satisfy 0 <= low < high <= 100")
        try:
            return qi_channel_range(
                context.srv.get_store(_unkey(key)), channel, low=low, high=high, log=log
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    context.qi_roi_range = qi_roi_range

    @app.get("/projects/{key}/qi-rois/{roi_id}/image", dependencies=[Depends(auth)])
    def qi_roi_image(
        key: str,
        roi_id: str,
        channel: str,
        low: float = 2.0,
        high: float = 98.0,
        palette: str = "viridis",
        cs: str = "stage_um",
        vmin: Optional[float] = None,
        vmax: Optional[float] = None,
        log: bool = False,
    ) -> Response:
        if cs not in {"stage_um", "registered"}:
            raise HTTPException(400, "cs must be stage_um or registered")
        if not 0 <= low < high <= 100:
            raise HTTPException(400, "QI contrast percentiles must satisfy 0 <= low < high <= 100")
        if (vmin is None) != (vmax is None) or (vmin is not None and (not vmin < vmax)):
            raise HTTPException(400, "vmin and vmax must be given together with vmin < vmax")
        if palette not in {"viridis", "cividis", "magma", "gray"}:
            raise HTTPException(400, "unsupported QI palette")
        try:
            (png, meta) = qi_image_png(
                context.srv.get_store(_unkey(key)),
                roi_id,
                channel,
                low=low,
                high=high,
                palette=palette,
                coord_system=cs,
                vmin=vmin,
                vmax=vmax,
                log=log,
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return Response(
            png,
            media_type="image/png",
            headers={"X-QI-Meta": json.dumps(meta), "Access-Control-Expose-Headers": "X-QI-Meta"},
        )

    context.qi_roi_image = qi_roi_image

    @app.get("/projects/{key}/scans", dependencies=[Depends(auth)])
    def scans(key: str, collection_id: str = "", bbox: str = "", cs: str = "stage_um") -> dict:
        if cs not in {"stage_um", "registered"}:
            raise HTTPException(400, "cs must be stage_um or registered")
        parsed_bbox = None
        if bbox:
            try:
                parsed_bbox = tuple((float(item) for item in bbox.split(",")))
                if len(parsed_bbox) != 4:
                    raise ValueError
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, "bbox must be x0,y0,x1,y1") from exc
        try:
            return scans_json(
                context.srv.get_store(_unkey(key)),
                collection_id=collection_id,
                bbox=parsed_bbox,
                coord_system=cs,
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    context.scans = scans

    @app.get("/projects/{key}/scans/{scan_id}/image", dependencies=[Depends(auth)])
    def scan_image(
        key: str,
        scan_id: str,
        quantity: str,
        frequency_hz: Optional[float] = None,
        low: float = 2.0,
        high: float = 98.0,
        palette: str = "viridis",
        cs: str = "stage_um",
    ) -> Response:
        if cs not in {"stage_um", "registered"}:
            raise HTTPException(400, "cs must be stage_um or registered")
        if not quantity.strip():
            raise HTTPException(400, "quantity is required")
        if not 0 <= low < high <= 100:
            raise HTTPException(400, "contrast percentiles must satisfy 0 <= low < high <= 100")
        if palette not in {"viridis", "cividis", "magma", "gray"}:
            raise HTTPException(400, "unsupported scan palette")
        try:
            (png, meta) = scan_image_png(
                context.srv.get_store(_unkey(key)),
                scan_id,
                quantity,
                frequency_hz=frequency_hz,
                low=low,
                high=high,
                palette=palette,
                coord_system=cs,
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return Response(
            png,
            media_type="image/png",
            headers={
                "X-Scan-Meta": json.dumps(meta),
                "Access-Control-Expose-Headers": "X-Scan-Meta",
            },
        )

    context.scan_image = scan_image

    @app.get("/projects/{key}/observations", dependencies=[Depends(auth)])
    def observations(
        key: str,
        offset: int = 0,
        limit: int = 5000,
        bbox: str = "",
        channels: str = "",
        collection_id: str = "",
        frequency_hz: Optional[float] = None,
        format: str = "json",
        include_excluded: bool = False,
    ) -> Any:
        """Return a page of niche observations, optionally clipped to x0,y0,x1,y1."""
        import numpy as np

        store = context.srv.get_store(_unkey(key))
        if "mech" not in store.sdata.tables:
            return {"offset": 0, "limit": limit, "total": 0, "rows": [], "channels": []}
        adata = parameter_table(store)
        available = list(map(str, adata.var_names))
        requested = [item for item in channels.split(",") if item] or available
        unknown = [item for item in requested if item not in available]
        if unknown:
            raise HTTPException(400, f"unknown channels: {', '.join(unknown)}")
        if offset < 0 or not 1 <= limit <= 100000:
            raise HTTPException(400, "offset must be non-negative and limit must be 1..100000")
        coords = np.asarray(adata.obsm["spatial"], dtype=float)
        mask = np.ones(adata.n_obs, dtype=bool)
        if not include_excluded:
            from mechscape.io.workspace import excluded_niche_ids

            mask &= (
                ~adata.obs["niche_id"].astype(str).isin(excluded_niche_ids(store.path)).to_numpy()
            )
        if collection_id:
            if "collection_id" not in adata.obs:
                raise HTTPException(
                    400, "collection filtering is unavailable for this legacy project"
                )
            mask &= adata.obs["collection_id"].astype(str).to_numpy() == collection_id
        if bbox:
            try:
                (x0, y0, x1, y1) = [float(item) for item in bbox.split(",")]
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, "bbox must be x0,y0,x1,y1") from exc
            mask &= (
                (coords[:, 0] >= min(x0, x1))
                & (coords[:, 0] <= max(x0, x1))
                & (coords[:, 1] >= min(y0, y1))
                & (coords[:, 1] <= max(y0, y1))
            )
        matched = np.flatnonzero(mask)
        page = matched[offset : offset + limit]
        try:
            matrix = observation_matrix(adata, requested, frequency_hz)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        records = []
        for row_index in page:
            obs = adata.obs.iloc[int(row_index)]
            record: dict[str, Any] = {
                "niche_id": str(obs.get("niche_id", row_index)),
                "label": str(obs.get("label", "unknown")),
                "x": float(coords[row_index, 0]),
                "y": float(coords[row_index, 1]),
                "collection_id": str(obs.get("collection_id", "")),
                "acquisition_id": str(obs.get("acquisition_id", "")),
                "method": str(obs.get("method", "")),
                "sampling_x_um": float(obs.get("sampling_x_um", 0.0)),
                "sampling_y_um": float(obs.get("sampling_y_um", 0.0)),
            }
            for column_index, channel in enumerate(requested):
                value = matrix[row_index, column_index]
                record[channel] = float(value) if np.isfinite(value) else None
            records.append(record)
        if format == "arrow":
            try:
                import pyarrow as pa
            except ImportError as exc:
                raise HTTPException(501, "Arrow export requires the server extra") from exc
            sink = pa.BufferOutputStream()
            table = pa.Table.from_pylist(records)
            with pa.ipc.new_stream(sink, table.schema) as writer:
                writer.write_table(table)
            return Response(
                sink.getvalue().to_pybytes(), media_type="application/vnd.apache.arrow.stream"
            )
        if format != "json":
            raise HTTPException(400, "format must be json or arrow")
        return {
            "offset": offset,
            "limit": limit,
            "total": int(len(matched)),
            "rows": records,
            "channels": requested,
            "frequency_hz": frequency_hz,
        }

    context.observations = observations

    @app.put("/projects/{key}/sites/positions", dependencies=[Depends(auth)])
    def put_site_positions(key: str, body: dict) -> dict:
        """Persist manually placed niche centres (stage µm), with provenance."""
        context.writable(key)
        positions = body.get("positions")
        if not isinstance(positions, list):
            raise HTTPException(400, "positions must be a list of {niche_id, x, y}")
        try:
            return update_site_positions(
                context.srv.get_store(_unkey(key)), positions, reason=str(body.get("reason", ""))
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc

    context.put_site_positions = put_site_positions

    @app.post("/projects/{key}/sites/positions/reset", dependencies=[Depends(auth)])
    def reset_positions(key: str, body: Optional[dict] = None) -> dict:
        """Restore acquisition coordinates for the given niches (all when omitted)."""
        context.writable(key)
        niche_ids = (body or {}).get("niche_ids") or None
        try:
            return reset_site_positions(context.srv.get_store(_unkey(key)), niche_ids)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    context.reset_positions = reset_positions

    @app.get("/projects/{key}/sites/deleted", dependencies=[Depends(auth)])
    def list_deleted_sites(key: str) -> dict:
        """Archived (deleted) niches that can still be restored."""
        return deleted_sites_json(context.srv.get_store(_unkey(key)))

    context.list_deleted_sites = list_deleted_sites

    @app.post("/projects/{key}/sites/delete", dependencies=[Depends(auth)])
    def delete_niches(key: str, body: dict) -> dict:
        """Remove niches from the measurement table into a restorable archive."""
        context.writable(key)
        niche_ids = body.get("niche_ids")
        if not isinstance(niche_ids, list) or not niche_ids:
            raise HTTPException(400, "niche_ids must be a non-empty list")
        try:
            return delete_sites(
                context.srv.get_store(_unkey(key)), niche_ids, reason=str(body.get("reason", ""))
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    context.delete_niches = delete_niches

    @app.post("/projects/{key}/sites/restore", dependencies=[Depends(auth)])
    def restore_niches(key: str, body: Optional[dict] = None) -> dict:
        """Restore archived niches (all of them when niche_ids is empty)."""
        context.writable(key)
        try:
            return restore_deleted_sites(
                context.srv.get_store(_unkey(key)), (body or {}).get("niche_ids") or None
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    context.restore_niches = restore_niches

    @app.get("/projects/{key}/sites/{site_id}", dependencies=[Depends(auth)])
    def site_detail(key: str, site_id: str, frequency_hz: Optional[float] = None) -> dict:
        import numpy as np

        store = context.srv.get_store(_unkey(key))
        adata = parameter_table(store)
        ids = adata.obs["niche_id"].astype(str).to_numpy()
        matches = np.flatnonzero(ids == str(site_id))
        if not len(matches):
            raise HTTPException(404, f"no measurement site {site_id!r}")
        index = int(matches[0])
        coords = np.asarray(adata.obsm["spatial"], dtype=float)
        try:
            values = observation_matrix(adata, list(map(str, adata.var_names)), frequency_hz)[index]
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        obs = adata.obs.iloc[index]

        def clean(value: Any) -> Any:
            if value is None:
                return None
            if isinstance(value, (np.bool_, bool)):
                return bool(value)
            if isinstance(value, (np.integer, int)):
                return int(value)
            if isinstance(value, (np.floating, float)):
                return float(value) if np.isfinite(value) else None
            return str(value)

        distances = np.sum((coords - coords[index]) ** 2, axis=1)
        if "collection_id" in adata.obs:
            same_collection = adata.obs["collection_id"].astype(str).to_numpy() == str(
                obs.get("collection_id", "")
            )
            distances[~same_collection] = np.inf
        neighbors = np.argsort(distances)[1:7]
        return {
            "niche_id": str(site_id),
            "coordinates": {
                "x": float(coords[index, 0]),
                "y": float(coords[index, 1]),
                "coordinate_system": "stage_um",
            },
            "original_coordinates": {
                "x": float(adata.obsm["spatial_original"][index][0]),
                "y": float(adata.obsm["spatial_original"][index][1]),
                "coordinate_system": "stage_um",
            }
            if "spatial_original" in adata.obsm
            and (not np.allclose(adata.obsm["spatial_original"][index], coords[index]))
            else None,
            "metadata": {
                str(name): clean(value)
                for (name, value) in obs.items()
                if str(name) not in ("region", "instance_id")
            },
            "values": {str(name): clean(value) for (name, value) in zip(adata.var_names, values)},
            "frequency_hz": frequency_hz,
            "neighbors": [
                {"niche_id": str(ids[item]), "distance_um": float(np.sqrt(distances[item]))}
                for item in neighbors
            ],
        }

    context.site_detail = site_detail
