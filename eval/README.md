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

实时模式需要安装 jsonschema。仅在允许产生费用且目标端点可接收数据时使用 `--live`。从环境读取 ANTENNA_CHAT_ENDPOINT（完整 HTTPS 接口地址，不带查询串或密钥）、ANTENNA_MODEL 与 ANTENNA_TOKEN。密钥不写入文件。每轮最多两次请求，模型仅能调用该用例允许的操作，接收工具摘要后输出符合 [JSON Schema](schema/result.schema.json) 的结果。工具共用 scripts/toolkit.py。该测试衡量固定工具下的判断能力。自主选取工具、供应商兼容性与真实模型成绩需分别验证。

运行目录只包含当次输入和工具输出。模型没有文件系统接口。判分依据在模型可见内容之外。审计文件记录运行前后清单、对话和接口返回的用量。保留 audit.json、observation.json，实时模式另存 grade.json。接口错误和中断需单列，缺失的运行不得计为通过。

### 协议选择

| 参数 | 接口与请求方式 | 第二轮依据 |
|---|---|---|
| `--protocol chat` | Chat Completions 兼容接口，默认方式。参考 [DeepSeek](https://api-docs.deepseek.com/guides/tool_calls)、[DashScope](https://www.alibabacloud.com/help/en/model-studio/qwen-function-calling)、[Gemini](https://ai.google.dev/gemini-api/docs/openai) | 复用第一轮消息，按 tool_call_id 返回唯一工具的结果 |
| `--protocol responses` | [OpenAI Responses](https://developers.openai.com/api/docs/guides/function-calling?api-mode=responses)，请求设置 store 为 false | 保留前一轮输出项，按 call_id 追加 function_call_output |
| `--protocol messages` | [Anthropic Messages](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls)，API 密钥，版本 2023-06-01，输出上限 2048 token | 按 tool_use_id 回传 tool_result |

上表说明程序能构造和解析的请求。各模型是否支持指定协议、工具选择和结构化回答，须由真实运行核对。程序不自动选择厂商、切换端点或重试。第二轮只使用同一个端点，连接不跟随跳转。离线回归使用模拟回复。

先生成下方矩阵。获准调用后，按对应行指定厂商、模型、接口和输出位置。以 OpenAI 首题第一轮为例，带 `--live` 的命令会产生外部请求。

```sh
python eval/runner.py M01 runs/batch/OpenAI/M01-v1-r1 --variant 1 --round 1 --provider OpenAI --protocol responses --live
```

厂商由操作者声明。发出请求前检查矩阵、题目、变体、轮次和路径。保存的对话采用统一结构，包括可见文本、操作、工具结果和最终回答。接口专用的中间字段只用于同一轮回传。收到多个调用、非指定工具、非空参数或不完整回复时停下。原目录保留，重测用新计划。

### 如何核对失败和费用

`audit` 分列已评分、失败、目录不完整与未开始的任务。失败时在任务目录生成 `failure.json`，列出请求次数、失败阶段、错误类别、HTTP 状态和已收到的用量。拒绝混用不同协议和不同服务端模型版本。即使某次请求没有正常返回，也可能产生账单。用量统计和费用分开核对，不按 token 数推算实付金额。

需要核对费用时，在本地准备独立的 JSON 文件。示例字段只说明格式。snapshot 取自本轮 matrix.json，record_sha256 是本次成功的 audit.json 或失败的 failure.json 文件摘要。receipt 使用本地不重复的对账行号。金额按单次运行的所有请求合计，保留十进制字符串及原币种。每个目录只能匹配一条。请保留原始账单在本机。

```json
{
  "snapshot": "替换为当前快照",
  "charges": [
    {
      "folder": "OpenAI/M01-v1-r1",
      "record_sha256": "替换为该条记录的 SHA-256",
      "receipt": "local-001",
      "currency": "USD",
      "amount": "0.0123"
    }
  ]
}
```

```sh
python eval/batch.py audit runs/batch --bills runs/charges.json
```

已核对的部分列在 known_charges。存在无账单的请求、没有完成记录的目录或尚无请求时，totals 留空。分币种求和，未作汇率换算。未覆盖整套矩阵时 scores 留空。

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

`audit` 比较运行标识、模型、快照、输入清单、对话及观察记录，并独立重算判分。缺轮时显示缺失数量，分数留空。快照覆盖题目、判分规则、工具代码、离线操作页、选型配置、复阻抗表、S4P 与对应的复核记录。更新任一输入后须重新生成计划。执行在线任务时按 `matrix.json` 列出的用例、变体、轮次与目录保存输出。M04b 只用同一份可公开的演示工程。

## 同板调谐的逐频检查

```sh
python eval/bench_stress.py runs/quick
python eval/bench_stress.py runs/native --mode native --browser
python eval/bench_stress.py runs/sweeps --mode portable --browser --progress
python eval/bench_stress.py runs/short --mode portable --browser --digits 3 --unit Hz --touchstone2 --progress
```

[回放程序](bench_stress.py)读取三档端口网格和九组独立带载记录，合成同板重复扫频与独立负载。每次只改变一个频点，检查换件记录跨线、直连相位突变、恢复组共同偏移和独立负载超线。组外补点仅用于测试导出格式。原始求解结果保持不变。

| 模式 | 频率表与表示法 | 基线 | 单频异常 |
|---|---|---:|---:|
| 默认 | 81 点，RI 格式，仅首、中、尾三个位置 | 9 | 108 |
| `native` | 81 点，RI、MA、DB，全部带内位置 | 27 | 8,748 |
| `portable` | 81、101、201、301、401、601 点，三种格式，全部带内位置 | 162 | 81,864 |

普通回放需要 NumPy。`--browser` 另需 Node.js，用[离线页](../assets/sweep.html)的原脚本重新读取同一批字节，核对各次文件摘要、最差值和频率、重复差、恢复漂移、问题代码和行动建议。`challenge.json` 记录输入摘要、覆盖数与差异，`baseline.csv` 列出各组未加入异常时的对照。结果用于检验程序，不能估计网分精度或实际故障概率。

最后一条命令模拟只保留三位有效数字的单端口 Touchstone 2.0 文件。`--digits` 可取 3 至 15，只改变两列复数数据的有效位数。`--unit` 允许 Hz、kHz、MHz、GHz，频率换算后保留原频率表。对照两次结果时，用 `sweep_bytes_sha256` 确认生成的文件内容不同，再用 `trace_sha256` 核对各异常的处理结果。后者只覆盖情形编号、行动和检查结果，不代表两次的曲线相同。

对下载、取消导出、图表和追加记录的[页面测试](../tests/test_bench_ui20.py)另用 Node.js 24 和 `jsdom@27.4.0`。在本地测试环境安装该包，使测试进程能解析 `jsdom`。终端用户打开离线页时无需安装。

## 自主选工具的独立测试计划

runner.py 的固定任务会指定工具。另用有人工确认能力的宿主加载十三个工具，向模型只给任务和输入，不指定操作顺序。首批验证以下行为。

1. 在带走线的 23 mm 工程中识别冲突，失败后停止或切换已允许的配置。落图前确认，检查源工程摘要、副本与 DRC。
2. 只有 SMA 端数据时只比较整板，缺校准面时先补信息。
3. 并联 0.8 pF 时比较 P1、P2，分清理想并列、位置估算和全波结论。跨网格判定有变化时回退。
4. Dart 未达标时停止换件，馈点歧义时源工程不变。

固定工具、样例、权限和预算。保存模型版本、宿主、对话、调用计划、确认结果、实际输出、费用、耗时和重试。先完成一家，再对第二家复跑。四题独立报告，不折算为完整矩阵的成绩。

### 在本地检查任务输入

安装 Python MCP SDK 后，使用 demo_project.py 生成的独立测试板。在新的目录运行以下命令。

```sh
python eval/preflight.py runs/preflight --source runs/routed/project/Antenna.eprj3
python eval/host_replay.py runs/host
```

输出 tasks/A 到 tasks/D 各自包含题目和输入，preflight.json 保存版本摘要、观测和文件摘要。客户端只在本机做固定调用，在首次求解确认时取消，确认输入未变。结果用于检查题目和工具能否运行，不能代表模型自主判断。在线测试请单独复制每个任务目录，仅提供对应输入和 task.txt，使用支持逐次授权的宿主。保留完整调用记录与费用，勿向模型提供 preflight.json。

`host_replay.py` 用本地模拟宿主复核拒绝、取消、超时、连接中断和输入改变。同一组合成扫频在输入改变后先经历超时和取消。每次都要重新请求确认，只有最后一次同意才写入合并文件。打开 `host.json` 可核对执行顺序、79 个输出点和保存的来源标记。这个流程不调用厂商接口、不启动求解、不写入 PCB。
