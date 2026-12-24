# 嘉立创 EDA 天线设计助手

[![自动测试](https://github.com/Arctic2520/lceda-antenna-design/actions/workflows/test.yml/badge.svg)](https://github.com/Arctic2520/lceda-antenna-design/actions/workflows/test.yml)
[中文使用手册](README.zh-CN.md) · [目标验收表](ACCEPTANCE.md) · [版本计划](ROADMAP.md) · [English](README.en.md)

作者 [Arctic2520](https://github.com/Arctic2520) · V1.9 · #嘉立创EDA AI生态热身赛

在一块已经布好走线的 PCB 上，哪条板边能放天线？哪种结构能在整个工作频段内达标？这套 Codex Skill 可以读取嘉立创 EDA 专业版工程，标出板边冲突，调用 openEMS 比较候选天线，并在满足绘制条件的工程副本中落图。打样后，你还可以导入矢量网络分析仪的测量文件，比较直连和匹配方案。

## 换一颗电容，反射会改善多少？

在 23 × 45 mm 的[π 型手焊板](references/pi.md)上，先把 J1、P1、S1 和 P2 做成四个端口。用一组端口数据算出四种装配的反射，再把每种装配分别交给 openEMS 求解。下图给出 2402–2480 MHz 内最差的 S11，数值越负，反射越小。

![四种装配的全波结果与四端口重建对比](examples/v1.9/overview.svg)

以接口侧 P1 并联 0.8 pF 为例，复核网格上的电路预测为 −9.70 dB，独立全波为 −9.76 dB。两者都未达到 −10 dB，前一档网格的全波结果却是 −10.21 dB。S1 串联 1.5 pF 时，首次加密网格又让最差 S11 变化了 4.45 dB。程序因此保留逐案全波，暂停自动选值。[查看网格、焊端宽度与真实料号对照](examples/v1.9/README.md)。

安装 NumPy，在仓库根目录运行以下命令，打开 `runs/compare/index.html` 即可切换装配和网格。

```sh
python scripts/pi_dashboard.py examples/v1.9 runs/compare
```

打样仍用独立焊盘的手焊板。已有 V1.7 π 型板可直接复用。[原生 0603 工程](references/rf-protection.md)用于检查原理图同步、短路臂回流和生产图层。

## 先确认哪些器件可以调整

以 WS63 和 ESP32-C3 为例，工具会根据操作者从原理图核实的配置，检查芯片引脚、滤波器、天线端匹配位和净空。用以下命令生成两个[射频检查案例](references/rf-protection.md)和一份[合成复测报告](references/session.md)。

```sh
python scripts/rf_example.py ws63 runs/ws
python scripts/rf_example.py esp32-c3 runs/esp
python scripts/bench_ledger.py runs/bench --demo
```

打开 runs/ws/review/board1.html 查看保留和可调位号，打开 runs/bench/comparison/report.html 查看直连、换件和恢复的差异。在第二条命令中换用新目录并加上 `--mode keepout`，可复现接地过孔占用净空时的停止流程。

## 如何用传输线模型初筛并联位置？

在 23 mm π 型板上，两个并联焊盘相距 4.8 mm。用相同的 0.8 pF 电容试算，靠连接器的 P1 和靠天线的 P2 在理想零线长模型中并列。加入走线长度后，两处的带内反射出现明显差异。程序会保留两个位置，输出九组线参数下的预测范围和史密斯圆图。

```sh
python scripts/tune.py examples/v1.7/pi/direct.s1p runs/line --kind simulation --plane J1 --band 2402 2480 --layout-line
```

在 runs/line/report.html 查看仿真初筛。V1.8.1 修正了 [23 × 45 mm 手焊板](references/pi.md)的底层丝印方向。用本地[采集表](assets/bench.html)导出清单，按[同板复测](references/session.md)保存直连、换件和恢复直连三种状态。另见 [DN007 四组板框与参考地对照](examples/v1.8/dn007-ablation/report.md)和[端口数据复算](examples/v1.8/README.md)。

## V1.7 同一块板，天线放在哪里？

在带走线的 23 × 45 mm 工程上，程序检查四条板边、两个馈点偏移和两种结构。16 个组合中有 4 个能放下。最初的蛇形倒 F 在标称参数下表现良好，改变材料和线宽后，带内最差 S11 升到 −9.11 dB，程序停止落图。换用短尾方案复核，最差值为 −13.02 dB，工程副本通过 DRC，原有 155 条记录全部保留。

要比较换件前后的效果，可以制作[带 π 型匹配网络的手焊板](references/pi.md)。底面预留三个 0603 位置，先在 S1 装 0 Ω，P1、P2 留空。板上馈线和连接器会改变反射，单独查看[七组装配仿真与工程对照](examples/v1.7/README.md)。

[联合搜索与复核步骤](references/optimization.md) · [底面装配图](examples/v1.7/pi/assembly.svg) · [分段扫频合并](references/measurement.md)

## V1.6 如何判断结果能否用于改板？

- **查原工程。** 沿焊盘网络核对芯片引脚、串并联位号和天线端。用原理图确认的[接口表](assets/interface-example.json)能拦截封装、网络或保护区段不一致的候选。
- **查仿真。** 先看各次直连结果是否达标，再按双向频偏余量的较小值和总效率排序。网格或边界变化使结果不稳定时，保留报告并停止自动落图。查看[边界与导体复核](examples/v1.6/solver-check/report.md)和[两款 TI 参考天线对照](examples/v1.6/golden/report.md)。
- **查副本与实板。** 对照原记录、回读和 DRC 后再生产。可生成三款 U.FL 天线测试板和一款负载板，按[测量规程](references/measurement.md)导入两次扫频，查看失配损耗和调谐建议。

[版本记录](CHANGELOG.md) · [命令行与 MCP](references/runtime.md) · [离线任务回放](eval/README.md)

## 23 mm 宽的星闪测试板选哪种天线？

测试板尺寸为 23 × 45 mm，板边预留 8 mm，端口参考阻抗为 50 Ω。目标是在 2402 至 2480 MHz 范围内，让所有采样点的反射系数 S11 都不高于 −10 dB。三种结构使用相同的板框、馈点及搜索预算，只有**蛇形倒 F** 通过全部三次仿真检查。

![星闪测试板的三种候选天线对比](examples/v1.4/selection.svg)

| 天线结构 | 常规网格 | 加密网格 | 扩大空气域 | 全带最差 S11 |
|---|---:|---:|---:|---:|
| 蛇形倒 F | −18.39 dB | −17.91 dB | −16.56 dB | **−16.56 dB** |
| 蛇形单极子 | −8.33 dB | −8.44 dB | −7.96 dB | −7.96 dB |
| 倒 F | −4.98 dB | −5.05 dB | −5.14 dB | −4.98 dB |

三次直连仿真中，蛇形倒 F 的最差 S11 为 −16.56 dB，比 −10 dB 门槛低 6.56 dB，对应约 0.097 dB 的失配损耗。整条曲线向低频和高频平移的保守余量分别为 196.8 和 212.2 MHz。三次结果相差 1.83 dB，超过新版 1 dB 的稳定性要求。该板用于比较结构和验证测量方法。

工程副本通过嘉立创 EDA 设计规则检查（DRC），回读确认原有 155 条记录全部保留。可查看 [16 次仿真记录](examples/v1.4/runs.json)、[端口数据](examples/v1.4/ports.csv)和[工程差异](examples/v1.4/diff.json)。

## 先跑三个离线案例

安装 Python 3.13，下载并解压仓库，在仓库根目录打开终端。以下案例只使用 Python 标准库，无需安装电磁仿真软件。每次运行请指定新的输出目录。

### 案例一　已经达标的天线，增加元件能改善多少？

```powershell
python scripts/tune.py examples/v1.5/79AF-01-2.4ghz.s1p runs/a --kind measurement --band 2402 2480 --plane "Published 79AF-01 input"
```

打开 `runs/a/report.html`。79AF 天线原始实测全带最差 S11 为 −12.98 dB。备选网络先串联 4.7 pF 电容，再并联 9.1 nH 电感到地。计入元件容差后，预测最差值为 −14.93 dB。失配损耗只减少 0.083 dB，程序建议**保持直连，预留位号**。

### 案例二　匹配元件没有带来改善时怎么办？

```powershell
python scripts/tune.py examples/v1.5/Dart-01-2.4ghz.s1p runs/b --kind measurement --band 2402 2480 --plane "Published Dart-01 input"
```

打开 `runs/b/report.html`。Dart 天线原始实测最差值为 −4.50 dB。当前搜索范围内没有更好的组合，程序保留直连并标明未达标。两个案例使用[独立天线的公开测量数据](examples/v1.5/)，匹配后的数值为计算预测。

### 案例三　馈点不明确时能否阻止错误分配？

```powershell
python -m unittest discover -s tests -p test_v15.py -v
```

预期测试全部通过，终端显示 `OK`。测试覆盖 π、T、L 型网络追踪、歧义分支、未确认馈点和测量频段不足等情况。未确认裸负载和源引脚时，程序停止按板上位号分配元件。

## 在嘉立创 EDA 工程副本中绘制天线

准备 Windows x64、Python 3.13 和带命令行接口的嘉立创 EDA 专业版。首次安装会创建独立环境并下载校验 openEMS。若只运行脚本，省略第一行的 `--skill` 及其路径。已有安装目录时请勿重复指定该目录。

```powershell
py -3.13 scripts/setup_windows.py --skill "$env:USERPROFILE/.codex/skills/lceda-antenna-design"
$py = Join-Path $env:LOCALAPPDATA 'CodexAntenna/py/Scripts/python.exe'
& $py scripts/doctor.py --profile eda
& $py scripts/demo_project.py runs/source
$src = 'runs/source/project/Antenna.eprj3'
& $py scripts/select_antenna.py $src runs/compared --rank legacy --draw
```

上例用 `--rank legacy` 重现原有测试板。新设计省略此参数。默认模式要求谷点频移小于 0.5% 且最差 S11 的差值小于 1 dB，未通过时返回 4，保留选型报告。

打开 `runs/compared/design.html` 查看选型、铜形变化与匹配预测。在 `placement/project` 中打开工程副本，核对新增铜形。符合条件的矩形双层板支持倒 F 和蛇形倒 F 自动绘制。需要隔离馈电的结构会先停在选型阶段。

## 检查自己的产品板

```powershell
python scripts/product.py device.epro2 runs/edges --depth 8
```

将 `device.epro2` 换成实际的 `.epro2`、`.epro` 或 `.eprj3` 文件路径。打开 `runs/edges/board1.html`，切换板边和铜层，点击冲突列表定位图元。报告还会沿焊盘网络追踪候选馈点、串并联元件及天线端口。

两份星闪产品工程均识别到 BMH63，外接馈点尚待原理图确认，因此保留原板。使用自定义网络名称时，可以用 `--feed 位号.引脚` 指定已核实的源引脚。详见[工程接入说明](references/project.md)和[实测调谐指南](references/tuning.md)。

## 在 Codex 中试用

> 用 $lceda-antenna-design 检查这块板的四条板边，标出影响天线净空的元件和走线。确认馈点后，比较三种 2.4 GHz 天线，在工程副本中绘制通过复核的方案，并输出设计报告。

更多天线模型、NFC 线圈计算和单结构优化步骤见[中文使用手册](README.zh-CN.md)。运行 `python -m unittest discover -s tests -v` 可执行全部离线测试。

## 使用许可

[Arctic2520](https://github.com/Arctic2520) 的程序和技能指令采用 [GPL-3.0-or-later](LICENSE)，原创天线几何与装配设计采用 [CERN-OHL-P-2.0](LICENSES/CERN-OHL-P-2.0.txt)，原创文档、图表及仿真记录采用 [CC-BY-4.0](LICENSES/CC-BY-4.0.txt)。[FusedStamen 的两份测量样本](examples/v1.5/README.md)保留[原 MIT 声明](examples/v1.5/LICENSE-data.txt)。

按 [REUSE.toml](REUSE.toml) 查看各文件的授权范围。用户提供的工程仍归原权利人所有。复用包内设计时请保留对应的许可与署名。外部求解器、器件库和厂商参考资料沿用各自的许可。
