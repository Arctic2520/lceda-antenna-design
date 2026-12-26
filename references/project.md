# 在已有嘉立创工程中设计天线

如果工程已经画好板框和参考地，先检查哪条板边留出了空间。V1.3 读取本地工程文件，确认尺寸后用 openEMS 计算候选，再把选中的天线写入副本。原工程无需在编辑器中打开。先保存已有修改，运行期间请勿改动源目录。

## 哪些板可以使用

本地目录工程的验证基线为嘉立创 EDA 专业版 4.1.128。目录中有一个 `.eprj3` 工程描述文件和一份 `pcb/*.epcb2` 文档。输出目录放在源工程目录之外。程序复制整个工程目录，建议每个项目单独存放，避免带上无关文件。

| 检查项 | 本版支持范围 |
|---|---|
| 板框 | 单个矩形板框，无圆角、拼板或开槽。支持坐标偏移 |
| 参考地 | 顶层名为 GND 的实心矩形填充，三边等距，第四边留出较大的天线区 |
| 原有导体 | 顶层和底层矩形填充、水平或垂直直线、单层圆焊盘。圆焊盘和走线圆头按外接矩形近似 |
| 天线 | 顶层倒 F 或蛇形倒 F，短路臂与参考地直流相通，采用理想集总端口 |
| 不支持的情况 | 器件实例、内层铜、过孔、覆铜区、复杂多边形、斜线和未识别记录等会阻止自动写入 |

识别出的净空是从整条板边到参考地的条带。程序检查两层铜，要求其他铜形与这条带之间保留至少 0.5 mm 缓冲。这个距离是软件筛选条件，不能代替射频设计或生产工艺要求。程序还不会在复杂板上寻找局部空隙。检查结果中 `complete` 为 false 时，只能参考已识别的图元，不能据此认定其余位置为空。

## 四边的图元和空带

用 `python scripts/product.py path/board.eprj3 runs/edges --depth 8` 生成每块 PCB 的 JSON 和交互板图。MCP 的 `inspect(file, depth_mm=8)` 返回相同的四边记录。

`edges` 按上、右、下、左分组。每项给出图元编号、图层、网络、相对板框的包围框和命中原因。一个图元可以进入多条边。旧字段 `conflicts` 仅列上边。遇到多板工程有一块缺少完整板框，查看该块的 `inspection_error`，此时 `edges` 为空值，其他板单独列出。

对受支持的本地工程，`geometry_check.complete` 为真时可查看四边的 `strip_mm` 与最近铜形。图元初筛不包含参考地适配或射频达标判断。未解析项见 `unresolved_items`，实际可用位置以联合选型的几何预检为准。

## 先看板框和净空

以下命令在仓库根目录运行。需要 Python 3.13、射频仿真环境，以及嘉立创 EDA 专业版命令行工具。安装方法见[环境说明](runtime.md)。只读识别和几何预检可以使用普通 Python。

```powershell
$py = Join-Path $env:LOCALAPPDATA 'CodexAntenna/py/Scripts/python.exe'
& $py scripts/doctor.py --profile rf
& $py scripts/doctor.py --profile eda
& $py scripts/demo_project.py runs/routed-source
$src = 'runs/routed-source/project/Antenna.eprj3'
& $py scripts/project.py $src --inspect
& $py scripts/project.py $src runs/plan --plan-only
```

第三行之后的示例创建一块带底层测试线的板。已有工程可以跳过创建步骤，直接将 `$src` 设为工程文件路径。`--inspect` 输出板框、原点、四边空白距离、最近图元标识和阻挡原因。`--plan-only` 不启动求解器，在新目录写出工程检查结果和拟用参数。必要时可用 `--edge top`、`right`、`bottom` 或 `left` 指定预留边。指定方向也必须满足参考地和净空要求。

## 新增天线

