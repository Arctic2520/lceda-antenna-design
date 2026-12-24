# 23 mm π 板的位号初筛与同板复测

## 从直连仿真检查焊盘位置

在仓库根目录使用新输出目录。

```sh
python scripts/tune.py examples/v1.7/pi/direct.s1p runs/line --kind simulation --plane J1 --band 2402 2480 --layout-line
```

输入取自 [raised 直连仿真](../examples/v1.7/pi/direct.s1p)。仅用于这款板的 50 Ω 直连仿真，不能把任意板的 J1 当成相同结构。程序沿无损均匀线把复阻抗移到元件中心，接入理想元件，再折回 J1。比较特性阻抗 50、62.5、75 Ω 与有效介电常数 2.8、3.0、3.2 的九种组合。报告中的史密斯圆图采用中间一组参数。

| 位置 | 距 J1 信号焊盘 | 单独换件 | 在 J1 直接计算 | 考虑距离后的带内最差 S11 |
|---|---:|---|---:|---:|
| P1 | 1.6 mm | 并联 0.8 pF | −5.68 dB | −7.27 至 −6.64 dB |
| S1 | 4.0 mm | 串联 1.5 pF | −8.14 dB | −21.74 至 −13.49 dB |
| P2 | 6.4 mm | 并联 0.8 pF | −5.68 dB | −23.42 至 −12.40 dB |

直连基线为 −7.41 dB。P1、P2 在零线长模型中并列，考虑位置后只有 P2 在这九组并联试算中全部达到 −10 dB。范围反映参数敏感性，不能解释成置信区间。接地回路、焊盘和器件寄生仍需独立复核。程序保留空的 assignment，避免自动出换件单。

## 一次整理整组扫频

先用合成数据熟悉目录结构。第一条命令生成六份曲线和复测报告。第二条重算指标并核对文件清单。

```sh
python scripts/bench_ledger.py runs/demo --demo
python scripts/bench_ledger.py runs/demo --verify --project assets/session-example.json
```

要用实际工程演练，把 `--project board/project/Antenna.eprj3` 加到第一条命令，第二条命令的 `--project` 也用同一路径。程序始终把演练数据标记为合成示例。

实际采集可在浏览器离线打开 [bench.html](../assets/bench.html)，填写记录后下载 session.json，和原始 S1P 放在一起。表单只收集文字和文件名，不读取曲线。也可以复制[台账模板](../assets/session-example.json)，手动填写并命名为 session.json。填写板号、仪器、校准记录、实际参考面、夹具、姿态和插拔次数。按采集顺序填写文件名，状态依次为 A、B、A2，各至少两次。每条记录只接受 file 和 state。重复条件变化时另开一组。填写本次变更位号、容值、料号、实际绝对容差及批次。

```sh
python scripts/sweep_check.py runs/quality raw/A1.s1p raw/B1.s1p
python scripts/bench_ledger.py runs/board01 --plan raw/session.json --project board.epro2
python scripts/bench_ledger.py runs/board01 --verify --project board.epro2
```

目录工程用同一份 .eprj3 及相邻 pcb/*.epcb2。程序核对工程列出的 PCB 标识与目录内的文档，再依相对路径及内容摘要绑定两类输入。缺档、错档或重新保存都可能导致复核失败。归档工程按原文件的 SHA-256 绑定。请勿重新打包后再核对。原始数据、工程和新输出目录分开存放。不要将样例板号或合成曲线改为实测。

先查看 sweeps.json，检查频率覆盖和反射系数模长。|Γ| ≥ 1 时保留原值并提示复核，严禁直接截断后用于无源负载匹配。通过文件检查后还需确认参考面、实际装配与校准的有效性。

导入后查看 comparison/report.html、comparison/comparison.json 和 index.csv。程序保留原始复数曲线、各次清单和摘要。随包提供的公开曲线和仿真曲线不可算入同板实测。修改文件、增加未知扫频、只换注释或更改带外数据，均无法据此增加有效的重复次数。校验用于发现混档和意外改动，不能单凭摘要证明真实测量或独立性。

## 从网分保存原始记录

每次扫频保存一对同名文件，例如 A1.s1p 和 A1.json。复制[清单模板](../assets/measurement-example.json)，替换占位值。用 `Get-FileHash A1.s1p -Algorithm SHA256` 读取文件摘要，转为小写。project_sha256 填制板所用工程快照的 SHA-256，所有记录使用同一份快照。程序核验曲线摘要和工程摘要的一致性，工程与实物的对应关系由操作者核对。

- SMA 校准面之后的转接线及板上网络均包含在测量中。只有校准到 J1 才填 J1。两种输入均只评价整板，不能直接分配位号。
- 只有经过核对的裸负载面才填 bare_load，并填写 deembedding_record 指向校准或去嵌记录。软件不从曲线猜测校准面。
- A 为 S1 装 0 Ω，P1、P2 空置。0 Ω 与 0R 等写法按同一装配处理，DNP 改写为小写也不算换件。B 只改变一个位置，填写实际料号、绝对容差和批次。A2 表示恢复 A。每种状态独立扫频至少两次，保留相同频点、线缆、姿态、校准号和插拔计数。重新插拔或移动线缆后另开一组。
- 现场保留原始 S1P 和装配照片。文件摘要能识别直接复用，不能证明重复测量彼此独立。

```sh
python scripts/tune.py A1.s1p runs/a1 --kind measurement --plane SMA --band 2402 2480 --manifest A1.json
python scripts/bench_session.py runs/compare A1.json A2.json B1.json B2.json R1.json R2.json
```

第一条命令假设在 SMA 处校准。第二条按采集顺序传入清单，A1 和 A2 两个文件的 assembly_id 均填 A，B1、B2 填 B，R1、R2 填 A2。比较固定为 2402–2480 MHz、50 Ω。

每次取全带最差 S11，各状态用中位数。记改善量为 A 减 B，门槛为 2 × max(三组中的最大重复极差，恢复前后的中位数差绝对值)。改善量大于门槛记 improved，低于负门槛记 worse，含边界的其余结果记 indistinguishable。详见 comparison.json。打开 report.html 可查看每组代表曲线、史密斯圆图及全组门槛检查。改善与达到 −10 dB 分开判断。该规则用于现场筛查，不能代替仪器不确定度评定。

## 追踪射频路径

先核对原理图中的必保留网络。倒 F 的短路臂可能导致信号侧焊盘与地同网。看到 dc_shorted_antenna_candidate 时停止自动分配，检查独立天线网、短接点及实际引脚。未核实网络分界时不要自动拆除对地支路。
