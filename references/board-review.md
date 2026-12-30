# 在产品板上核对射频路径

先打开报告的“待核对”页。选择一处参考地缺口，板图会放大到缺口所在的线段。切到“引脚”，搜索 `U1.1`，可以同时看到原理图上的接线、网标和 PCB 焊盘。点击“查看同网铜形”可高亮已读取的同名网络，再点“返回当前焊盘”回到选中的引脚。图纸引脚和焊盘一致，只能证明两份文件对连接的描述相符。铜面是否连通，要再看“回流”页。

## 用自己的工程

在源码或 Skill 根目录使用同一个 Python 解释器。建议 Python 3.13，依赖为 NumPy 和 Shapely 2。检查本地文件时无须登录，也不用启动嘉立创 EDA 或求解器。

```sh
python -m pip install "numpy>=2.1,<3" "shapely>=2.0,<3"
python scripts/doctor.py --profile board
python scripts/board_review.py "D:/boards/radio/radio.eprj3" "D:/checks/radio-01"
```

先在编辑器中保存工程，确认已经重新铺铜。`.eprj3` 需要同目录的 `pcb`、`sch` 及其子目录。`.epro2` 直接传入本地归档。程序只读文件，不解压到工程目录。选择工程外的新输出目录，结束后打开 `index.html`。旧版 `.epro` 的四边预览用 [product.py](project.md)。

多板工程默认逐板输出。先在报告右上角选定 PCB，再按同一份文件的序号单独复查。

```sh
python scripts/board_review.py "D:/boards/device.epro2" "D:/checks/radio-02" --board 2 --span 16 --depth 7
```

序号从 1 起算，不能用它给原理图配对。程序按板卡、原理图和图页的标识关联文档，分别检查器件位号、实例标识、器件库、封装、端子编号及网络。原理图导线按端点、分支、引脚和网标核对。两条线只在中间相交时不直接合并。没有网标时，要求整组引脚与 PCB 连接集合相符。

## 先用已知结果试跑

这些样例由程序构造，包含图页、符号、封装、网络和铜形。适合复现算法，不用于制板。每次运行使用新目录。表中“复核”对应退出码 3，脚本仍会写出报告。

```sh
python scripts/board_review.py --demo ws63e runs/dual
python scripts/board_review.py --demo esp32-c3 --case via runs/vias
python scripts/board_review.py --demo ws63 --case reversed runs/order
python scripts/board_review.py --demo esp32-c3 --case split runs/split
python scripts/board_review.py --demo bmh63 runs/module
```

| 目录 | 在页面里怎么查 | 可复核的结果 |
|---|---|---|
| `dual` | 在“引脚”搜索 `U1.40`，再看“射频路径” | 18 个已接线引脚一致。1 脚通向 ANT1，40 脚通向 ANT2。两条通路各自检查回流 |
| `vias` | 在“回流”依次点击换层孔 | 两个信号孔分别列出附近的回流孔，检查内层 15 和 16 |
| `order` | 查看共网电容顺序 | 两份图纸网络相同，但 C2、C3 的实际位置与滤波、匹配的划分冲突。复核，保留全部器件 |
| `split` | 在“回流”点击参考地缺口 | 16 个已接线引脚一致，RF-3 下方内层 15 的参考地仍有一处缺口。复核 |
| `module` | 查看器件类型 | BMH63 识别为模组。外接端口未确认，复核，不给出可调位号 |

要单独检查输入文件，也可以生成合成工程记录，再用文件入口检查。

```sh
python scripts/board_example.py ws63 runs/raw --folder
python scripts/board_review.py runs/raw/radio.eprj3 runs/check
```

省略 `--folder` 生成 `radio.epro2`。`--case` 还可以选 `gap`（同名走线断开）、`slot`（穿槽）、`overlap`（异网铜形相交）、`keepout`（内层占用）、`no-return`（接地中断）、`floating-chip`（芯片缺少接地）、`no-stitch`（换层缺回流孔）、`unfilled`（只有铺铜轮廓）、`swap`（错接）、`label`（网标冲突）、`shunts`（共网电容归属不明）和 `missing-sheet`（缺图页）。

## 认清芯片和端口

[适配表](../assets/rf/ports.json)记录具体型号和封装引脚数。[器件规则](../assets/rf/rules.json)记录通信端口、手册版本和依据。新增型号时同步补充封装、专用端口和一组可通过、一组应停止的工程记录。

| 型号 | 封装 | 通信 | 还要核对什么 |
|---|---|---|---|
| WS63V100 | QFN40 | 1 脚 RFIO | 40 脚接地 |
| WS63EV100 | QFN40 | 1 脚 RFIO | 40 脚 RFI 为雷达接收端，单独追踪 |
| ESP32-C3、ESP32-C3FH4、ESP32-C3FN4 | QFN32 | 1 脚 LNA_IN | 芯片名、符号引脚功能与实际焊盘编号一致 |

