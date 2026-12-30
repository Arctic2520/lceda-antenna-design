# 从芯片射频口到天线端

在一张板上，靠近芯片的输出滤波器和靠近天线的匹配网络可能共用一段馈线。只看网名，两个接地电容很难区分。先用经过核对的原理图确定哪些元件必须保留，再把天线端的元件交给匹配计算。

对照公开板复查时，参见 [WS63E 原理图与 PCB 交叉核对](ws63-reference.md)。报告分别列出通信与雷达接收路径、焊盘、铜形和接地孔。

已有本地 `.eprj3` 和原理图目录，或带图页的 `.epro2` 时，先做[原理图与 PCB 交叉核对](board-review.md)。图上可查看共网并联电容的实际接触顺序。候选位号还需按芯片厂商电路确认用途。

## 芯片和适用范围

| 芯片 | 接口依据 | 要保留的部分 |
|---|---|---|
| WS63V100、WS63EV100，QFN40 | [海思管脚表](https://docs.hisilicon.com/projects/fbb_ws63/master/hardware-guide/hardware-user-guide/package-and-pins.html)的 1 脚 RFIO 用于无线收发。40 脚在 WS63E 上是雷达接收端 | 按[原理图建议](https://docs.hisilicon.com/projects/fbb_ws63/master/hardware-guide/hardware-user-guide/schematic-design.html)和[布局建议](https://docs.hisilicon.com/projects/fbb_ws63/master/hardware-guide/hardware-user-guide/pcb-design.html)核实近芯片 π 型 LC 滤波器、接地路径与铜层避让 |
| ESP32-C3，QFN32 | [乐鑫数据手册](https://documentation.espressif.com/esp32-c3_datasheet_en.pdf)中的 1 脚 LNA_IN | 依照[原理图检查表](https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32c3/schematic-checklist.html)及[布局指南](https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32c3/pcb-layout-design.html)，保留芯片侧 0201 CLC 网络和短截线 |

[规则表](../assets/rf/rules.json)保存资料来源和核对版本。这里的两个电路示例是自建的测试数据。仅适用于能明确区分芯片侧 CLC 和天线侧 π 网络的单端路径。模组、差分接口、独立射频前端和其他封装需要另行核对。资料中的接地、阻抗和短截线要求仍需结合实际层叠验证。

## 先复现正常与停止两条路径

```sh
python scripts/rf_example.py ws63 runs/ws
python scripts/rf_example.py esp32-c3 runs/esp --mode keepout
python scripts/rf_example.py ws63 runs/tie --mode tie
```

查看各目录的 review/board1.html 与 board1.json。合成工程只演示解析，不用于生产。第二条命令应以 3 退出，报告指出净空内的 gnd-via。用 branch 测试多出一条支路，用 collapsed 测试馈网与地合并，用 disconnected 测试馈线偏离天线焊盘。gap 和 filter-gap 分别模拟匹配区至天线及滤波区至匹配区的断线。报告中的射频区域显示三段信号线和相关元件，切换板边可复核其他占用。用户工程的 product.py 返回成功表示检查已经执行，还要查看 interface_check.ok 和 editable。

## 核对真实工程

复制 [WS63](../assets/rf/ws63-example.json) 或 [ESP32-C3](../assets/rf/esp32-c3-example.json) 示例为 reviewed.json，按当前板次填写。将所有位号、网络和封装替换为实际值，保留原理图版本。型号和封装按库中的完整名称精确核对。

```sh
python scripts/product.py board.epro2 runs/review --profile reviewed.json
```

1. source 是芯片位号和引脚。nets 依次填写芯片输出、芯片侧滤波器之后、天线侧串联位置之后的三条网络。ground 是实际回流网。
2. protected 按并、串、并顺序列出近芯片 CLC，positions 列出天线侧三个位号。对应的封装数组要逐项匹配。同一网的两个接地电容若封装相同，先回到原理图和版图核实，程序暂停分配。
3. keepout_mm 为从板框左上角向右、向下量取的左、上、右、下坐标。按板上实际天线区填写，不能沿用示例尺寸。终端的焊盘包围框中心须位于该区域内。allowed_trace_ids 只填允许穿越这一区域的顶层天线馈线图元 ID。除已核对的馈线和天线端点，净空中出现铜形、器件或过孔时停止。
4. two_pin_antenna 需要独立的信号脚和回流脚。net_tie 还要有独立天线端点、NT 位号、经核对的 Net Tie / NT-2 器件和与 schematic_revision 一致的 tie_review。此项仅核对记录。实际铜形短接与铺铜隔离、天线辐射臂连续性及原理图同步需要在副本回读。
5. 检查通过后，tune.py 只能使用天线端三个位置。实测分配需提供 bare_load 清单、实际去嵌记录、源引脚和一致的 project_sha256。SMA 或 J1 端曲线仅用于整板比较。参见[测量流程](session.md)。

三段信号网分别检查芯片到滤波电感、滤波电感到天线侧串联器件、串联器件到天线。线段须在顶层显式相接，平面顶点要落在对应信号焊盘内。程序对带脚号的顶层实心矩形和椭圆焊盘使用内切圆，检查端点并筛查异网走线或焊盘接触。signal_routes 列出每段的网络、引脚和图元 ID。遇到跨层、断点、环路、未核明的短截线或缺少焊盘数据时停止。地回流、实际铜形和间距仍需查看铺铜后 DRC。

工具按每份 .epcb2 自带的封装库解析引脚。底层封装先镜像局部 Y 坐标，再按器件角度旋转。缺少引脚几何或同一库内存在冲突时，改用附带完整封装的工程归档复核。平面包围框检查不能替代 DRC 或电磁求解。

## 在独立工程里验证原生 0603 器件

### 先检查封装和方向

```sh
python scripts/native_probe.py runs/native --system-library
```

命令会通过嘉立创专业版访问系统库，创建独立试验工程，保存并重新打开。系统库匹配到 [C21189](https://jlcpcb.com/partdetail/C21189) 和 [C77029](https://jlcpcb.com/partdetail/MurataElectronics-GRM1885C1H1R5BA01D/C77029) 后，在底面试放一只电阻和两只电容。核对封装、坐标、角度、位号和加入 BOM 的标志。R1 对应 S1，C1、C2 对应 P1、P2。该试验不连线，也不生成生产文件，详见[本地回读结果](../examples/v1.8/native-readback.json)。

### 复核原理图更新、铺铜和生产图层

下面的试验使用嘉立创 EDA 专业版 4.1.128、系统库和 Shapely 2。它只创建独立工程。选择空的输出路径，在工程目录外运行检查。输出路径已经存在时程序退出。

```sh
python scripts/doctor.py --profile native
python scripts/native_fixture.py runs/native-pi --system-library
python scripts/fixture_copper.py runs/native-pi/checks/review-only.zip --native
```

打开 `verified.json` 中的 `project` 所指工程。原理图给出了装配顺序，`checks/schematic.png` 是同一页的导出图。R1 跨接 RF 与 ANT_FEED，初装 0 Ω。C1、C2 是两处预留位。库中显示的 1.5 pF 只给符号和封装定型，BOM 应仅包含 R1。

| 位置 | 原生位号 | 引脚 1 | 引脚 2 | 底面中心 mm | 旋转 |
|---|---|---|---|---|---|
| S1 | R1 | RF | ANT_FEED | 7.5，11.9 | 90° |
| P1 | C1 | GND | RF | 8.2，14.3 | 180° |
| P2 | C2 | GND | ANT_FEED | 8.2，9.5 | 180° |

坐标以顶视图左上角为原点，向下为正。坐标表中的 Y 轴方向相反。J1 使用独立手焊焊盘。

1. 通过 `pcb_PrimitiveComponent.create` 放好三颗器件，逐脚核对供应商编码、封装、坐标、方向和网络。重开后再次从原理图导入，检查器件及封装标识和六条 PAD_NET 记录。
2. 顶层短路臂使用一处[桥接铜](https://prodocs.lceda.cn/cn/pcb/place-fill-region/)连接 ANT_FEED 和 GND。程序先检查这段铜两端的预期接触，再关闭自己的工程，在指定矩形上写入桥接网络。它也在关闭后调整三处位号和新建文字的缺省显示字段。任一多余短接、位置不符或格式检查失败都会终止流程。
3. 重建两层铺铜，核对原理图和 PCB 的 DRC，以及 BOM、坐标表、钻孔、阻焊、焊膏和底面丝印。底面图层由 Gerber 重新解析。三个位号需形成三个独立的文字行。
4. 检查裸板 J1 信号到地断开、天线端经短路臂回到地。再在内存里切去一小段短路臂，确认 P2 两端随之分开。另在故障副本加一条跨接 C2 的走线，要求 DRC 指出与这条走线相关的焊盘接触。

[检查记录](../examples/v1.9/native/verified.json)中的 `orderable: false` 有实际原因。C1、C2 没有加入 BOM，但两处仍出现在坐标文件和钢网中。三处间隙依次为 0.55、0.60、0.55 mm，和[手焊板](pi.md)的 0.80 mm 不同。不要把这份生产图层直接用于代贴或套用手焊板四端口结果。

遇到未核实的桥接网络时，通用产品板检查会返回 `review_copper_bridge`，保留只读报告。这个专用试验的检查结果仅对应这一块板。

### 查看两种焊端的间隙

生成[手焊板](pi.md)和上面的原生器件工程后，可以在本地比较两份 Gerber。

```sh
python scripts/fixture_compare.py runs/pi/geometry-only.zip runs/native-pi runs/terminals.html
```

在 `terminals.html` 中切换底层铜箔、阻焊开窗和钢网开口。图中均为底视图，天线端在上。程序将两焊盘中心连线两侧各取 0.40 mm，在该范围内量两侧图形的最近距离。走线的圆头会缩小铜间隙。R1 钢网开口有缺口，只看中心线会高估间隙。

| 板型与位置 | 铜间隙 mm | 阻焊开窗间距 mm | 钢网开口间距 mm |
|---|---:|---:|---:|
| 手焊版三处 | 0.800 | 0.698 | 0.800 |
| 原生 C1、C2 | 0.550 | 0.498 | 0.600 |
| 原生 R1 | 0.600 | 0.599 | 0.690 |

数值来自本次导出的图形，未计加工公差。检查程序核对原生工程中原理图和 PCB 的摘要，并重新检查 [坐标文件](https://prodocs.lceda.cn/cn/api/reference/pro-api.pcb_manufacturedata.getpickandplacefile.html)、BOM 和 [Gerber](https://prodocs.lceda.cn/cn/api/reference/pro-api.pcb_manufacturedata.getgerberfile.html)。输入文件保持原样。页面本身不含可下单的制板包。
