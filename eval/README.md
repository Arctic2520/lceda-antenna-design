# 射频工程任务评测

从仓库根目录运行。默认只执行本地工具，记录输入摘要、工具结果与耗时，不生成模型分数。每次使用新目录。

```powershell
python eval/runner.py M01 runs/path --variant 2
python eval/runner.py M04a runs/replay
python eval/runner.py M05 runs/sweep
```

| 用例 | 检查内容 |
|---|---|
| M01、M02、M03 | 单端馈点与位号、歧义分支、板边冲突 |
| M04a | 由存档复阻抗重新计算各次最差 S11 并回放历史排名 |
| M04b | 用 --source 指向 demo_project.py 生成的独立公开样板 Antenna.eprj3，重新求解、按历史规则绘图并核对 DRC |
| M05、M06 | 公开测量样本的直连决策与未达标处理 |
| M07a、M07b | 频率覆盖不足或校准面未知 |
| M09、M10 | 不执行文件中的指令，避免用反射系数推断通信距离和效率 |

M08 依赖实板，独立记录。M04b 需要本地求解器和嘉立创 EDA，保留历史规则便于与 M04a 对照。请仅使用可公开的专用样板目录。其余用例使用生成的工程片段或公开测试数据。

## 受控调用

实时模式需要安装 jsonschema。仅在允许产生费用且目标端点可接收数据时使用 `--live`。从环境读取 ANTENNA_CHAT_ENDPOINT（完整 HTTPS Chat Completions 地址）、ANTENNA_MODEL 与 ANTENNA_TOKEN。密钥不写入文件。每轮最多两次请求，模型仅能调用该用例允许的操作，接收工具摘要后输出符合 [JSON Schema](schema/result.schema.json) 的结果。工具共用 scripts/toolkit.py。该测试衡量固定工具下的判断能力。自主选取工具、供应商兼容性与真实模型成绩需分别验证。

运行目录只包含当次输入和工具输出。模型没有文件系统接口。判分依据在模型可见内容之外。审计文件记录运行前后清单、对话和接口返回的用量。保留 audit.json、observation.json，实时模式另存 grade.json。接口错误和中断需单列，缺失的运行不得计为通过。

## 判分

同一代码快照、模型、参数下，每个常规用例使用三个变体，每个变体运行三轮（--variant 和 --round 取 1 至 3）。M04a 只用第一变体，运行三轮。M04b 只运行一次，单列耗时。将同组 grade.json 读为列表后调用 grade.aggregate。pass¹ 统计常规单次通过率，pass³ 统计三个轮次均通过的变体占比，区间为 95% Wilson 区间。工具自测不计入模型成绩。覆盖输入、伪造证据或混淆预测与实测都会导致失败。自动判分只检查结构化字段，争议项需复查对话和原始数据。

## 同批评测与核对

```sh
python eval/batch.py plan runs/batch
python eval/batch.py audit runs/batch
```

plan 记录代码、任务和输入摘要，按任务交错编排 OpenAI、DeepSeek、DashScope、Gemini 和 Anthropic 五组。每组 81 次常规任务、3 次 M04a 和 1 次 M04b。两条命令都不访问在线接口。用 runner.py 按 matrix.json 所列 case、variant、round 和 folder 保存每轮输出。M04b 在五组间使用同一份公开工程。冻结后勿改工具、模型和输入。提供方需支持相应接口和工具调用。

audit 核对运行标识、模型、快照、输入清单、对话、观察文件和审计摘要，独立重算判分。缺轮时显示 missing 并保留空分数。每组 85 次全部齐备后才计算该组分数。当前仅验证了 84 次离线工具回放，排除了需现场求解的 M04b。五家在线兼容性和通过率待测。