引脚依据见[海思封装和引脚](https://docs.hisilicon.com/projects/fbb_ws63/master/hardware-guide/hardware-user-guide/package-and-pins.html)与[乐鑫 ESP32-C3 系列数据手册](https://documentation.espressif.com/esp32-c3_datasheet_en.pdf#page=15)。BMH63、ESP32-C3-WROOM 和 ESP32-C3-MINI 等模组单独识别。即使板上有名为 ANT 的网络，也需要模组对应版本的外接口证据。

从通信端口沿每段网络查找串联元件、并联到地的器件和 ANT 或 AE 端子。若芯片侧与天线侧各有一组 π 网络，两个并联电容可能同网。只有拓扑、封装和中间走线的实际接触顺序都能区分两侧时，才列出天线侧候选。正常样例中依次经过 L1、C2、C3、L2。保留 C1、L1、C2，单列 C3、L2、C4 供人工核对。雷达支路保留。板上存在未解决的问题时，清空该板候选。

## 读懂净空和回流

板图坐标单位为 mm，X 向右，Y 向下。原理图使用自己的图页坐标。对含凹角、圆角和内槽的单一外框，在各段直边向板内放置矩形。逐层检查走线、焊盘、器件包围范围、铺铜、过孔和禁布区。圆弧参与边界裁剪，不沿弧面布置。窗口只是几何空间，仍须检查天线形状、外壳、邻近金属和馈点方向。

| 参数 | 默认值，mm | 作用 |
|---|---:|---|
| `--span` | 14 | 沿板边的长度 |
| `--depth` | 8 | 向板内的深度 |
| `--edge-margin` | 0.15 | 净空与已知障碍之间预留的距离 |
| `--return-margin` | 0.10 | 检查馈线两侧各多宽的参考地 |
| `--launch` | 0.4 | 对信号过孔的避空单独处理，在常规覆盖检查中排除该半径 |
| `--stitch` | 1.5 | 搜索回流孔的中心距上限 |

这些默认值用于样例。请按实际的叠层和设计约束调整。连通检查按层扣除孔和板内开槽，再检查同网铜形接触与金属化通孔。芯片地、匹配支路地和天线地需要有可验证的连接。外层走线检查相邻铜层的实际连续地铜。信号换层时，附近地孔还需接触两侧参考铜，并有连续的回流通道。若没有合格地孔，报告会尽量标出同一地网络最近的已连通孔、两孔中心距和排除原因。未填充的铺铜轮廓、无效填充预览、无明确相邻参考层的内层馈线都不能证明回流连续。这里不计算阻抗、损耗、辐射效率或装机性能。

## 输出与返回值

| 文件 | 检查内容 |
|---|---|
| `index.html` | 本地交互报告。可切换 PCB、筛选引脚、选择铜层、缩放定位并打印 |
| `review.json` | `antenna-board-review/1`。含输入快照摘要、检查参数、逐板结论、图元、引脚与缺口坐标 |
| `pins.csv` | 每行对应一枚引脚，列出原理图页、引脚名、网标、焊盘、结果和复核原因 |
| `status.json` | 退出码、来源摘要和前三份文件各自的 SHA-256 |

`reference` 内的 `signal_passed` 记录信号连通检查，`return_passed` 单列回流检查，`order_status` 记录共网焊盘顺序。走线不完整且没有独立回流故障证据时，`return_passed` 为 `null`，表示无法判断整段。顺序冲突时可对照 `matching_order.expected` 与 `contacts` 的实际顺序。

退出码 0 表示所选板完成本次几何与连接检查，3 表示报告中有待核对项，2 表示本次未生成报告。输入快照包含相对文件名、大小和内容摘要。程序会在分析完成和报告落盘前核对输入，已有目录不会覆盖。报告可能包含项目名称、板图和网名，分享前先核对内容。

MCP 的 `rf_review` 使用工作区相对路径。例如 `{"file":"board/radio.eprj3","board":1,"span":14,"depth":8}`。省略 `profile` 时返回精简的只读结果，包含端口角色、受保护位号、候选位号、净空边、参考地检查和原因计数。不通过模型转发完整板图、原始标题和网络。传入 `profile` 时沿用[已有配置检查](rf-protection.md)或[公开 KiCad 文件对](ws63-reference.md)。

本流程始终返回 `draw_allowed=false` 和 `editable=[]`。状态通过仅限本次检查。修改板卡、审核工艺规则或确认射频性能时，需要单独的授权和相应证据。
