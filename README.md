# 嘉立创 EDA 天线设计助手

[![自动测试](https://github.com/Arctic2520/lceda-antenna-design/actions/workflows/test.yml/badge.svg)](https://github.com/Arctic2520/lceda-antenna-design/actions/workflows/test.yml)
[安装 Skill](references/runtime.md) · [中文手册](README.zh-CN.md) · [案例](examples/README.md) · [目标验收表](ACCEPTANCE.md) · [English](README.en.md)

打开嘉立创 EDA 专业版工程，先查清芯片从哪个引脚接到天线，板边还剩多少净空，馈线下方有没有连续的参考地。需要选型时，可以用 openEMS 比较天线。在支持写入的矩形双层板上，确认铜形后可生成工程副本，再重开核对网络、走线和设计规则（DRC）。打样后，可导入矢量网络分析仪的 S1P 文件，比较换件前后的反射。

[V2.1 P0 发布说明](https://github.com/Arctic2520/lceda-antenna-design/releases/tag/v2.1.0-p0) · [14 个交互案例](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.1.0-p0/lceda-antenna-design-v2.1.0-p0-offline.zip) · [源码与 Skill](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.1.0-p0/lceda-antenna-design-v2.1.0-p0.zip) · [SHA-256 校验表](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.1.0-p0/SHA256SUMS.txt)

## V2.1 P0 · 核对原理图、馈线与参考地

一块 WS63EV100 板上有两根天线，哪根接通信口？完整解压[离线案例包](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.1.0-p0/lceda-antenna-design-v2.1.0-p0-offline.zip)，打开 `V2.1-P0/index.html`，选择第一份报告。搜索 `U1.40`，可以从图纸上的 RFI 引脚定位到雷达接收焊盘。再选 `U1.1`，就能沿通信路径查看哪些电容属于芯片侧滤波器。

在含 `scripts/board_review.py` 的源码根目录运行下面的命令。建议 Python 3.13。三组样例使用合成工程记录，无需开通模型接口、启动编辑器或连接仪器。

```sh
python -m pip install "numpy>=2.1,<3" "shapely>=2.0,<3"
python scripts/doctor.py --profile board
python scripts/board_review.py --demo ws63e runs/dual
python scripts/board_review.py --demo esp32-c3 --case split runs/split
python scripts/board_review.py --demo bmh63 runs/module
```

分别打开各输出目录的 `index.html`。重复运行时换一个新目录。

| 案例 | 预期结果 | 退出码 |
|---|---|---|
| `dual` 双天线 | 18 个已接线引脚一致，通信和雷达分别接到 ANT1、ANT2。两条路径都能追踪到参考地 | 0 |
| `split` 参考地缺口 | 引脚一致，RF-3 下方仍有一处缺口。点击缺口可定位到内层 15 | 3 |
| `module` 模组 | 识别 BMH63，提示核对外接接口，保留原电路 | 3 |

返回 3 时报告已生成，板上还有待核对项。检查自己的项目可运行 `python scripts/board_review.py device.eprj3 runs/device`。目录工程须保留配套的 `pcb` 和 `sch`。也可直接读取 `.epro2`。本次检查只读，候选位号供核对，不执行改板。[查看检查参数与结果文件](references/board-review.md) · [查看验收表](ACCEPTANCE.md)

## 先检查 RevB 扫频，再决定要不要换件

下载 [RevB 调谐包](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1-RevB.zip)，完整解压后双击 `RevB/sweep.html`。页面在本机运行，无需安装 Python。拖入网分导出的 S1P，展开“逐文件预检”。即使只收到部分文件，也能看出哪些可以保留，哪些要重新导出，哪些需要复测。若同一块板重新校准过，展开“分批复查”，分别核对每次的接线、姿态和测量结果。

**手边没有样板也能试。** 点“看合成示例”，选“两次幅度相近，相位突变”。两条幅度曲线几乎重合，清单会标出 2402 MHz 处的复反射差，提示复测 A1、A2，保留 L1、L2。Windows 下解压源码包，双击 [scripts/rc_check.cmd](scripts/rc_check.cmd) 可在新目录核对安装和离线流程。[查看复现步骤](references/rc.md)

## V2.0 RC1 下载

[候选版说明](https://github.com/Arctic2520/lceda-antenna-design/releases/tag/v2.0.0-rc.1) · [SHA-256 校验表](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/SHA256SUMS.txt) · [开发路线](ROADMAP.md)

已有 RevB 样板可直接复用。下方下载对应 V2.0 RC1，工程与 Gerber 均未改动。上方产品板检查使用 V2.1 P0 源码。

| 你要做的事 | 下载 | 完整解压后打开 |
|---|---|---|
| 查看手焊位置，导入扫频，判断是否换件并生成报告 | [RevB 调谐包](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1-RevB.zip) | `RevB/index.html`，或直接进入 `RevB/sweep.html` |
| 比较天线结构，查看仿真曲线和板边冲突 | [选型与仿真报告](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1-review.zh-CN.zip) | `review/index.html` |
| 在自己的工程中运行 | [源码与 Skill](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1.zip) | 按[安装指南](references/runtime.md)选择离线检查、仿真或绘制 |
| 复核安装、逐文件诊断、分批结论和授权记录 | [离线复核包](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1-verification.zip) | `RevB-RC/README.md`，配合同版源码使用 |

## 23 mm 走线板上，哪种天线能放得下？

![23 × 45 mm 走线板的顶层铜形和六组仿真结果。c00 最差 S11 为 −13.039 dB，c03 的数值复核未通过。](examples/v2.0/selection/overview.svg)

在这块 **23 × 45 mm 走线板**上，4 条板边、2 个馈点偏移和 3 种铜形共组成 24 个方案。6 个通过几何检查，2 个覆盖 2402–2480 MHz 全带，其中只有 **c00** 通过网格与空气域复核。它的尾段长 1 mm，带内最差 S11 为 **−13.039 dB**。副本保留原走线，新增 12 个铜形和 2 个测试焊盘，回读和 DRC 通过。[查看结果与判断依据](examples/v2.0/README.md)

## 离线查看选型过程

下载仓库 ZIP 并解压，在含 `SKILL.md` 的目录运行。需要 Python 3.13 和 NumPy。每次使用新输出目录。

```sh
python scripts/review_examples.py runs/review
```

打开 `runs/review/index.html`。切换 34 组仿真工况，查看哪一组决定了最差值，再点开四边检查图。报告还会标出两种应停止改板的故障，并重算 π 型板的网格差异。复算使用随包数据，无需联网、编辑器或模型接口。

## 跟着原理图查馈点

只安装了 Python 时，可以先运行合成的 WS63 示例。

```sh
python scripts/rf_example.py ws63 runs/ws
```

打开 `runs/ws/review/board1.html`。在这份 WS63 示例里，芯片侧的 C1、L1、C2 需要保留，天线侧的 C3、L2、C4 可以参与匹配。[试试净空被占用的情况](examples/README.md)

[公开 WS63E 四层板](references/ws63-reference.md)有两条独立路径。U1 的 1 脚连接通信天线，40 脚连接雷达接收天线。两条路径上的近芯片滤波器都保留。对于内置天线的 BMH63 模组，需要先确认外接接口。

## 检查自己的 PCB

如果用 Codex，可先[离线安装 Skill](references/runtime.md)。把工程路径和下面的请求一起交给 Codex。需要仿真或绘制时，再按安装指南准备求解器或嘉立创 EDA 命令行接口。

> 用 $lceda-antenna-design 检查这块板的四条板边，标出影响天线净空的元件和走线。先给我看馈点和可调位号。确认后再比较 2.4 GHz 天线，只在通过复核的工程副本上绘制。

也可以直接运行只读检查。将 `device.epro2` 换成你的 `.epro`、`.epro2` 或本地 `.eprj3` 文件路径。

```sh
python scripts/product.py device.epro2 runs/edges --depth 8
```

打开 `runs/edges/board1.html`，切换板边和铜层，点击冲突项定位图元。归档工程只读。符合板框和参考地要求的矩形双层板，可在副本上绘制倒 F 或蛇形倒 F。[核对板框与参考地](references/project.md)

## 同一颗电容放在哪里？

[23 mm π 型手焊板](references/pi.md)采用底面馈线，在连接器 J1 端比较串联和两侧并联三种接法。经过 [27 组端口网格复核](references/convergence.md)，84 个单电容方案中有 19 个通过筛选。按三档网格与容差端点的最差值排序，S1 串联 1.2 pF 排在首位，与 1.1 pF 只差 0.014 dB。最细网格上的先后次序相反，报告保留两者的对照。

将 S1 设为 **1.1、1.2、1.3 pF**，每个容值单独跑三档网格。九次全波仿真中，最差 S11 为 **−15.489 dB**，出现在 1.3 pF、2480 MHz。打开 `runs/review/terminal/index.html` 可逐频对照[带载数据](examples/v2.0/confirmation/loaded.csv)。这里使用理想电容，实际器件还需同板复测。

考虑 0603 封装后，[26 款村田电容模型](references/sensitivity.md)中 1.0 pF 的标称预测最优。只改变容量 ±0.1 pF，保留其余串联阻抗时，这一型号在区间内部出现 1.024 dB 的网格差异，超过 1 dB 复核线。9 个入围型号中，1.1 pF 的区间最差 S11 最低，为 **−14.236 dB**。若直连稳定未达标且测量检查通过，可将它作为首个试装件。

历史网格仍可独立复现。P1 并联 0.8 pF 时，带内最差 S11 从 −10.21 dB 变为 −9.76 dB，达标判断翻转，程序停止这组数据的自动筛选。

安装 NumPy 后，运行下方命令并打开 `runs/compare/index.html`，切换装配和网格，查看[独立全波仿真与电路预测](examples/v1.9/README.md)。

```sh
python scripts/pi_dashboard.py examples/v1.9 runs/compare
```

## RevB 要不要换电容？

先让 P1、P2 留空，S1 焊 0 Ω。用同一次校准，分别对独立 50 Ω 负载和样板各扫两次。把 `L1.s1p`、`L2.s1p`、`A1.s1p`、`A2.s1p` 一起放入[离线扫频页](assets/sweep.html)，确认校准面和装配记录。**直连两次都满足 2402–2480 MHz 带内 S11 ≤ −10 dB，且测量条件和重复性检查通过，就可以保留 0 Ω。**

如果直连稳定未达标，工具按三档网格和容值区间筛选试装件。换件后追加 B1、B2，恢复 0 Ω 后追加 R1、R2。报告分别回答“换件后是否达标”和“改善是否超过重复波动与恢复漂移”。校准停在 SMA 端时，结果包含转接线。

![RevB 合成示例。换件组最差 S11 为 −11.105 dB，改善 5.138 dB，比较门槛 0.122 dB。](examples/v2.0/bench-demo.svg)

在报告中点曲线编号可查看最差频点。分享版隐藏板号、批次和原始相位，支持另存摘要图和幅度表。[记录、归档与复算步骤](references/decision.md)

## 按任务查找

| 任务 | 操作说明 | 可核对的结果 |
|---|---|---|
| 核对芯片侧滤波器和匹配位 | [WS63 与 ESP32-C3](references/rf-protection.md) | [净空和支路检查](examples/README.md) |
| 在已有走线的板上放天线 | [选型与复核](references/optimization.md) | [铜形变化](examples/v1.3/routed/changes.svg) |
| 比较板框与参考地的影响 | [射频仿真](references/rf.md) | [DN007 四组对照](examples/v1.8/dn007-ablation/report.md) |
| 比较 π 型板的四种装配 | [四端口复算](references/four-port.md) | [三档网格与独立全波](examples/v1.9/README.md) |
| 用实测扫频调谐 | [校准面与匹配](references/tuning.md) | [两份公开样本](examples/v1.5/README.md) |
| 在同一块板上换件复测 | [装配与复测](references/session.md) | [手焊板底面](examples/v1.7/pi/assembly.svg) |
| 判断是否换件并生成报告 | [测量与调谐判断](references/decision.md) | [合成示例摘要图](examples/v2.0/bench-demo.svg) |
| 估算 NFC 线圈的电感 | [FastHenry 与 Gerber](references/nfc.md) | [线圈计算记录](examples/v1.1/nfc.csv) |

[命令索引](scripts/README.md) · [Skill 工作流程](SKILL.md) · [离线评测](eval/README.md) · [版本记录](CHANGELOG.md) · [开发计划](ROADMAP.md)

## 使用许可

[Arctic2520](https://github.com/Arctic2520) 的程序和技能指令采用 [GPL-3.0-or-later](LICENSE)，原创天线几何与装配设计采用 [CERN-OHL-P-2.0](LICENSES/CERN-OHL-P-2.0.txt)，原创文档、图表及仿真记录采用 [CC-BY-4.0](LICENSES/CC-BY-4.0.txt)。[FusedStamen 的两份测量样本](examples/v1.5/README.md)保留[原 MIT 声明](examples/v1.5/LICENSE-data.txt)。

按 [REUSE.toml](REUSE.toml) 查看各文件的授权范围。用户提供的工程仍归原权利人所有。复用包内设计时请保留对应的许可与署名。外部求解器、器件库和厂商参考资料沿用各自的许可。

[Arctic2520](https://github.com/Arctic2520) · V2.1 P0 · #嘉立创EDA AI生态热身赛
