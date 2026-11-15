# Complete SDK workflow

Install Python 3.10–3.12 and run `python -m pip install .` from the source checkout.
The CPU SDK requires no Electron, Qt, or HTTP server.

Create an output project and import source data without modifying vendor files:

```python
from mechscape import Project

with Project.create("outputs/kidney", sample_id="Kidney") as project:
    discovery = project.run("project.discover", {"source": "data/Kidney"})
    imported = project.run("project.import", {
        "source": "data/Kidney", "processing_mode": "jpk_tsv",
        "processed_dir": "data/Kidney/processed", "selected_modality_ids": [],
    })
```

An empty modality selection imports all supported discovered modalities.
Associations never establish alignment. Distinct AFM acquisition frames require
an explicitly chosen source. Supply registration landmarks or a manual transform
before interpreting cross-modal physical distances.

`Project.open()` is read-only by default. Use `mode="r+"` to save results:

```python
with Project.open("outputs/kidney", mode="r+") as project:
    print(project.operations.get("mechanomics.preprocess").describe())
    page = project.query(channels=["young_modulus"], limit=1000)
    independent = project.to_anndata()  # Detached; edits do not write the project.
```

Read observations in pages and iterate `project.curves(site_ids)` for bounded
curve bundles. AnnData conversion explicitly materializes a detached copy.

Force-curve processing accepts the same versioned recipes as the desktop:

```python
from mechscape.models.recipes import PreprocessRecipe

with Project.open("outputs/kidney", mode="r+") as project:
    with open("force-curve.recipe.json") as stream:
        recipe = PreprocessRecipe.model_validate_json(stream.read())
    preview = project.preview("mechanomics.preprocess", {
        "source": "data/Kidney", "recipe": recipe.model_dump(mode="json"),
    })
    # Inspect preview.result before accepting a full batch.
    run = project.commit(preview)
```

Use `spatial.register` for ST/MSI and `mechanomics.register` for tissue-image
registration. Their previews are revision-bound and retained before commit.
Registration does not infer that unrelated samples are the same section.

Save analyses and reopen their results in Desktop → Analyze:

```python
with Project.open("outputs/kidney", mode="r+") as project:
    run = project.run("analysis.pca", {
        "channels": ["young_modulus", "adhesion_force"],
        "quality": ["accepted", "not_assessed"],
        "missing_policy": "complete_cases", "seed": 0,
    })
    project.export("outputs/kidney.csv", format="csv")
    project.export("outputs/kidney.mscape", format="snapshot", compact=False)
```

Choose channel IDs from your actual acquisition or published parameter set;
the example names are illustrative. Snapshots open read-only. Use
`create_editable_copy(destination)` to continue processing; compact snapshots
may lack the raw curves needed to refit.
