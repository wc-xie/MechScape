# Batch execution and recovery

Compose operations with `Pipeline`, or adapt a legacy project configuration
using `Pipeline.from_project_config(load_project("project.yaml"))`.

`project.submit(...)` returns a handle with `id`, `status`, `events(after=...)`,
`cancel()`, and `wait(timeout=...)`. Callbacks receive `JobEvent` records.
Cancellation is cooperative and checked before result publication.

Long previews use `project.submit("spatial.microscopy.auto.preview", parameters)`
or another preview-capable operation ID followed by `.preview`. Open the project
with `mode="r+"` to retain the candidate; after inspecting
`handle.wait().result`, commit its `id` using `project.commit(candidate_id)`.

Completed pipeline steps save checkpoints. Retry with
`project.run(pipeline, resume=checkpoint_id)`. Recipe, implementation versions,
environment, and project revision must still match. A changed input requires a
new run. Different samples should use independent projects; no distributed
scheduler is included.

One writer owns a project across desktop and SDK processes. `ProjectBusyError`
means another operation must finish. Never delete a live lock file to force
access. OS ownership, rather than file existence or PID guessing, determines
whether a lease is held.

The sibling `<store>.runtime/` contains lock metadata, run records, previews,
checkpoints, and recovery journals. After interruption:

```python
from mechscape import Project

with Project.open("outputs/kidney", mode="r+") as project:
    if project.needs_recovery:
        project.recover()
```

Recovery restores the retained preimage under the project lease. New reads and
writes are refused until recovery completes. Legacy store-wide mutations retain
a full preimage and check disk space; metadata mutations back up the workspace.
This has a disk cost proportional to the legacy store and does not claim Zarr
directory writes are ACID transactions. Unpublished append-only artifacts can
remain after rollback, but are never activated. Vendor inputs are not changed.