默认配置 [project_sle.json](../assets/project_sle.json) 适合本例。它假设板厚 1 mm、相对介电常数 4.3、损耗角正切 0.018、端口 50 Ω，目标频段为 2402 至 2480 MHz。板框、参考地和预留边由程序读取，材料和端口参数来自配置。换板时用 `--config` 指向调整后的配置文件。

```powershell
& $py scripts/project.py $src runs/added --config assets/project_sle.json
```

程序先按原板坐标提取铜形，再将选中的板边转至仿真坐标的上方。初筛后，程序加密网格并扩大空气域复核。只有直连天线在三种设置下全部过线才会写入工程副本。理想匹配网络的计算结果不参与这个判断。

打开 `runs/added/changes.svg` 对照改动。正式副本位于 `runs/added/project`，保留完整目录再打开其中的工程文件。不要同时打开原板和副本，二者保留相同的工程及 PCB 标识。Windows 上若编辑器尚未释放验证目录，可能同时保留 `unverified`。该目录用于排查问题，不作为交付物。

## 替换已知天线

如果原板已有天线，默认新增模式会把它视为占用。只有明确要求替换时才使用 `--replace-known`。程序按起始配置重建旧天线，核对每块顶层铜形、网络、测试端子和锁定状态。任何一项不符都会停止。不会按矩形范围清空其他导体。

下面用旧版 23 mm 案例重建起点。扫参后指定尾线 8 mm 对应的 case01，保持原有馈点与线宽。

```powershell
& $py scripts/antenna.py assets/sle_23mm.json runs/old-sim
& $py scripts/draw.py runs/old-sim/case01 runs/old-board
$old = 'runs/old-board/project/Antenna.eprj3'
& $py scripts/project.py $old runs/replaced --replace-known
```

本例把原来的 8 块天线铜形换成 12 块，原地铜和两个测试端子保留。若已有完整的本版优化目录，可加 `--reuse` 指向该目录。程序对照提取参数、求解终止记录和文件校验值，重新回放选择过程。缺少原始算例或已有走线变化时不能复用。

## 验证阻挡和文件差异

以下命令把底层测试线移进上方预留区。工程本身可以通过设计规则检查，但天线区已经被占用。

```powershell
& $py scripts/demo_project.py runs/crossing --blocked
& $py scripts/project.py runs/crossing/project/Antenna.eprj3 runs/conflict --plan-only
$LASTEXITCODE
```

预期退出码为 2，检查目录内的 `blocked.json` 和 `inspection.json`。顶边到最近铜形只有 3.5 mm，不会求解或生成副本。

成功时，`report.md` 说明选边、仿真与改动数量，`diff.json` 记录新增和移除的标识及原工程前后校验值，`readback.json` 保存编辑器重新读取的板框、走线、铜面、焊盘和设计规则检查结果。程序仅允许目标 PCB 文档发生预期变化。原始全波求解数据保存在 `simulation`，指定复用目录时留在原目录。

退出码 0 表示所选操作完成，预检成功不代表已绘图。退出码 3 表示直连复核未达标。退出码 2 表示输入、求解或工程检查失败。样板上的两个端子用于天线测试，尚未连接芯片射频网络。实际产品仍需确认馈电、隔直、地回流、外壳和电池影响。

## 工程版本与副本

产品板归档可只读筛查。目录工程改板使用嘉立创 EDA 专业版命令行完成格式验证、打开、保存和回读，几何提取与原记录对照使用本地解析。同属 4.1.x 的其他数字补丁版本需通过记录结构检查，并在检查结果中提示 unverified_minor_version。先在测试副本核对回读和 DRC。跨版本系列、未知图元或缺字段时停止自动改板。用 `product.py SOURCE NEW_DIR --profile reviewed.json` 对照原理图整理的单端接口表，核对结果见 boardN.json 中的 interface_check。核对失败时仅保留诊断信息。

单结构 project.py 也检查数值稳定性。若结果不稳定，返回 4，保留 verification.json 并停止绘制。仅在复现历史测试板时可显式加入 `--legacy-replay` 使用原来的直连门限。
