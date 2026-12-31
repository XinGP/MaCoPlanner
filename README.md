# MaCoPlanner

[中文说明](README_zh-CN.md)

MaCoPlanner retrieves technical manual passages, proposes a sequence of panel operations, and revises the proposal using task and device feedback. A plan passes the joint criterion when it meets the task goal without triggering a device conflict. The planning benchmark runs in simulation. The physical evaluation records a separate set of VFD panel trials.

The four-device benchmark covers 480 engine, generator, laser and variable-frequency drive tasks. MaCoPlanner met the joint criterion on 394. On the Fronius welding panel, it passed 89 of 95 feasible requests and explicitly declined 16 of 25 restricted requests. [Main results](benchmark/tables.md) · [Supplementary comparisons](studies/results.md)

## Workflow

The [five original manuals and panel images](manuals/) are included. From the extracted archive or checkout, use Python 3.13 and Poppler with `pdftotext` on PATH (tested with Poppler 22.02.0). Run:

```sh
python -m pip install -r requirements-stats.txt
python -B verify.py --sources --methods --stats
```

This extracts 423 passages from the PDFs, reconstructs the original image-and-text planning requests for 480 main tasks and 120 Fronius tasks, verifies all 1,796 request hashes, matches the recorded answers to the scored trajectories, and recomputes the archived results. It runs offline after installation. Round 0 is the first proposal. To inspect the exact input for the first repair on a task:

```sh
python -B review_sources.py --task engine/L1-02 --round 1 --output request.json
```

### Run methods against a live API

All ten main-benchmark methods and all five Fronius transfer methods support `generate_task.py --live`. Each controller sends its prompts to the configured Chat Completions endpoint, scores the returned proposal and applies its own stopping rule. Install Poppler (`pdftotext`), set `OPENAI_API_KEY` in your environment and run:

```sh
python -m pip install -r requirements-stats.txt tiktoken==0.12.0
python -B generate_task.py --live --method MaCoPlanner --task engine/L1-02
python -B generate_task.py --live --method LLM3 --task engine/L1-01
python -B generate_task.py --live --method ISR-LLM --task heldout/slot-L1-01
python -B generate_task.py --live --method "Typed IR" --task engine/L2-01
```

The default uses the archived model and settings (`gpt-6-luna`, Flex). Use `--model` or `OPENAI_MODEL` to select a model your account can access. Set `--base-url` or `OPENAI_BASE_URL` for a compatible API base such as `https://api.openai.com/v1`. The model must support the requested structured output and, for methods with panel images, image input. When switching models, the provider selects its default service tier and reasoning effort unless overridden. The JSON result includes the model, response ID, finish reason and usage from each API call when supplied. [Commands for all live methods](methods/README.md#live-api-runs)

To regenerate the subqueries and E5 ranking as well, prepare the [pinned E5 snapshot](manuals/README.md) and pass its directory:

```sh
python -B generate_task.py --task engine/L1-02 --e5 ./e5-base-v2
```

To reproduce a comparison controller with historical answers, install the dependencies above and use `--recorded`. Each generated request must match the archived fingerprint. Remove `--recorded` for fresh hosted generation using your own account. Model sampling can change the outcome.

```sh
python -B generate_task.py --method LLM3 --task engine/L1-01 --recorded
python -B generate_task.py --method ISR-LLM --task engine/L1-15 --recorded
python -B review_methods.py --list
```

All nine comparison methods have recorded inputs and answers across the 480 main tasks. The Fronius transfer comparison covers five methods including MaCoPlanner. LLM³ includes backtracking. ISR-LLM includes goal translation, candidate generation and revisions up to the paper's scoring cutoff. The final candidate supplies the ISR-LLM benchmark score. [Method names, ablations and export examples](methods/README.md)

The full verification command also checks the comparison request fingerprints and proposals, 600 planning decompositions, 400 retrieval evaluation queries, feedback receipts, 20 physical missions and the paired perception measurements. Independent reviewers can inspect the supporting files directly. [Evidence and companion raw archives](evidence/README.md)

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
