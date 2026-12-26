# WS63E 原理图与 PCB 交叉核对

先看 1 脚 RFIO 上的通信天线。40 脚 RFI 属于雷达接收，两条路径各有一组近芯片滤波器。元件排成 π 形也要先核对用途。此处两组元件都保留，天线侧没有独立可调位号。

## 复跑公开板

从 [CC 发布的 WS63E 四层开发板](https://p.eda.cn/d-1452172949254569984) 获取 KiCad 工程附件，在本地保存为 `ws63e.zip`。工程由原作者按 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) 发布。这里保留[文件摘要与版本信息](../assets/rf/ws63e-reference.json)，报告会注明来源和改绘部分的许可。

```sh
python scripts/doctor.py --profile ws63
python scripts/ws63_board.py ws63e.zip runs/ws63-archive
python scripts/ws63_board.py SW63E.kicad_pcb runs/ws63-pair --schematic SW63E.kicad_sch
```

选择 ZIP 或解压后的原理图和 PCB。几何检查需要 Shapely 2。命令只读取本地文件，在新目录写入 `review.json` 和 `index.html`。原作者文件中的芯片符号写作 SW63E，仅在两份输入摘要均匹配时接受这一别名。改版后需重新核实型号、封装与原理图。通过 MCP 检查时，把同一工作目录下的 PCB 相对路径传给 `rf_review.file`，原理图相对路径传给 `profile`。

| 信号 | 芯片端 | 近芯片滤波器 | 天线输入 |
| --- | --- | --- | --- |
| 通信 RFIO | U1.1 | C30、L5、C29 | RFIO.1 |
| 雷达接收 RFI | U1.40 | C31、L6、C32 | RFI.1 |

两组滤波器的标称值均为 1 pF、3.3 nH、1 pF。天线型号为 BW2.4MNX5020。此表只记录这块板，不能直接套用到其他产品。引脚和滤波用途见[海思硬件指南](https://docs.hisilicon.com/projects/fbb_ws63/master/hardware-guide/hardware-user-guide/schematic-design.html)。

## 如何读报告

- 页面可以分别显示两条路径。每段先由原理图的引脚、导线、节点与标签恢复，再与 PCB 的位号、器件标识、封装、装配、引脚集合核对。对信号焊盘、直线、圆弧和实心多边形做顶层连通检查。缺支路、多支路、断铜或找不到接地回路时，检查停止。
- 每个接地电容列出同一片地铜内最近的 L3 接地通孔和中心距离。L2 铜与 L3 地的比例按文件中保存的铺铜投影计算，未重新铺铜。距离不代表电流路径长度，投影不代表阻抗。程序只覆盖单页原理图、具名网络和支持的四层板顶层射频铜。还需用原设计工具复核全部焊盘、间距和 DRC。
- 公开资料给出 0.8 mm 的 JLC04081H-7628。转换后的 PCB 写为 1.6 mm，缺少介质层叠。两只天线的 2 脚在两份文件中均未接网，需查器件图纸。原始附件中的 DRC 记录有 18 项错误。仅在报告摘要匹配时读取这份记录，用文件对运行时该字段为空。
- `paths_verified=true` 表示两条路径在上述范围内核对成功。MCP 中 `ok=false`、`editable=[]`，不会执行调谐、仿真或落图。CLI 以 0 表示完成检查。输入不匹配时以 2 停止。

## 核对嘉立创工程

用 [product.py](../scripts/product.py) 检查 `.epro2` 或 `.eprj3`。先看 `ws63_ports` 中的型号、封装、引脚和原因，再按[射频保护指南](rf-protection.md)提供确认过的网络。WS63V100、WS63EV100 的 QFN40 封装只把 1 脚列为待核对源。BMH63 模组保持只读。其他芯片名为 RF_IN 的引脚不参与星闪选型。

本地设置 `ANTENNA_WS63_ARCHIVE` 指向上述 ZIP 后，运行 `python -m unittest discover -s tests -p test_ws63_20.py` 可以复测原始板和故障副本。测试只在内存中移除圆弧、改变引脚或去掉过孔，保留原件。
