# MaCoPlanner

[English](README.md)

MaCoPlanner 根据设备手册检索相关段落，生成面板操作计划，再根据任务检查与设备检查的反馈修复计划。联合成功指计划同时满足任务目标和设备约束。规划基准使用模拟评估，实物部分单独记录了变频器面板试验。

在发动机、发电机、激光器和变频器的 480 个任务中，MaCoPlanner 有 394 个达到联合成功。在 Fronius 焊机面板上，95 个可行请求中有 89 个达到联合成功，25 个受限请求中有 16 个得到明确拒绝。[主结果](benchmark/tables.md) · [补充实验](studies/results.md)

## 复现入口

包内附有[五份原始 PDF 和五张实验面板图](manuals/)。在解压目录或仓库根目录使用 Python 3.13，并安装带有 `pdftotext` 命令的 Poppler（已验证版本 22.02.0）。

```sh
python -m pip install -r requirements-stats.txt
python -B verify.py --sources --methods --stats
```

程序从 PDF 提取 423 个段落，结合原始面板图，重建四设备 480 个任务和 Fronius 120 个任务的全部 1,796 次 MaCoPlanner 规划请求，逐次比对 SHA-256 和实际用于评分的回答，再复算归档的模拟结果。依赖安装后可全程离线运行。第 0 轮是首次提案；下面的命令可导出一次真实的首轮修复输入。

```sh
python -B review_sources.py --task engine/L1-02 --round 1 --output request.json
```

### 在线调用模型

四设备主实验的 10 种方法和 Fronius 迁移的 5 种方法共用 `generate_task.py --live`。程序将当前方法的提示词发给 Chat Completions 服务，用返回的新提案评分，并按各方法的停止条件决定是否继续调用。运行前安装 Poppler（`pdftotext`）和以下 Python 依赖，在本地环境设置 `OPENAI_API_KEY`。

```sh
python -m pip install -r requirements-stats.txt tiktoken==0.12.0
python -B generate_task.py --live --method MaCoPlanner --task engine/L1-02
python -B generate_task.py --live --method LLM3 --task engine/L1-01
python -B generate_task.py --live --method ISR-LLM --task heldout/slot-L1-01
python -B generate_task.py --live --method "Typed IR" --task engine/L2-01
```

默认使用原实验的模型及参数（`gpt-6-luna`、Flex）。可以用 `--model` 或 `OPENAI_MODEL` 指定账户有权访问的模型，用 `--base-url` 或 `OPENAI_BASE_URL` 指定兼容接口的基础地址（例如 `https://api.openai.com/v1`）。模型需要支持请求中的结构化 JSON 输出，带面板图的方法还需要图像输入。切换模型时默认采用服务端的服务等级和推理设置，可用 `--service-tier`、`--reasoning-effort` 显式指定。运行结果的 `api_calls` 列出每次调用的请求模型、服务端返回的模型、响应 ID 和用量（以服务端提供的字段为准）。[在线运行全部方法的命令](methods/README.md#live-api-runs)

如需连子查询分解和 E5 检索也重新运行，请按[固定版本 E5 的准备说明](manuals/README.md)准备权重，然后运行：

```sh
python -B generate_task.py --task engine/L1-02 --e5 ./e5-base-v2
```

安装上述依赖后，可以用历史回答驱动对照方法，每一步都核对程序生成的请求与原请求的 SHA-256。下面两个例子分别触发 LLM³ 回溯和 ISR-LLM 多轮修订。去掉 `--recorded` 并提供模型账户即可重新生成，结果会随模型回答而变化。

```sh
python -B generate_task.py --method LLM3 --task engine/L1-01 --recorded
python -B generate_task.py --method ISR-LLM --task engine/L1-15 --recorded
python -B review_methods.py --list
```

四设备主实验有 MaCoPlanner 和九种对照方法，每种覆盖 480 题。Fronius 迁移主比较有五种方法，每种覆盖 120 题。ISR-LLM 包含目标翻译、候选生成和修订记录，按论文采用的轮次截断，以最终候选计分。[方法清单、消融实验及逐轮导出说明](methods/README.md)

完整验证命令还会检查各对照方法的请求和提案、600 条规划子查询分解、400 道独立检索评估题、反馈实验的逐轮记录，并从实物日志复算 20 个任务的完成情况和感知尺寸表。[实验证据及原始大文件索引](evidence/README.md)

## 复现实验

在仓库根目录使用 Python 3.10 或以上版本运行核心检查。该命令使用标准库和仓库内的任务、轨迹与预期结果。

```sh
python -B verify.py
```

完整统计检验和排序图验证使用 Python 3.13。

```sh
python -m pip install -r requirements-stats.txt
python -B verify.py --stats
```

运行 `python -B benchmark/report.py` 可生成主结果表，加上 `--json` 可输出结构化结果。使用 `python -m pip install .` 安装后，也可直接运行 `macoplanner-report`。

## 代码入口

| 目录 | 用途 |
| --- | --- |
| [benchmark](benchmark/) | 手册段落检索、提示词构造、计划生成与修复、设备模拟器、评测任务与主结果 |
| [analysis](analysis/) | 配对敏感性分析、任务要求检查、冲突分析和三级任务失败分析 |
| [studies](studies/) | 操作排序、确定性修复、反馈信息与焊机面板迁移实验 |

运行新任务时，从 `macoplanner.planner` 导入 `retrieve` 和 `simulate`，传入带有 ID 的手册段落、检索编码器、计数器与模型回调。回调接收序列化提示词并返回含 `plan` 的对象；每个任务最多修复九次。回放已记录的计划时可完全离线运行。[可运行的回调示例](benchmark/test_planner.py) · [许可与数据归属](NOTICE)
