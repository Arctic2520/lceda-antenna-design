# 嘉立创 EDA 天线设计助手

[![自动测试](https://github.com/Arctic2520/lceda-antenna-design/actions/workflows/test.yml/badge.svg)](https://github.com/Arctic2520/lceda-antenna-design/actions/workflows/test.yml)
[安装 Skill](references/runtime.md) · [中文手册](README.zh-CN.md) · [案例](examples/README.md) · [目标验收表](ACCEPTANCE.md) · [English](README.en.md)

用 Codex 或 Python 检查嘉立创 EDA 专业版工程的板边净空和射频馈点，调用 openEMS 比较候选天线。方案通过复核后，可在 PCB 工程副本上绘制天线。打样后，导入矢量网络分析仪的 S1P 文件，比较换件前后的反射。

![23 mm 走线板的短尾铜形和两组带内最差 S11 仿真值。首轮候选 −9.11 dB，短尾方案 −13.02 dB，门槛 −10 dB。](examples/v1.7/compare.svg)

在这块 **23 × 45 mm 星闪测试板**上，程序检查了 4 条板边、2 个馈点偏移和 2 种结构。16 个组合中有 4 个能放下。材料和线宽变化后，首轮候选的带内最差反射系数 S11 从 −16.02 dB 升至 −9.11 dB，未达到 −10 dB 要求。另用短尾方案复核，最差值为 −13.02 dB，副本通过设计规则检查（DRC）。两次仿真的网格设置也有差异。[查看配置和仿真记录](examples/v1.7/README.md)

## 先看一份射频检查报告

在 GitHub 的 **Code** 菜单选择 **Download ZIP**，解压后进入含 `SKILL.md` 的目录。这个合成案例只用 Python 3.13 标准库，无需安装嘉立创 EDA 或求解器。每次运行请用新目录。

```sh
python scripts/rf_example.py ws63 runs/ws
```

打开 `runs/ws/review/board1.html`。在这份 WS63 示例里，芯片侧的 C1、L1、C2 需要保留，天线侧的 C3、L2、C4 可以参与匹配。实际板上的位号需用原理图核对。[试试净空被占用的情况](examples/README.md)

## 检查自己的 PCB

如果用 Codex，可先[离线安装 Skill](references/runtime.md)。把工程路径和下面的请求一起交给 Codex。需要仿真或绘制时，再按安装指南准备求解器或嘉立创 EDA 命令行接口。

> 用 $lceda-antenna-design 检查这块板的四条板边，标出影响天线净空的元件和走线。先给我看馈点和可调位号。确认后再比较 2.4 GHz 天线，只在通过复核的工程副本上绘制。

也可以直接运行只读检查。将 `device.epro2` 换成你的 `.epro`、`.epro2` 或本地 `.eprj3` 文件路径。

```sh
python scripts/product.py device.epro2 runs/edges --depth 8
```

打开 `runs/edges/board1.html`，切换板边和铜层，点击冲突项定位图元。归档工程只读。符合板框和参考地要求的矩形双层板，可在副本上绘制倒 F 或蛇形倒 F。[核对板框与参考地](references/project.md)

## 同一颗电容放在哪里？

[23 mm 手焊板](references/pi.md)采用底面馈线，需在连接器 J1 端单独仿真。在连接器侧 P1 并联 0.8 pF 时，加密网格给出的带内最差 S11 为 −10.21 dB，复核网格为 −9.76 dB。同一装配从达标变为未达标。程序保留各装配的全波结果，暂停自动选值。

安装 NumPy 后，运行下方命令并打开 `runs/compare/index.html`，切换装配和网格，查看[独立全波仿真与电路预测](examples/v1.9/README.md)。

```sh
python scripts/pi_dashboard.py examples/v1.9 runs/compare
```

## 按任务查找

| 任务 | 操作说明 | 可核对的结果 |
|---|---|---|
| 核对芯片侧滤波器和匹配位 | [WS63 与 ESP32-C3](references/rf-protection.md) | [净空和支路检查](examples/README.md) |
| 在已有走线的板上放天线 | [选型与复核](references/optimization.md) | [铜形变化](examples/v1.3/routed/changes.svg) |
| 比较板框与参考地的影响 | [射频仿真](references/rf.md) | [DN007 四组对照](examples/v1.8/dn007-ablation/report.md) |
| 比较 π 型板的四种装配 | [四端口复算](references/four-port.md) | [三档网格与独立全波](examples/v1.9/README.md) |
| 用实测扫频调谐 | [校准面与匹配](references/tuning.md) | [两份公开样本](examples/v1.5/README.md) |
| 在同一块板上换件复测 | [装配与复测](references/session.md) | [手焊板底面](examples/v1.7/pi/assembly.svg) |
| 估算 NFC 线圈的电感 | [FastHenry 与 Gerber](references/nfc.md) | [线圈计算记录](examples/v1.1/nfc.csv) |

[命令索引](scripts/README.md) · [Skill 工作流程](SKILL.md) · [离线评测](eval/README.md) · [版本记录](CHANGELOG.md) · [开发计划](ROADMAP.md)

## 使用许可

[Arctic2520](https://github.com/Arctic2520) 的程序和技能指令采用 [GPL-3.0-or-later](LICENSE)，原创天线几何与装配设计采用 [CERN-OHL-P-2.0](LICENSES/CERN-OHL-P-2.0.txt)，原创文档、图表及仿真记录采用 [CC-BY-4.0](LICENSES/CC-BY-4.0.txt)。[FusedStamen 的两份测量样本](examples/v1.5/README.md)保留[原 MIT 声明](examples/v1.5/LICENSE-data.txt)。

按 [REUSE.toml](REUSE.toml) 查看各文件的授权范围。用户提供的工程仍归原权利人所有。复用包内设计时请保留对应的许可与署名。外部求解器、器件库和厂商参考资料沿用各自的许可。

[Arctic2520](https://github.com/Arctic2520) · V1.9 · #嘉立创EDA AI生态热身赛
