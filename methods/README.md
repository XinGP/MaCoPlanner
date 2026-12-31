# Planning methods and ablations

Run commands from the repository root. The full audit runs offline and reads the compressed records directly.

| Experiment | Methods and coverage | How to reproduce |
| --- | --- | --- |
| Four-device benchmark | MaCoPlanner, LLM³, ISR-LLM, Raw-Manual, Prompt-Safety, Dense, Manual context, Unified IR, Typed IR and Fixed IR. Each has 480 tasks. | Use `generate_task.py --method NAME --task ID` for a new trajectory. Use the CLI spelling `LLM3` and quote method names with spaces. |
| Fronius transfer | MaCoPlanner, LLM³, ISR-LLM, Raw-Manual and Prompt-Safety. Each has 120 tasks. | Use a task such as `heldout/slot-L1-01`. The two additional welding conditions, A_Passage and B_Strict, are available for offline inspection and scoring. |
| Feedback information | Eleven condition–run combinations on 204 shared tasks. | Inspect group `feedback`. The independent mechanism receipt audit links 10,736 revisions to their request hashes. |
| First-repair fields | Binary task feedback, diagnostic feedback, location and rule, each on 135 tasks across three runs. | Inspect group `first`. Index 0 is the selected first repair within this group. |
| Model and repeat sensitivity | Three model settings on 100 tasks and four additional runs on 100 tasks. | Inspect groups `model` and `repeat`. |

For MaCoPlanner, use `review_sources.py` to reconstruct the historical requests from the PDFs and panel images. For the other methods, the following commands list the cohorts, export the second LLM³ request, inspect the first-repair ablation and verify all archived comparison requests against their evaluation trajectories.

```sh
python -B review_methods.py --list
python -B review_methods.py --method LLM3 --task engine/L1-01 --round 1 --output backtrack.json
python -B review_methods.py --group first --method r1_rule --task engine/L2-01 --round 0 --output rule.json
python -B review_methods.py
```

The exporter writes the complete model request, including the image when the method used one, and prints the recorded answer, usage and available stage annotations. Indices start at zero. ISR-LLM starts with goal translation and scores the last candidate selected by its stopping rule. The main protocol allows one translation, one generation and up to nine revisions. LLM³ uses the project’s panel-domain adaptation and can backtrack with a simulated prefix. These are the implementations evaluated in this benchmark.

Install the statistical dependencies and `tiktoken==0.12.0` for controller execution, and make Poppler's `pdftotext` available. The o200k_base tokenizer data are bundled. Add `--recorded` to drive a comparison controller with its original answers and check the request sequence without credentials. For fresh generation, set `OPENAI_API_KEY` for an account with access to the archived model and tier. Retrieval comparisons start with the saved query rankings and compiled evidence. MaCoPlanner also supports rerunning query generation and E5 retrieval with the pinned weights.

## Live API runs

Set `OPENAI_API_KEY` for the endpoint you intend to use. From the checkout, the following Bash loop runs all ten methods on one shared task. Each invocation makes fresh model calls using your account. The output files contain the new scores and per-call API receipts.

```bash
set -e
mkdir -p live-results
for method in MaCoPlanner LLM3 ISR-LLM Raw-Manual Prompt-Safety Dense 'Manual context' 'Unified IR' 'Typed IR' 'Fixed IR'; do
  python -B generate_task.py --live --method "$method" --task engine/L1-01 > "live-results/${method// /-}.json"
done
```

For the five Fronius methods, use a task such as `heldout/slot-L1-01` with MaCoPlanner, LLM3, ISR-LLM, Raw-Manual or Prompt-Safety. Single-pass methods issue one request. LLM³ can backtrack, and ISR-LLM issues separate translation, generation and refinement requests. Retrieval-based methods use the archived retrieval inputs by default and derive subsequent feedback from the new answer. Scores can differ from the published results.

Use `--model MODEL_ID` to select another model and `--base-url BASE_URL` for a compatible Chat Completions deployment. The client appends `/chat/completions` to the base URL. Options override `OPENAI_MODEL` and `OPENAI_BASE_URL`. To run the archived model with a provider-selected service tier, pass `--service-tier omit`. Changing the model ID omits the archived service tier and reasoning effort unless supplied explicitly. The model must support the method's JSON schema, input size and image requirements.

Files in `records/` are partitioned by cohort, method and device. An archive stores shared prompt fields once. Each task records its ordered calls, answer text and request fingerprint. A local termination can have a status without an outgoing request. The 9,604 method–task records contain 31,100 request references across the comparison and sensitivity cohorts. Shared controls and repeated inputs contribute multiple references. MaCoPlanner’s 1,796 planning requests are archived separately under [manuals](../manuals/). The [supplementary replay](../studies/) covers operation ordering, deterministic repair, diagnostic disclosure and welding-panel transfer.
