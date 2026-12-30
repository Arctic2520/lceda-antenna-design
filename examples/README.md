# 天线设计案例

命令均在仓库或已安装的 Skill 根目录运行，每次请用新目录。只用 Python 标准库时，先看下方两次射频检查。

## 板上有两个射频口时

安装 NumPy 和 Shapely 2 后运行 `python scripts/board_review.py --demo ws63e runs/dual`。选择 `U1.1` 和 `U1.40`，分别核对 ANT1 与 ANT2。在 `python scripts/board_review.py --demo ws63 --case reversed runs/order` 中，C2 和 C3 共用同一网络，但位置调换，报告要求人工复核。查看[合成工程和异常对照](../references/board-review.md)可切换为参考地缺口、换层或模组案例。

## 复核同一块板的三种状态

在 [RevB 离线页](../assets/sweep.html)点“看合成示例”，或运行 `python scripts/bench_report.py runs/bench --demo`。打开 `runs/bench/index.html`，切换曲线编号查看带内最差点。[导出的摘要图](v2.0/bench-demo.svg)来自同一份合成记录。换成自己的文件前先看[测量和归档步骤](../references/decision.md)。

## 在同一份报告中查看选型和回退

安装 NumPy 后运行 `python scripts/review_examples.py runs/demo`，打开 `runs/demo/index.html`。查看 [23 mm 走线板](v2.0/README.md)的四边图元、6 个候选和 34 组工况。点开 c03，观察带内最差 S11 达标时，数值变化为什么仍能阻止绘制。两份合成故障分别显示多出的支路和落入净空的接地过孔。底层馈线的 [π 型手焊板](v1.9/README.md)另按 J1 参考面复算。

## 先运行两次射频检查

以下两块板由脚本合成，用于验证识别和停止条件。只需要 Python 3.13 标准库。用同一个 WS63 配置，第二次在净空内加入一个接地过孔。

```sh
python scripts/rf_example.py ws63 runs/clear
python scripts/rf_example.py ws63 runs/blocked --mode keepout
```

分别打开 `runs/clear/review/board1.html` 和 `runs/blocked/review/board1.html`。第一组识别出可调的 C3、L2、C4。第二组返回代码 3，报告中可定位 `gnd-via`。将型号换成 `esp32-c3` 可检查另一套配置。[原理图与馈点核对方法](../references/rf-protection.md)

## 比较 RevB 器件模型和同板记录

在含 `SKILL.md` 的目录运行以下三条命令。前两条需要 Python 3.13 和 NumPy，第三条只用标准库。

```sh
python scripts/pi_catalog.py runs/nominal
python scripts/pi_sensitivity.py runs/sensitivity
python scripts/bench_ledger.py runs/bench --demo
```

| 打开的文件 | 预期结果 |
|---|---|
| `runs/nominal/index.html` | 26 款模型中 12 款通过标称筛选。1.0 pF 的带内最差 S11 为 −18.392 dB |
| `runs/sensitivity/index.html` | 容量扰动 ±0.1 pF 后有 9 款入围。1.0 pF 型号在区间内部出现 1.024 dB 的网格差异 |
| `runs/bench/comparison/report.html` | 六次合成扫频分成直连、换件、恢复三组。命令行输出 `synthetic improved`，报告标明合成数据 |

前两项使用随包的模型计算记录。[原始器件复算](../references/sensitivity.md)另需本地 S2P 文件。最后一项演示如何判断重复性与漂移，实板扫频请按[同板流程](../references/session.md)另建目录。

## 找到对应的设计记录

| 要回答的问题 | 打开记录 | 读图或判断依据 |
|---|---|---|
| 哪个候选能在走线板上落图？ | [选型图](v2.0/selection/overview.svg) · [复算与回读](v2.0/README.md) | 比较带内最差值、数值稳定性与拟改铜形 |
| 哪些元件要保留？ | [WS63E 原理图与 PCB](../references/ws63-reference.md) | 对照射频引脚与实际铜形，区分通信和雷达接收 |
| 16 mm 宽的板能放下这些候选吗？ | [16 mm](v1.1/16mm/screening.md) · [23 mm](v1.1/23mm/screening.md) · [40 mm](v1.1/40mm/screening.md) | 先排除铜形越界的组合，再看[扫频结果](v1.1/23mm/compare.csv) |
| 如何在固定板宽下搜索铜形？ | [搜索报告](v1.2/report.md) · [阻抗记录](v1.2/impedance.csv) | 核对搜索、独立复核和理想匹配预测 |
| 已有走线会被改动吗？ | [新增](v1.3/routed/report.md) · [替换](v1.3/replace/report.md) · [冲突](v1.3/blocked.json) | 对照原始记录、铜形差异与停止条件 |
| 三种结构在同一块板上差多少？ | [对比图](v1.4/selection.svg) · [端口记录](v1.4/ports.csv) | 历史复现的最差 S11 极差为 1.83 dB，超过当前 1 dB 的稳定性要求 |
| 换件值得吗？ | [79AF 与 Dart 公开实测](v1.5/README.md) · [调谐方法](../references/tuning.md) | 原始扫频来自公开样本，匹配结果为预测 |
| 仿真结论对设置敏感吗？ | [网格与边界](v1.6/solver-check/report.md) · [参考结构](v1.6/golden/report.md) | 分开看终止条件、谷点偏差和带内最差 S11 |
| 板边和馈点偏移怎么选？ | [首轮选型](v1.7/joint/ranking.json) · [短尾复核](v1.7/short/ranking.json) · [对照说明](v1.7/README.md) | 两组采用同一份有走线的工程，配置不同。手焊板另有馈电结构 |
| 两个 0.8 pF 旁路位置能互换吗？ | [手焊板](../references/pi.md) · [位置初筛](../references/session.md) | 无损传输线模型只做初筛，保留并列位号 |
| 参考设计换板框后，谷点移了多少？ | [DN007 四组对照](v1.8/dn007-ablation/report.md) · [网格复核](v1.8/README.md) | 两组双层板的谷点相差 404.96 MHz。板宽、板长与参考地同时变化 |
| 如何复算 π 型板的四种装配？ | [三档网格](v1.9/README.md) · [四端口流程](../references/four-port.md) | 用 NumPy 复算保存的结果，区分独立全波与电路重建 |
| 如何核对原生 0603 的装配图层？ | [原生器件回读](v1.9/native/verified.json) · [元件试验](../references/rf-protection.md) | 核实预留件、桥接铜与焊膏开口，手焊板另行打样 |
| 线圈计算需要哪些输入？ | [NFC 数据](v1.1/nfc.csv) · [导体参数](../references/nfc.md) | 电感与谐振用于初选，读距需要实物验证 |

## 同板换件怎么记录？

运行下列命令生成六次合成扫频。打开 `runs/bench/comparison/report.html`，比较直连、换件和恢复直连三组结果。

```sh
python scripts/bench_ledger.py runs/bench --demo
```

测自己的板时，将[采集表](../assets/bench.html)下载到本机后打开。每次扫频保留原始复数 S1P、装配状态和校准面。[实测记录规范](../references/session.md) · [命令索引](../scripts/README.md)
