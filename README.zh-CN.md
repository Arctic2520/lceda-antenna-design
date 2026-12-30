# 嘉立创 PCB 天线设计与仿真 · V2.1 P0

作者 [Arctic2520](https://github.com/Arctic2520)

[首页](README.md) · [按任务找案例](examples/README.md) · [命令索引](scripts/README.md) · [安装与环境](references/runtime.md) · [验收记录](ACCEPTANCE.md) · [开发计划](ROADMAP.md)

[V2.1 P0 发布说明](https://github.com/Arctic2520/lceda-antenna-design/releases/tag/v2.1.0-p0) · [14 个交互案例](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.1.0-p0/lceda-antenna-design-v2.1.0-p0-offline.zip) · [源码与 Skill](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.1.0-p0/lceda-antenna-design-v2.1.0-p0.zip) · [SHA-256 校验表](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.1.0-p0/SHA256SUMS.txt)

[V2.0 RC1 发布说明](https://github.com/Arctic2520/lceda-antenna-design/releases/tag/v2.0.0-rc.1) · [校验表](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/SHA256SUMS.txt) · [RevB 调谐包](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1-RevB.zip) · [选型与仿真报告](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1-review.zh-CN.zip) · [源码与 Skill](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1.zip) · [离线复核包](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1-verification.zip)

完整解压后，双击 `RevB/index.html` 看手焊位置和测量步骤，或打开 `review/index.html` 比较不同天线和网格。P2 和 RC1 沿用同一份 RevB 工程与 Gerber。已有样板可直接复用。新打样时只向板厂提交 `MIFA-PI-0603-1mm-RevB-Gerber.zip`。

## 从原理图定位到实板铜层

[产品板检查](references/board-review.md)从原理图的器件引脚追踪到 PCB 焊盘。核对 WS63V100、WS63EV100 和 ESP32-C3 系列时，会同时查看具体型号、封装和端口功能。WS63EV100 的通信和雷达接收路径分开显示。模组缺少外接接口依据时，报告会提示补充资料。

在含 `scripts/board_review.py` 的源码目录安装依赖。下方命令先生成一份合成工程记录，再通过目录工程入口检查它。

```sh
python -m pip install "numpy>=2.1,<3" "shapely>=2.0,<3"
python scripts/doctor.py --profile board
python scripts/board_example.py ws63e runs/sample --folder
python scripts/board_review.py runs/sample/radio.eprj3 runs/paired
```

打开 `runs/paired/index.html`。先在“射频路径”中选共网焊盘，沿中间走线依次核对 L1、C2、C3、L2。再看“净空”页各层的占用，确认直边上有一处 14 × 8 mm 的候选区域。切到“回流”可逐段查看相邻参考地。若要模拟地铜缺口，运行 `python scripts/board_review.py --demo esp32-c3 --case split runs/split`，报告会标出 RF-3，返回 3。

检查本地 `.epro2` 时直接传入归档路径。`.eprj3` 要连同原理图和 PCB 目录一起保留。报告写在工程外的新目录。请按实际板材、预留区域和射频要求调整参数，合成记录中的尺寸和元件归属只适用于该例。

## V2.0 RC 首测预检和分批复查

使用本版源码中的 [assets/sweep.html](assets/sweep.html) 或配套的 RC 调谐包。检查第一批文件时，哪怕还缺一份，也可以先看每份文件的频带、导出步长、舍入范围和最差频点。频率单位不符时先核对仪器，缺一个带边时检查扫频设置。重复曲线不能当作两次采集。若仅因末位舍入无法判断，先从仪器重新导出更多有效数字，无法重导或仍存疑时再复测。

重新校准后另存一批。一次可选 2–8 份原件 ZIP，各批独立复算。核对结果包括每一批的建议和相对第 1 批发生变化的条件。校准编号或曲线复用时，报告标出涉及的批次。请保留每次的原始 S1P、照片和采集记录。

```sh
python scripts/rc_check.py runs/check
python scripts/bench_preflight.py runs/first --demo motion
python scripts/bench_batches.py runs/separate --demo
```

打开各输出目录中的 `index.html`。Windows 也可双击 `scripts/rc_check.cmd`。若要验证源码 ZIP，请把同版 `SHA256SUMS.txt` 放在 ZIP 旁，再把 ZIP 拖到脚本上。详见[独立复现、文件处理和分批复查](references/rc.md)。

## 从直连扫频到换件判断

打开 `RevB/sweep.html` 或源码里的 [assets/sweep.html](assets/sweep.html)。点“看合成示例”可切换十种情形，先看直连已达标、幅度相近但相位突变、换件未恢复这三种。

使用实板时，同时导入两次独立负载 L1、L2 和两次直连 A1、A2。核实仪器、校准面、接法与装配。直连两次均稳定达标时可以保留 0 Ω。需要试装时先保存本机记录，换件后追加 B1、B2，恢复直连后追加 R1、R2。

报告分别列出整带最差频点、相邻两次扫频的最大复反射差、同组极差和恢复漂移。分享版可导出摘要图和幅度 CSV，本机详版保留标识与文件摘要。原始文件另存到私有 ZIP。[校准面、阈值与复算步骤](references/decision.md)

```sh
python scripts/bench_report.py runs/example --demo
python scripts/bench_report.py runs/phase --demo --scenario motion
```

上面两组命令只用 Python 标准库。打开各自的 `index.html` 比较结果。第一组的改善量为 5.138 dB，超过本次 0.122 dB 的比较门槛。第二组虽然幅度接近，仍需检查相位差。两个结果均为合成示例。

## 离线复算和射频检查

在解压目录内用 Python 3.13 和 NumPy 运行 `python scripts/review_examples.py runs/review`。打开 `runs/review/index.html`，按候选和工况查看曲线。首次进入时指向 c00 的最差工况，即介电常数 4.5、线宽 1.05 mm。切换到 c03 后，S11 仍达到 −10 dB，但数值复核极差为 2.366 dB，需要停止。报告内的重开和 DRC 字段来自当时的工程记录。

安装 Shapely 2 并下载[公开 WS63E 工程](references/ws63-reference.md)后，运行 `python scripts/review_examples.py runs/review-board --ws63-archive ws63e.zip`。新报告会显示 U1.1 的通信路径和 U1.40 的雷达接收路径。核对原理图、网络与回流时保留各自的滤波器。公开板只用于走线检查。缺少外部天线端口证据的 BMH63 模组也只做检查。

### 使用标准库复现合成样例

在仓库根目录运行 `python scripts/rf_example.py ws63 runs/ws-guide`，打开 `runs/ws-guide/review/board1.html`。这是合成的 WS63 检查案例，只需 Python 3.13 标准库。每次使用新输出目录。

只用 Codex 做离线检查时，按[安装说明](references/runtime.md)执行 `--skill-only`，用 `doctor.py --profile skill` 核对样例和依赖文件。要查自己的板，先按[原工程只读检查](references/project.md)核对板框、参考地与可用的板边。需要仿真时再安装求解器。嘉立创 EDA 专业版的命令行接口用于生成测试工程或绘制副本。

## 先看芯片侧，再看天线端

[射频保护指南](references/rf-protection.md)提供 WS63 和 ESP32-C3 两套原理图核对示例，涵盖双引脚天线、独立短接符、额外支路和净空冲突。只有审核结果允许调整的三个天线端位号会参与匹配。独立试验工程将底面 R1、C1、C2 分别对应到 S1、P1、P2。原理图同步和铺铜后，检查六个引脚、短路臂、BOM、坐标文件和 Gerber。

RevB 的 S1 先焊 0 Ω，P1、P2 留空。使用 201 点的便携网分时，将频段设为 2390–2490 MHz，再做单端口校准。在[离线扫频页](assets/sweep.html)可以先单独检查独立 50 Ω 负载，也可以和样板一起复核。直连稳定未达标时，再看[容量扰动结果](references/sensitivity.md)，1.1 pF 是本轮同板试验候选。

将[离线采集表](assets/bench.html)保存到本机，用浏览器打开后填写记录并导出 `session.json`。[复测台账](references/session.md)支持整组导入、摘要校验和原始数据复算。[对照记录](examples/v1.8/README.md)区分公开数据、合成测试与实机验证。

## 在 23 mm π 型板上比较装配

打开离线报告中的[三档端口网格复核](references/convergence.md)，查看各装配的实线全波与虚线电路曲线。程序在 0.3–3.0 pF 范围内比较三个位置，84 个方案中有 19 个通过。S1 串联 1.2 pF 的三个容值在三档网格上的电路预测最差为 −15.651 dB。按 0.001 pF 步进细扫时，最大跨网格极差出现在 1.166 pF，达到 0.969 dB。报告保留原始分档结果，方便识别排序变化。

在 `runs/review/terminal/index.html` 中切换下限、标称和上限，实线为重新加载理想电容后的全波结果。九组中最差为 −15.489 dB，最大跨网格极差为 0.943 dB。标称值、容差端点和细扫结果分别列出。要看完整复数反射系数，打开[带载扫频表](examples/v2.0/confirmation/loaded.csv)。

以下命令用于复现 V1.9 历史网格，和端口局部加密的结果分开保存。

用 `python scripts/pi_workflow.py plan` 查看 64 次求解的安排。已有原始波形时，可直接[复核整组记录](references/four-port.md)并生成时间窗、网格和装配对照。

| 要做的事 | 选择 | 需要核对 |
|---|---|---|
| 查看已有结果 | [四端口对照](examples/v1.9/README.md) | 只需 Python 和 NumPy。可切换常规、加密和复核网格，查看全波和电路曲线 |
| 重新求解 | [求解与复算步骤](references/four-port.md) | openEMS、CSXCAD 和 scikit-rf。接入厂商器件时另备核实过的 S2P |
| 打样、焊接和换件 | [独立焊盘手焊板](references/pi.md) | 1 mm 双层板，三个间隙均为 0.80 mm。S1 先装 0603 的 0 Ω，P1、P2 留空 |
| 核对原生器件 | [独立工程回读](examples/v1.9/native/verified.json) | 封装间隙和手焊板不同。两个空置位仍有坐标和焊膏开口，工程用于检查 |

```sh
python scripts/pi_dashboard.py examples/v1.9 runs/compare
python scripts/pi_screen.py examples/v1.9 runs/screen
```

打开 `runs/compare/index.html`，选 S1 串联 1.5 pF。先比较同一网格内的两条曲线，再查看三档网格各自的全波结果。前一项检查四端口重建的误差，后一项检查数值随网格的变化。点击“史密斯图”并放大轨迹，可逐频读取 J1 的复阻抗。随附示例的 `runs/screen/screen.json` 返回 `per_assembly_fullwave`，保留各装配的全波结果，不输出自动选值表。

在同一块实板上按直连、换件、恢复直连的顺序各测至少两次，再按[复测说明](references/session.md)核对记录。同一 J1 参考面、相同工程铜形且换件料号相符时，`pi_bench.py` 分别列出测量与各档整板预测的差值。在 SMA 端校准的记录包含转接线，仍可比较同板换件前后。

## 区分匹配位号与参考面

[位置初筛和同板复测](references/session.md)包含完整命令、清单和判据。使用 23 mm π 板的 J1 直连仿真比较 P1、S1、P2。实测的 J1 或 SMA 数据用于整板反射比较。裸负载实测分配焊盘需要独立的去嵌记录。测量结果按改善、变差、无法区分三类保存，另行核对带内门槛。

见 [DN007 四组扫频](examples/v1.8/dn007-ablation/report.md)和[本地工具确认流程](references/runtime.md)。

## 在带走线的板上选位置

先按[环境说明](references/runtime.md)核对 openEMS 和嘉立创 EDA 命令行接口。用以下命令生成 23 × 45 mm 走线样板，查看几何计划，再按同一组设置比较三个结构参数组合。

```sh
python scripts/demo_project.py runs/source
python scripts/joint.py runs/source/project/Antenna.eprj3 assets/joint_auto_23mm.json runs/plan --plan-only
python scripts/joint.py runs/source/project/Antenna.eprj3 assets/joint_auto_23mm.json runs/auto
```

`runs/auto/index.html` 显示四边检查、每个淘汰原因和拟添加铜形。[随包结果](examples/v2.0/README.md)实际求解 34 次，上限为 48 次。核对源工程、目标频段、工况和铜形后，若决定绘制，把下方 HASH 换成本轮完整确认摘要。

```sh
python scripts/joint.py runs/source/project/Antenna.eprj3 assets/joint_auto_23mm.json runs/checked --replay runs/auto --draw --confirm-preview HASH
```

只有 `decision.json` 记为 `verified` 且 `copy_verified` 为真，才使用 `runs/checked/placement/project`。核对 `diff.json`、`readback.json` 和 `changes.svg`。任一输入或铜形变化都需重新预览。求解中断后按[联合选型指南](references/optimization.md)使用 `--resume` 在新目录继续。通过 MCP 操作时，求解和落图分别确认。

[常规配置和独立短尾方案](examples/v1.7/README.md)保留各自的仿真设置。制作底层馈线的 [0603 手焊板](references/pi.md)时运行 `python scripts/pi_board.py runs/pi`，按 J1 参考面单独验证。

## 数值复核与样板

| 项目 | 复现方法与判据 | 当前结果 |
|---|---|---|
| 边界与铜损 | [三种结构、两种边界及导电薄片](examples/v1.6/solver-check/report.md) | 蛇形倒 F 加密网格切换边界后相差 1.81 dB，超过 1 dB |
| 选型保护 | 按默认规则检查稳定性 | 历史三次谷点偏移 0.217%，最差值相差 1.83 dB。请求绘制时停止落图，返回 4。历史选项仅用于复核旧版结果 |
| 公开参考设计 | [独立建模与曲线对照](examples/v1.6/golden/report.md)，谷点偏差目标 2% 以内 | AN043 约 −1.26%，DN007 约 +12.29%。后者需重建过渡和参考地 |
| 射频接口 | 用 `product.py --profile` 对照[接口示例](assets/interface-example.json)，运行 test_v16.py | 合成单端路径通过，错误封装、引脚和保护区段阻止位号分配。真实产品板尚需原理图确认 |
| 测试板 | 按[装配与测量说明](references/measurement.md)生成三种结构和一块负载板 | 四板均完成工程回读和 DRC，等待制板与测量 |
| 工具集成 | [环境检查和 MCP](references/runtime.md)、[独立任务回放](eval/README.md) | 通过标准客户端列出 15 个工具，其中 10 个只读。用本机记录核对调谐判断，用模拟宿主回放拒绝、超时与恢复。在线模型调用独立记录 |

## 实测调谐与设计报告

运行以下三个案例，使用 Python 3.13，并为每次运行选择新目录。

```powershell
python scripts/tune.py examples/v1.5/79AF-01-2.4ghz.s1p runs/a --kind measurement --band 2402 2480 --plane "Published 79AF-01 input"
python scripts/tune.py examples/v1.5/Dart-01-2.4ghz.s1p runs/b --kind measurement --band 2402 2480 --plane "Published Dart-01 input"
python -m unittest discover -s tests -p test_v15.py -v
```

1. 79AF 实测最差 −12.98 dB。备选网络先串联 4.7 pF，再并联 9.1 nH。默认容差下预测最差 −14.93 dB，失配损耗仅减少 0.083 dB，建议保持直连。
2. Dart 实测最差 −4.50 dB。候选未改善全带结果，保留直连并报告未达标。
3. 合成网络测试验证 π、T、L 型识别、未知引脚、歧义分支、校准阻抗换算与缺失频段拦截。详见[验证用例](tests/test_v15.py)。

两组[公开实测数据](examples/v1.5/)来自独立天线。星闪产品工程没有明确的外接馈点。23 mm 测试板另行回放 16 次仿真记录并重新生成副本，回读保留 155 条原记录，DRC 通过。打开选型目录的 design.html 查看设计报告。

## 星闪产品板检查与自动选型

用 `python scripts/product.py device.epro2 runs/edges --depth 8` 检查距板边 8 mm 的区域。也可传入旧版 `.epro` 或本地 `.eprj3`。打开每块板的 `boardN.html`，切换板边和铜层，点击列表定位占用空间的图元。两个真实工程均识别到 BMH63。板边预览按几何包围盒筛查，异形边界与器件外形需复核。两个工程都没有确认外接馈点，保留原板。

要比较三种结构，先按下文生成测试板，并在 PowerShell 中设置好 `$py` 和 `$src`。运行 `& $py scripts/select_antenna.py $src runs/selection`，先看 `design.html` 和 `ranking.json`。新设计沿用默认的稳定性检查。若只需复核旧版排名，查看[历史数据](examples/v1.4/report.md)及[旧版判据](references/optimization.md)。

旧版以三次仿真中最差的带内 S11 排名。蛇形倒 F 为 −16.56 dB，蛇形单极子为 −7.96 dB，倒 F 为 −4.98 dB。蛇形倒 F 达到了当时的 −10 dB 目标，副本通过 DRC，[155 条原记录全部保留](examples/v1.4/diff.json)。三次结果相差 1.83 dB，超过当前 1 dB 的稳定性要求。

## 板上已经有走线，天线还能放在哪里？

在下面这块 23 × 45 mm 星闪测试板上，顶层参考地距离板边 8 mm。程序检查了正反两面的铜形，确认底层测试线没有穿过预留区，才开始调整蛇形倒 F 天线。

左边是原工程，右边是写入天线后的副本。蓝色的底层测试线和原有焊盘都留在原位。图中的虚线标出参考地边界。

![已有走线的星闪测试板与天线工程副本](examples/v1.3/routed/changes.svg)

本例以 50 Ω 为参考阻抗，要求 2402 至 2480 MHz 内每个采样点的端口反射系数 S11 不高于 −10 dB。程序从三组候选中选出两组折返、尾线长 2 mm 的天线，再加密网格、扩大空气域复核。三种设置下最差 S11 为 −16.61 dB。

程序用嘉立创 EDA 专业版打开副本，核对板框、铜形、焊盘、走线和网络，并执行设计规则检查（DRC）。下表列出两次改板和一次拒绝写入的结果。

| 原工程 | 程序做了什么 | 核对结果 |
|---|---|---|
| [底层有测试线](examples/v1.3/routed/report.md) | 保留原地铜，新增 12 块天线铜形和 2 个端子 | 155 条原记录全部保留，DRC 通过 |
| [已有旧天线](examples/v1.3/replace/report.md) | 核对原配置后替换 8 块铜形，沿用两个端子 | 其他 152 条记录不变，最差 S11 为 −16.70 dB，DRC 通过 |
| [底层走线穿过预留区](examples/v1.3/blocked.json) | 识别到最近铜形距板边只有 3.5 mm | 在求解前停止，未生成改板副本 |

当前可自动修改的工程有明确边界。板框须为矩形，顶层要有可识别的实心矩形参考地。已有导体支持两层直线走线、单层圆焊盘和矩形填充。含器件实例、过孔、复杂铺铜或未知图元时，程序停止写入。直线圆头与圆焊盘在仿真中按矩形近似。样板提供测试端子，尚未自动连接收发器，性能未经实板测量。

### 先生成一块测试板

准备 Windows x64、Python 3.13 和带命令行接口的嘉立创 EDA 专业版。在仓库根目录打开 PowerShell，按下列命令复现。首次安装会下载并校验 openEMS 全波电磁求解器。已有射频环境时跳过第一行。各次运行应使用新目录。

```powershell
py -3.13 scripts/setup_windows.py
$py = Join-Path $env:LOCALAPPDATA 'CodexAntenna/py/Scripts/python.exe'
& $py scripts/doctor.py --profile eda
& $py scripts/demo_project.py runs/routed-source
$src = 'runs/routed-source/project/Antenna.eprj3'
& $py scripts/project.py $src --inspect
& $py scripts/project.py $src runs/added
```

先看 `runs/added/changes.svg` 和 `report.md`。确认后用嘉立创 EDA 打开 `runs/added/project/Antenna.eprj3`。原工程与副本分别存放，工程标识相同，请分别打开。只检查板框和预留区时，可执行 `--inspect` 或 `--plan-only`。替换旧天线还需要提供与原铜形一致的起始配置并指定 `--replace-known`。

### 在 Codex 中检查已有工程

按[安装说明](references/runtime.md)部署技能后，可以这样描述改板需求。

> 用 $lceda-antenna-design 读取指定的嘉立创工程，检查板框、两面铜形和天线净空。按 23 mm 星闪示例的材料和频段优化，只向副本新增天线。保持原走线和网络不变，列出改动并核对设计规则。

如果有板框尺寸但尚无工程，可以从下方的独立样板开始。

## 板宽缩到 23 mm，星闪天线还能用吗？

把星闪样板从 40 mm 缩到 23 mm，原来的蛇形倒 F 天线仍然放得下，但端口反射变大了。以 50 Ω 为参考阻抗，我们要求 2402 至 2480 MHz 内每个采样点的反射系数 S11 都不高于 −10 dB。这个门限用于本例，不能代替星闪产品认证。

V1.2 固定了 23 × 45 mm 板框、8 mm 净空、馈点和辐射臂末端。优化器把折返从一组增至两组，尾线从 8 mm 缩至 2 mm。用同一套加密网格参数复算，带内最差 S11 从 −7.72 dB 降到 −18.00 dB，无需额外的匹配元件就达到了示例门限。

下图左侧是两块样板的顶层铜形。右侧橙线和绿线来自 openEMS 全波电磁仿真。蓝线用优化后的端口复阻抗和理想元件计算。

![23 mm 星闪样板的原始铜形、优化铜形和理想匹配曲线](examples/v1.2/summary.svg)

程序在 90 种几何可行组合中先算了 6 组。每得到一条新曲线，就优先试算当前较好方案附近的尺寸。随后又做了 3 次复核。下表比较直连时的带内最差值。

| 仿真设置 | 原始铜形 | 优化铜形 |
|---|---:|---:|
| 默认网格 | −7.61 dB | −18.53 dB |
| 加密网格 | −7.72 dB | −18.00 dB |
| 加密后扩大空气域 | 未计算 | −16.72 dB |

扩大空气域后，最差值出现在 2480 MHz，距门限还有 6.72 dB。这次搜索找到了满足要求的尺寸，未穷举全部组合。样板还没有接入实际收发器、馈线、外壳和电池。通信距离与辐射效率需要另行测试。

### 如果铜形不能改

可以保留原天线，用 [阻抗匹配脚本](scripts/matching.py) 比较直连、单个元件和两个元件组成的 L 形网络。以下两种接法都按信号源到天线的方向描述。数值取加密网格产生的端口阻抗，单位为 dB。

| 铜形 | 理想元件连接顺序 | 标称最差 S11 | 计入 ±5% 容差端点 |
|---|---|---:|---:|
| 原始 | 先串联 1.2 pF 电容，在天线端接一只 7.5 nH 电感到地 | −28.80 | −23.36 |
| 优化后 | 信号源侧接一只 9.1 nH 电感到地，再串联 3 pF 电容 | −26.30 | −23.57 |

元件值由初筛数据选出，在加密网格下保持不变。电路计算忽略器件损耗、引脚和焊盘寄生参数。嘉立创样板保留直连铜形。若能修改铜形，建议先测优化后的直连版本，再用矢量网络分析仪决定是否加装匹配元件。

## 复现 23 mm 独立样板

在 Windows x64 上准备 Python 3.13，在仓库根目录打开 PowerShell。首次安装会创建独立运行环境并下载校验 openEMS。已有依赖时可跳过第一行，已有技能目录时省略 `--skill` 及路径。每次运行请指定新目录。

```powershell
py -3.13 scripts/setup_windows.py --skill "$env:USERPROFILE/.codex/skills/lceda-antenna-design"
$py = Join-Path $env:LOCALAPPDATA 'CodexAntenna/py/Scripts/python.exe'
& $py scripts/doctor.py --profile rf
& $py scripts/optimize.py assets/sle_23mm_opt.json runs/auto23
```

先打开 `runs/auto23/review.html` 看铜形和曲线，再读 `report.md` 中的迭代记录。退出码 0 表示三种设置均通过。退出码 3 表示完成搜索后直连仍未达标。退出码 2 表示输入、文件或求解出错。[优化参数与匹配计算](references/optimization.md)介绍了如何调整搜索范围、锁定尺寸和单独计算元件。

如果安装了嘉立创 EDA 专业版，并可使用其命令行接口，执行以下命令生成独立样板并导出复核数据。

```powershell
& $py scripts/doctor.py --profile eda
& $py scripts/draw.py runs/auto23 runs/pcb23
& $py scripts/archive_run.py runs/auto23 runs/pcb23 runs/evidence23
```

程序保存工程后会重新打开，核对铜面、焊盘、网络和板框，执行设计规则检查（DRC）。保留完整的 `runs/pcb23/project` 目录。用嘉立创 EDA 专业版打开 `Antenna.eprj3`，展开 Board1 后双击 PCB1。

## 在 Codex 中优化独立样板

安装完成后，可以直接把板框、频段、允许调整的参数和验收目标交给 [天线设计技能](SKILL.md)。以下请求使用固定板宽的独立样板。

> 用 $lceda-antenna-design 运行 23 mm 星闪示例。板长 45 mm，顶部净空 8 mm，馈点和天线末端固定。目标为 2402 至 2480 MHz 内 S11 不高于 −10 dB。先优化铜形，再复算匹配网络，分别给出结果。复核通过后生成嘉立创样板。

也可以直接运行 Python 脚本。需要迁移环境、编译 FastHenry 线圈求解器或指定已有软件路径时，参阅[安装说明](references/runtime.md)。

## 选择模型

下表列出八种天线结构的起始配置。已有线圈还可以从指定格式的 Gerber 走线文件复算。

| 任务 | 配置文件 | 求解与说明 |
|---|---|---|
| 13.56 MHz 矩形线圈、已有导体路径 | [nfc.json](assets/nfc.json) | [FastHenry 与 Gerber](references/nfc.md) |
| 微带矩形贴片 | [patch.json](assets/patch.json) | [openEMS 集总馈电](references/rf.md) |
| 倒 F、蛇形倒 F | [ifa.json](assets/ifa.json)、[mifa.json](assets/mifa.json) | [短路臂和端口](references/planar.md) |
| 蛇形单极子、倒 L、直单极子 | [meander.json](assets/meander.json)、[inverted_l.json](assets/inverted_l.json)、[monopole.json](assets/monopole.json) | 顶层铜和有限地 |
| 平衡偶极子 | [dipole.json](assets/dipole.json) | 双臂、中心平衡端口 |
| 星闪 SLE 尾线长度比较 | [nearlink_sle.json](assets/nearlink_sle.json) | 复用蛇形倒 F，比较 7、8、9 mm |

图中的六种平面射频结构支持自动优化。矩形贴片和近场通信（NFC）线圈沿用参数扫描。星闪示例采用蛇形倒 F，其他协议也可以根据芯片端口和工作频段选型。

![六种平面天线的铜形和扫频示例](references/preview.png)

## 其他结构与网格复核记录

下表为早期独立运行的记录。采用 50 Ω 理想端口，取 2402–2480 MHz 内最差采样点。前三款的板框均为 40 × 45 mm。默认和加密分别采用 mesh / z_cells / subdivisions 为 22 / 3 / 2 与 28 / 4 / 3。不同运行的终止步数可能略有差异。

| 结构 | 默认网格 | 加密复核 |
|---|---:|---:|
| 蛇形倒 F | −21.28 dB | −21.69 dB |
| 倒 F | −19.02 dB | −17.96 dB |
| 蛇形单极子 | −12.85 dB | −12.97 dB |
| 倒 L | −17.32 dB | 未复核 |
| 直单极子 | −12.91 dB | 未复核 |
| 平衡偶极子 | −12.53 dB | 未复核 |

样板未包含 WS63 芯片、完整匹配网络、实际连接器、外壳或电池。几何样板没有写入真实材料层叠。S11 表示端口匹配，无法据此确定整机效率、读距或吞吐量。倒 F 的辐射臂与地经短路臂直流相连，接入产品之前须单独处理馈电和网络边界。已有板的 Gerber 导入只支持指定格式的线圈走线。

## 测试

完整测试集需 Python 3.13 和 NumPy。独立电路、铜形与 MCP 检查还需相应的可选依赖，详见[环境说明](references/runtime.md)。查看测试末尾的 `skipped` 数量，确认有哪些项目未运行。

```powershell
python -m unittest discover -s tests -v
```

自动测试覆盖直流连通、铜面并集、端口间隙、异常尺寸、输入与历史结果一致性等。GitHub Actions 配置只运行离线测试。全波仿真、EDA 回读和硬件验收需在相应环境执行。

## 使用许可

[Arctic2520](https://github.com/Arctic2520) 的程序和技能指令采用 [GPL-3.0-or-later](LICENSE)，原创天线几何与装配设计采用 [CERN-OHL-P-2.0](LICENSES/CERN-OHL-P-2.0.txt)，原创文档、图表及仿真记录采用 [CC-BY-4.0](LICENSES/CC-BY-4.0.txt)。[FusedStamen 的两份测量样本](examples/v1.5/README.md)保留[原 MIT 声明](examples/v1.5/LICENSE-data.txt)。

按 [REUSE.toml](REUSE.toml) 查看各文件的授权范围。用户提供的工程仍归原权利人所有。复用包内设计时请保留对应的许可与署名。外部求解器、器件库和厂商参考资料沿用各自的许可。
