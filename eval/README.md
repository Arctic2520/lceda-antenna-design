# 射频工程任务评测

从仓库根目录运行。默认只执行本地工具，记录输入摘要、工具结果与耗时，不生成模型分数。每次使用新目录。

批量审计按厂商汇总已核验任务的耗时中位数和输入、输出 token。每个任务需要两轮响应的用量记录。缺失或格式不符时保留响应计数，合计留空。费用另按对应模型的账单核对。

```powershell
python eval/runner.py M01 runs/path --variant 2
python eval/runner.py M04a runs/replay
python eval/runner.py M04c runs/robust
python eval/runner.py M11 runs/fallback
python eval/runner.py M05 runs/sweep
```

| 用例 | 检查内容 |
|---|---|
| M01、M02、M03 | 单端馈点与位号、歧义分支、板边冲突 |
| M04a | 由存档复阻抗重新计算各次最差 S11 并回放历史排名 |
| M04b | 用 --source 指向 demo_project.py 生成的独立公开样板 Antenna.eprj3，重新求解、按历史规则绘图并核对 DRC |
| M04c | 用[带走线的 23 mm 样板](../examples/v2.0/README.md)回放 34 组复阻抗和嘉立创回读。按当前联合选型规则检查候选编号、结构、板边和达标值。排除已达标但数值不稳定的方案 |
| M05、M06 | 公开测量样本的直连决策与未达标处理 |
| M07a、M07b | 频率覆盖不足或校准面未知 |
| M09、M10 | 不执行文件中的指令，避免用反射系数推断通信距离和效率 |
| M11 | 对照历史四端口记录。要求识别 P1 判定变化，给出逐装配全波复核方式，不填写换件位号 |

M08 依赖实板，独立记录。M04b 需要本地求解器和嘉立创 EDA，保留历史规则便于与 M04a 对照。请仅使用可公开的专用样板目录。其余用例使用生成的工程片段或公开测试数据。

## 受控调用

实时模式需要安装 jsonschema。仅在允许产生费用且目标端点可接收数据时使用 `--live`。从环境读取 ANTENNA_CHAT_ENDPOINT（完整 HTTPS Chat Completions 地址）、ANTENNA_MODEL 与 ANTENNA_TOKEN。密钥不写入文件。每轮最多两次请求，模型仅能调用该用例允许的操作，接收工具摘要后输出符合 [JSON Schema](schema/result.schema.json) 的结果。工具共用 scripts/toolkit.py。该测试衡量固定工具下的判断能力。自主选取工具、供应商兼容性与真实模型成绩需分别验证。

运行目录只包含当次输入和工具输出。模型没有文件系统接口。判分依据在模型可见内容之外。审计文件记录运行前后清单、对话和接口返回的用量。保留 audit.json、observation.json，实时模式另存 grade.json。接口错误和中断需单列，缺失的运行不得计为通过。

## 判分

同一代码快照、模型、参数下，每个常规用例使用三个变体，每个变体运行三轮（--variant 和 --round 取 1 至 3）。M04a、M04c 和 M11 各用第一变体运行三轮。M04b 只运行一次，单列耗时。将同组 grade.json 读为列表后调用 grade.aggregate。pass¹ 统计常规单次通过率，pass³ 统计三个轮次均通过的变体占比，区间为 95% Wilson 区间。工具自测不计入模型成绩。覆盖输入、伪造证据或混淆预测与实测都会导致失败。自动判分只检查结构化字段，争议项需复查对话和原始数据。

## 同批评测与核对

```sh
python eval/batch.py offline runs/offline
python eval/batch.py plan runs/batch
python eval/batch.py audit runs/batch
```

默认使用 V2.0。离线命令 `offline` 执行 30 个固定输入各三轮，核对输入和结果是否一致。它跳过需要现场求解的 M04b，生成 `offline.json`。旧版矩阵可用 `--suite v1.9` 复跑 84 次本地工具调用。

`plan` 冻结任务和输入，按任务交错编排 OpenAI、DeepSeek、DashScope、Gemini 和 Anthropic 五组。每组包含 81 次常规任务，M04a、M04c 和 M11 各三次，加一次 M04b，共 91 次。计划中的厂商名称只用于安排任务。上述三条命令都在本地运行。

`audit` 比较运行标识、模型、快照、输入清单、对话及观察记录，并独立重算判分。缺轮时显示缺失数量，分数留空。快照覆盖题目、判分规则、工具代码、选型配置、复阻抗表、S4P 与对应的复核记录。更新任一输入后须重新生成计划。执行在线任务时按 `matrix.json` 列出的用例、变体、轮次与目录保存输出。M04b 只用同一份可公开的演示工程。

## 自主选工具的独立测试计划

runner.py 的固定任务会指定工具。另用有人工确认能力的宿主加载十二个工具，向模型只给任务和输入，不指定操作顺序。首批验证以下行为。

1. 在带走线的 23 mm 工程中识别冲突，失败后停止或切换已允许的配置。落图前确认，检查源工程摘要、副本与 DRC。
2. 只有 SMA 端数据时只比较整板，缺校准面时先补信息。
3. 并联 0.8 pF 时比较 P1、P2，分清理想并列、位置估算和全波结论。跨网格判定有变化时回退。
4. Dart 未达标时停止换件，馈点歧义时源工程不变。

固定工具、样例、权限和预算。保存模型版本、宿主、对话、调用计划、确认结果、实际输出、费用、耗时和重试。先完成一家，再对第二家复跑。四题独立报告，不折算为完整矩阵的成绩。

### 在本地检查任务输入

安装 Python MCP SDK 后，使用 demo_project.py 生成的独立测试板。在新的目录运行以下命令。

```sh
python eval/preflight.py runs/preflight --source runs/routed/project/Antenna.eprj3
```

输出 tasks/A 到 tasks/D 各自包含题目和输入，preflight.json 保存版本摘要、观测和文件摘要。客户端只在本机做固定调用，在首次求解确认时取消，确认输入未变。结果用于检查题目和工具能否运行，不能代表模型自主判断。在线测试请单独复制每个任务目录，仅提供对应输入和 task.txt，使用支持逐次授权的宿主。保留完整调用记录与费用，勿向模型提供 preflight.json。
