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

## 把同板记录与四端口预测并排核对

请先完成上面的 `bench_ledger.py` 采集。同一批次保持板端插拔计数、校准与线缆一致。换件前断开仪器，若板端重新插拔或更换了夹具，请另存批次。下例中 `board01` 是已核对的同板台账，`Antenna.eprj3` 是采集时的同一份手焊板工程。

```sh
python scripts/pi_bench.py runs/board01 runs/pi/project/Antenna.eprj3 runs/comparison
```

先检查输出目录中的 `index.html` 和 `comparison.json`。原始扫频的带内最差值、同状态重复极差和恢复漂移仍以台账为准。报告不会从整板扫频自动分配位号。

- 对于在 SMA 端校准的记录，保留包含转接线的同板比较。合成样例会明确标注，其他元件或位号也不套用已有的器件数值。
- 对于在 J1 校准的手焊板，程序检查工程及 PCB 的摘要、铜形、过孔和焊盘。识别旧版和 RevB 的底面文字方向。原生封装试验板与这份模型不同。
- 历史器件对照（不加 `--terminal`）要求 P1、P2 不装，A 和 A2 的 S1 为 0 Ω，B 的 S1 是 GRM1885C1H1R5BA01D，1.5 pF、±0.1 pF。请记录实际铭牌和批次。更换其他料号时仍可使用同板比较。
- 程序将复反射系数插值到相同的 81 个频点，分别对 A、B 的带内最差值取各组中位数。A 与理想直连全波比较，B 与[已保存的厂商模型整板预测](four-port.md)比较。差值均为复测减去仿真。网格复核未通过时并列保留各档差异，不推荐容值。
- `repeat.csv` 在台账的共同频点逐对比较复反射系数。分别列出 A、B、A2 各组内的最大 `|Γ₁ − Γ₂|`，以及 A 与 A2 所有组合中的最大值。页面标出差值最大的两次扫频、对应频率和模长差。两次扫频的 S11 幅度接近时，仍可发现相位变化。此项只用于排查复测差异，不改变原来的判定。
- 对照报告同时列出带内原始点数、最大间距及插值前后最差值的变化。若换用 81 个频点后有扫频跨过 −10 dB，报告会单列文件编号。按原始扫频判断，在该频率附近加密复测。
- 真实连接器、0 Ω 器件、板材、姿态与焊接均会影响差值。芯片侧安全边界和裸负载匹配另行核对。

## 换件前检查原始文件

想判断是否需要换件，用[同板调谐和报告](decision.md)一起检查负载、直连和装配记录。下面的 `bench_check.py` 用于单独检查一类扫频文件。

在 23 × 45 mm 手焊板上，P1、P2 始终留空。固定线缆和板，先焊 S1 的 0 Ω。用网分的 Port 1 或 CH0、S11、50 Ω。以下几种设置都能直接采到 2402 MHz 和 2480 MHz。101 点窄扫仅覆盖目标频带，若需观察带外谐振请另开宽扫。

| 点数 | 起止频率 MHz | 步进 MHz | 带内原始点 |
|---:|---:|---:|---:|
| 101 | 2402–2480 | 0.78 | 101 |
| 201 | 2390–2490 | 0.5 | 157 |
| 301 | 2350–2500 | 0.5 | 157 |
| 401 | 2300–2600 | 0.75 | 105 |
| 601 | 2300–2600 | 0.5 | 157 |

先设置频点，再在实际参考面做开路、短路、负载校准。若在 SMA 端校准后再接 U.FL 线，记录表选 SMA。可用另一只在 2.4 GHz 有规格的 50 Ω 负载，独立扫两次。回接校准件时用 `--load calibration`，负载来历未确认时用 `--load unknown`。−20 dB 是本项目排查明显异常的参考线，不能用来证明测量精度。使用 `bench_check.py` 时分开检查两类文件。使用同板报告时在同一目录放入 L1、L2 和样板原件，负载文件单独标记。

在浏览器中打开[离线扫频页](../assets/sweep.html)。先选检查对象和校准面。样板文件按下方命令命名，可以选择截至当前阶段的全部 2、4 或 6 份，次序由文件名决定。已确认上一组记录后，可按页内提示成对追加。A2.s1p 是直连组的第二次，R1、R2 才是恢复组。负载检查接受一至两份单独命名的文件。页面按输入数据画图，摘要另存，文件留在本机。六份文件检查完成后，用页面中的链接带入文件名、校准面和 SHA-256 摘要。浏览器无法计算摘要时仍可手填。正式台账会核对带入的摘要、工程、装配记录和样例曲线。如果文件或校准条件改变，请重新检查后再建台账。

```sh
python scripts/bench_check.py runs/check-load L1.s1p L2.s1p --plane SMA --load independent
python scripts/bench_check.py runs/check-a A1.s1p A2.s1p --plane SMA
python scripts/bench_check.py runs/check-b A1.s1p A2.s1p B1.s1p B2.s1p --plane SMA
python scripts/bench_check.py runs/check-all A1.s1p A2.s1p B1.s1p B2.s1p R1.s1p R2.s1p --plane SMA
```

打开每个目录的 index.html。第一步检查两次直连的最差值和频点，第二步只更换 S1（可先试[1.1 pF](sensitivity.md)），第三步恢复 0 Ω。遇到重复曲线、频率表不同或 50 Ω 设置错误时先复测。同一装配两次达标判断不一致、最差值恰在门槛上或采样过疏时，报告提示复核。对于等于 −10 dB 的整板记录或等于 −20 dB 的负载记录，计算中只消除 10⁻¹⁰ dB 以内的浮点误差，保留所有原始复数值。这项处理不代表仪器精度。文件检查不替代实际校准与工程台账。

## 在端口局部加密的三档网格上核对料号

```sh
python scripts/pi_catalog.py runs/parts
python scripts/pi_catalog.py runs/rebuilt --models path/to/1608_0603
python scripts/pi_bench.py runs/ledger board/project/Antenna.eprj3 runs/terminal-bench --terminal
```

第一条命令用 NumPy 核对[归档预测](../examples/v2.0/parts/nominal.json)的来源和排名。第二条需要 scikit-rf 和[村田 GRM 系列](https://www.murata.com/en-global/tool/data/sparameterdata/sparameter-mlcc)的本地串联 S2P 文件。使用 v79 的 Temperature_compensating/1608_0603 目录，程序按[26 个型号和文件摘要](../examples/v2.0/parts/catalog.json)识别。完整器件文件由使用者从厂商取得。各个频点均按 50 Ω 端口处理，电路端接与矩阵消元相互核对。

标称值范围为 0.5–3.0 pF，温度 25 °C，偏压 0 V。12 款通过三档网格的 −10 dB 门槛与 1 dB 极差检查。1.0 pF 型号 GRM1885C1H1R0BA01 的最差 S11 为 −18.392 dB，1.2 pF 为 −14.236 dB，1.5 pF 为 −11.526 dB。封装模型改变了排名。以上是标称模型的电路预测，与理想负载的独立全波验证分别报告。相邻容值来自不同料号，不能据此给出单颗器件容差结论。

第三条使用已核对的台账。S1 的订货号需与模型名加 D 后缀一致，标称值匹配，绝对容差为 ±0.1 pF。若在 SMA 端校准，复测报告只比较带线的各组数据。只有具备 J1 校准依据时才按各档输出仿真差值。默认不加 --terminal 时保留早期 1.5 pF 对照。
