"""Executable deterministic tutorial, with no external dataset required."""

from pathlib import Path
import tempfile
import numpy as np
import pandas as pd
from anndata import AnnData
from mechscape import Project, Pipeline
from mechscape.models import Parameters, ResultBundle


class SummaryParameters(Parameters):
    multiplier: float = 1.0


def summarize(inputs, parameters, context):
    data = context.project.to_anndata()
    context.check_cancelled()
    return ResultBundle(
        values={"observations": data.n_obs},
        tables={"summary": [{"mean": float(np.mean(data.X)) * parameters.multiplier}]},
    )


def main():
    with tempfile.TemporaryDirectory(prefix="mechscape-tutorial-") as directory:
        with Project.create(Path(directory) / "sample", sample_id="tutorial") as project:
            # Fixture construction uses the storage adapter; normal research
            # workflows populate projects using project.import/importer operations.
            data = AnnData(
                np.array([[1.0, 2.0], [2.0, 4.0], [3.0, 5.0], [4.0, 8.0]]),
                obs=pd.DataFrame({"niche_id": ["a", "b", "c", "d"]}, index=["a", "b", "c", "d"]),
                var=pd.DataFrame({"unit": ["Pa", "N"]}, index=["modulus", "adhesion"]),
                obsm={"spatial": np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [1.0, 1.0]])},
            )
            project._store().put_table(data)
            project.operations.register("tutorial.summary", "1.0", SummaryParameters, summarize)
            workflow = Pipeline("tutorial").add(
                "analysis.pca",
                dict(channels=["modulus", "adhesion"], quality=["not_assessed"]),
                id="pca",
            )
            workflow.add("tutorial.summary", id="summary", after=["pca"])
            result = project.run(workflow)
            assert result.result["steps"]["summary"]["result"]["values"]["observations"] == 4
            snapshot = Path(directory) / "sample.mscape"
            project.export(snapshot, format="snapshot")
        with Project.open(snapshot) as reopened:
            assert reopened.read_only and len(reopened.results) >= 3
            assert reopened.summary.n_sites == 4
            with reopened.create_editable_copy(Path(directory) / "editable") as editable:
                assert not editable.read_only and editable.query(channels=["modulus"])["total"] == 4
    print("Tutorial workflow, saved results, snapshot, and editable copy passed.")


if __name__ == "__main__":
    main()
