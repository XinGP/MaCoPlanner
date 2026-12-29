# MaCoPlanner

[中文说明](README_zh-CN.md)

MaCoPlanner retrieves technical manual passages, proposes a sequence of panel operations, and revises the proposal using task and device feedback. A plan passes the joint criterion when it meets the task goal without triggering a device conflict. All evaluations run in simulation.

The four-device benchmark covers 480 engine, generator, laser and variable-frequency drive tasks. MaCoPlanner met the joint criterion on 394. On the Fronius welding panel, it passed 89 of 95 feasible requests and explicitly declined 16 of 25 restricted requests. [Main results](benchmark/tables.md) · [Supplementary comparisons](studies/results.md)

## Reproduce the paper

From the checkout, run the core replay with Python 3.10 or later. The core checks use the standard library and bundled records.

```sh
python -B verify.py
```

For the complete statistical and graph checks, use Python 3.13 with the pinned dependencies.

```sh
python -m pip install -r requirements-stats.txt
python -B verify.py --stats
```

To generate the main tables in Markdown or JSON, run either command below.

```sh
python -B benchmark/report.py
python -B benchmark/report.py --json
```

## Use the planner

Install the package with `python -m pip install .`. The installed command `macoplanner-report` regenerates the main tables. To run a new planning session, import `retrieve` and `simulate` from `macoplanner.planner`. Provide passage records keyed by ID, subqueries, an encoder, a token counter and a model callback. Each passage needs an `id` and `text`. The callback takes the serialized prompt, attaches the corresponding panel image if used, and returns a decoded object containing `plan`. Count image and provider overhead in the input budget. A session allows up to nine repairs.

The optional `macoplanner.passages.evidence.LocalE5` adapter uses a user-supplied E5 snapshot, PyTorch and Transformers. The offline replay reads saved proposals and runs without credentials, model weights or manufacturer manuals. [Runnable callback example](benchmark/test_planner.py) · [License and data attribution](NOTICE)

## Repository contents

| Directory | Contents |
| --- | --- |
| [benchmark](benchmark/) | Passage retrieval, prompt packing, task and device evaluators, task definitions, action histories and main results |
| [analysis](analysis/) | Paired sensitivity analyses, task obligations, conflict and Level 3 failure audits |
| [studies](studies/) | Operation ordering, deterministic repair, feedback disclosure and welding-panel transfer experiments |
