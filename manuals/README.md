# Source materials

| Device | Original manual | Panel image | Indexed passages | Tasks |
| --- | --- | --- | ---: | ---: |
| Engine | [PDF](engine/manual.pdf) | [PNG](engine/panel.png) | 122 | 120 |
| Generator | [PDF](generator/manual.pdf) | [PNG](generator/panel.png) | 52 | 120 |
| Laser | [PDF](laser/manual.pdf) | [PNG](laser/panel.png) | 38 | 120 |
| Variable-frequency drive | [PDF](vfd/manual.pdf) | [PNG](vfd/panel.png) | 68 | 120 |
| Fronius TransSteel 3000c Pulse | [PDF](fronius/manual.pdf) | [PNG](fronius/panel.png) | 143 | 120 |

[File fingerprints](manifest.json) identify the exact PDFs and PNGs. Page numbers in the [four-device passage index](../benchmark/source_spans.json) and [Fronius index](fronius/source_spans.json) start at 1. Offsets count Unicode characters in the page text produced by Poppler in layout mode. Each device's compressed request records store the prompt templates, passage references, feedback and expected request digests. The replay fills the passage text and image bytes from the original files.

## E5 for fresh retrieval

For a fresh model run with new subqueries and rankings, install the retrieval dependencies in the Python 3.13 environment and download the six snapshot files. Run these commands from the repository root. The [snapshot manifest](e5.json) records the original revision and file hashes. The local encoder checks every file before loading.

```sh
python -m pip install torch==2.11.0 transformers==5.2.0 tiktoken==0.12.0
python - <<'PY'
import json
from pathlib import Path
from huggingface_hub import hf_hub_download

manifest = json.loads(Path("manuals/e5.json").read_text())
for name in manifest["hashes"]:
    hf_hub_download("intfloat/e5-base-v2", name, revision=manifest["revision"],
                    local_dir="e5-base-v2")
PY
```

[English instructions](../README.md) · [中文运行说明](../README_zh-CN.md) · [Attribution](../NOTICE)
