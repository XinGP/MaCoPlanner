# MaCoPlanner

[English](README.md)

MaCoPlanner 根据设备手册检索相关段落，生成面板操作计划，再根据任务检查与设备检查的反馈修复计划。联合成功指计划同时满足任务目标和设备约束。所有结果来自模拟评估。

在发动机、发电机、激光器和变频器的 480 个任务中，MaCoPlanner 有 394 个达到联合成功。在 Fronius 焊机面板上，95 个可行请求中有 89 个达到联合成功，25 个受限请求中有 16 个得到明确拒绝。[主结果](benchmark/tables.md) · [补充实验](studies/results.md)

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
