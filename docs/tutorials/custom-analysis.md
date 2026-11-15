# Trusted custom Python

Register trusted functions explicitly in the SDK session:

```python
from mechscape import Project, Pipeline
from mechscape.models import Parameters, ResultBundle

class Scale(Parameters):
    factor: float = 2.0

def summarize(inputs, parameters, context):
    context.check_cancelled()
    table = context.project.to_anndata()
    context.progress("Summarizing", progress=0.5)
    return ResultBundle(tables={"summary": [{
        "scaled_count": table.n_obs * parameters.factor,
    }]})

with Project.open("outputs/kidney", mode="r+") as project:
    project.operations.register("lab.summary", "1.0.0", Scale, summarize)
    workflow = Pipeline("Review").add("lab.summary", {"factor": 2.0}, id="summary")
    workflow.save("review.yaml", project=project)
    result = project.run(workflow)
```

Functions receive named inputs, validated parameters, and a run context.
Declare `inputs=["source"]` when registering a step that receives another step's
result, then connect it using `inputs={"source": {"step": "previous_step"}}`.
Use `after=["previous_step"]` for ordering without passing data.

`ResultBundle` carries JSON values, named record tables, units, coordinate frame,
and observation IDs. Keep published JSON summaries bounded. Computation can use
scientific arrays; the initial custom publication format is JSON. Validated
results appear in desktop analysis history.

Recipes contain IDs, versions, parameters, and references, never Python source,
pickle, or automatic import instructions. Register missing functions explicitly
before rerunning a recipe. Data and saved results remain readable without code.

Caching requires `cacheable=True` at registration and `cache=True` when running.
Declare it only for deterministic functions whose dependencies are represented
by parameters, inputs, and project state. Missing source fingerprints disable
reuse. External files and mutable globals must be represented explicitly.

Trusted SDK code runs with the script's own permissions. It does not bypass the
independent desktop-plugin sandbox policy. The HTTP API never registers Python
callables, and portable snapshots contain no executable plugin code.
