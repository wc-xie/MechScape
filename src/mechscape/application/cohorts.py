"""Headless cohort summaries share the same input resolver as sample analysis."""

import numpy as np
from mechscape.io.workspace import load_workspace
from mechscape.io.project_root import resolve_store
from mechscape.io.store import MechStore
from mechscape.io.locking import ProjectLease
from mechscape.io.transactions import require_clean
from .processing.features import parameter_table


def validate(cohort):
    from mechscape.errors import ConflictError

    seen_paths = set()
    seen_samples = set()
    shared = None
    if not cohort.samples:
        raise ValueError("A cohort needs at least one sample")
    for sample in cohort.samples:
        path = resolve_store(sample.project_path)
        with ProjectLease(path):
            require_clean(path)
            store = MechStore.open(path)
            binding = load_workspace(path).sample_binding
            if binding:
                sample.sample_uid = binding.sample.id
                sample.acquisition_id = binding.acquisition_id
                sample.specimen_id = binding.sample.specimen_id
                sample.section_id = binding.sample.section_id
                sample.tissue = binding.sample.tissue
                sample.study_id = binding.sample.study_id
            else:
                sample.sample_uid = ""
                sample.acquisition_id = ""
            if not sample.included:
                continue
            if str(path) in seen_paths or sample.sample_uid and sample.sample_uid in seen_samples:
                raise ConflictError(
                    "A biological sample cannot appear twice as independent cohort samples. Choose one acquisition per sample."
                )
            seen_paths.add(str(path))
            seen_samples.add(sample.sample_uid)
            names = set(map(str, parameter_table(store).var_names))
            shared = names if shared is None else shared & names
    if not shared:
        raise ConflictError("Included cohort samples do not share a mechanomics channel")
    return shared


def summarize(store, cohort_id):
    cohort = next((c for c in load_workspace(store.path).cohorts if c.id == cohort_id), None)
    if cohort is None:
        raise KeyError(cohort_id)
    tables = []
    shared = None
    for sample in cohort.samples:
        if not sample.included:
            continue
        path = resolve_store(sample.project_path)
        with ProjectLease(path):
            require_clean(path)
            other = MechStore.open(path)
            table = parameter_table(other)
            from mechscape.io.workspace import excluded_niche_ids

            keep = ~table.obs["niche_id"].astype(str).isin(excluded_niche_ids(path))
            table = table[keep].copy()
        names = set(map(str, table.var_names))
        shared = names if shared is None else shared & names
        tables.append((sample, table))
    names = sorted(shared or [])
    samples = []
    for sample, table in tables:
        values = np.asarray(table[:, names].X, dtype=float) if names else np.empty((table.n_obs, 0))
        samples.append(
            dict(
                sample_id=sample.sample_id,
                condition=sample.condition,
                batch=sample.batch,
                n_sites=table.n_obs,
                project_path=sample.project_path,
                medians={
                    n: float(np.nanmedian(values[:, i]))
                    if np.isfinite(values[:, i]).any()
                    else None
                    for i, n in enumerate(names)
                },
                missing_fraction={
                    n: float(np.mean(~np.isfinite(values[:, i]))) if table.n_obs else None
                    for i, n in enumerate(names)
                },
            )
        )
    return dict(cohort=cohort.model_dump(mode="json"), shared_channels=names, samples=samples)
