# 从芯片射频口到天线端

在一张板上，靠近芯片的输出滤波器和靠近天线的匹配网络可能共用一段馈线。只看网名，两个接地电容很难区分。先用经过核对的原理图确定哪些元件必须保留，再把天线端的元件交给匹配计算。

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

部分目录工程的 PCB 文档没有库中封装详情，遇到 incomplete_geometry 应使用带完整封装与器件信息的归档复核。平面包围框检查不能替代 DRC 或电磁求解。

## 单独验证 0603 原生器件

```sh
python scripts/native_probe.py runs/native --system-library
```

命令会通过嘉立创专业版访问系统库，创建独立试验工程，保存并重新打开。系统库匹配到 [C21189](https://jlcpcb.com/partdetail/C21189) 和 [C77029](https://jlcpcb.com/partdetail/MurataElectronics-GRM1885C1H1R5BA01D/C77029) 后，在底面试放一只电阻和两只电容。核对封装、坐标、角度、位号和加入 BOM 的标志。R1 对应 S1，C1、C2 对应 P1、P2。该试验不连线，也不生成生产文件，详见[本地回读结果](../examples/v1.8/native-readback.json)。
