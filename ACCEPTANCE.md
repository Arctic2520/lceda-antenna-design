# PCB 天线设计目标验收表

作者 [Arctic2520](https://github.com/Arctic2520) · [返回使用说明](README.md)

下表列出各版本的测试条件、预期结果和复现步骤。变更见[提交历史](https://github.com/Arctic2520/lceda-antenna-design/commits/main/)。

## V2.1 P0 产品板检查

用[产品板检查步骤](references/board-review.md)安装依赖并生成报告。先看 `status.json` 的退出码，再打开 `index.html` 定位。下表按可复现的合成记录验收软件行为。真实裸芯片板、网分测量和模型调用分别保留各自的证据。

| 检查目标 | 输入或条件 | 可核对的结果 |
|---|---|---|
| 原理图和 PCB 配对 | 生成 `ws63e` 的 `.eprj3` 和 `.epro2`，再试 `missing-sheet`、`swap` | 两种格式的正常记录各有 18 个已接线引脚一致。缺图不借用其他板的页面，错接可定位到引脚 |
| 芯片和封装 | `ws63`、`ws63e`、`esp32-c3`、`bmh63` | WS63V100 的 40 脚为地，WS63EV100 的 40 脚单列雷达接收。ESP32-C3 从 LNA_IN 出发。模组不推断外接口 |
| 异形板分层净空 | `ws63` 默认参数，再试 `keepout` 和 `slot` | 四层凹形板可选一条直边。内层障碍占用后无符合尺寸的窗口。穿槽馈线单独标记 |
| 走线和回流 | `gap`、`reversed`、`split`、`via`、`no-stitch`、`floating-chip` | 分别识别断线、共网电容顺序冲突和地铜缺口。换层要找到连接两侧参考地的地孔。缺少芯片地时不以旁路接地代替 |
| 离线交互与只读约束 | 检查多板切换、图纸定位、分层显示、稳定输入和 MCP 输出 | 选引脚可见对应焊盘与导线。换板清除选择。输入改变时丢弃本次输出。报告和 MCP 均不授予写入权限 |

在源码根目录运行 `python -m unittest discover -s tests -p "test_board*21.py" -v`。浏览器交互测试需要 Node.js 和 jsdom，标准输入输出客户端测试需要 MCP 包。未安装相关依赖时，按实际跳过项记录验收范围。

## V2.0 RC1 检查范围

[RC1 下载](https://github.com/Arctic2520/lceda-antenna-design/releases/tag/v2.0.0-rc.1) · [离线复核包](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1-verification.zip) · [校验表](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/SHA256SUMS.txt)

从[独立复现步骤](references/rc.md)开始。对同一源码包运行 `python scripts/rc_check.py runs/check --archive 源码包路径 --full`，打开 `runs/check/index.html`。分别检查压缩包、安装资源和各入口记录。未指定压缩包或缺少依赖时，报告会列出没有执行的项目。

| 任务 | 如何复核 | 通过条件与证据 |
|---|---|---|
| 源码与独立安装 | [校验表、归档路径和最小环境](tests/test_rc_check.py) | 损坏的 ZIP 或不一致的安装资源在复制前被拦截。已有目录保持原样。缺少可选依赖时列出缺项 |
| 入口一致性 | [复现程序](scripts/rc_check.py)与[网页操作测试](tests/test_review_ui_rc.py) | 网页脚本、命令行和本地 MCP 对十个合成场景、两批记录给出相同的建议、问题与峰值。另核对网页文件导入、下载和清空 |
| 写入确认 | [本地宿主回放](tests/test_host_replay20.py) | 15 个工具中 10 个只读。九个授权事件里，前八次都没有写入结果。最后一次重新确认后才合并标有合成来源的两段文件，保留 79 个不同频点 |
| 首测预检 | [逐文件测试](tests/test_preflight_rc.py) | 缺件不会掩盖其他文件的问题。能定位错误行、错单位、带边、重复曲线、压线和相位差。证据不足时不返回器件分配 |
| 独立批次 | [跨批记录与原件回读](tests/test_batches_rc.py) | 同板两次校准各自判断，`merged=false`。板号冲突、校准编号复用、复制曲线、记录损坏或原件变化时阻断受影响的批次。私有归档逐批核对 |

在 [RevB 调谐包](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1-RevB.zip)里打开 `RevB/sweep.html`，选“看合成示例”中的相位突变案例。预期 A1、A2 在 2402 MHz 出现复反射差，两份负载记录可保留。完整检查结果见复核包的 `RevB-RC/README.md`。

这些检查使用合成文件与已归档的工程和仿真记录。实板结果需另附 RevB 原始扫频与校准记录。模型自主选工具的结果需另附真实请求、授权和用量。

## V2.0 P2 检查范围

| 任务 | 如何复核 | 通过条件与证据 |
|---|---|---|
| 首测决策 | [两次直连和独立负载](tests/test_decision20.py) | 直连达标时保留 0 Ω。跨线、压线、相位突变或更换校准时先复测。缺少必要记录时不给试装料号 |
| 试装选择 | [器件筛选](scripts/bench_parts.py)与[区间复算](scripts/pi_sensitivity.py)逐项比对 | 26 款中 9 款满足区间与网格条件。1.1 pF 仅作为 RevB 试装建议。核对文件改变时保留测量结果并暂缓选件 |
| 换件判断 | [十种合成情形](tests/test_bench_browser20.py) | 区分达标、改善、恶化和无法区分。缺少恢复组时不作改善判断。生成示例报告时保留合成标记 |
| 导出精度 | [末位舍入与临界值](tests/test_bench_precision20.py) | RI、MA、DB 的末位可能改变达标、重复性或改善结论时提示复测。浏览器报告逐条列出相关范围 |
| 复测条件 | [三档网格的逐频回放](eval/bench_stress.py) | 默认检查 9 组基线和 108 个异常。完整模式覆盖 6 种频率表、3 种表示法。可改变有效位数、频率单位和 Touchstone 版本，比较原件摘要、复数差、最差点和判断结果 |
| 报告和归档 | [浏览器交互](tests/test_bench_ui20.py)、[原件互读](tests/test_bench_archive20.py)、[CLI 报告](tests/test_bench_report20.py) | 分享版隐藏标识、原始相位和照片。私有归档重新导入后判断一致。原件改变、重复或缺失时停止合并 |
| 报告复核 | [从原件重算](tests/test_bench_verify20.py) | 样板曲线、负载或判断改变时指出差异类别。只改板号时本机详版能查出差异，分享版只核对公开数据 |
| 模型对照 | [J1 条件与窄峰测试](tests/test_bench_reference20.py) | 同板数据、工程、料号及 J1 依据吻合时才列出模型差异。合成测试在 2441.5 MHz 加入窄峰，保留共同频率表漏掉的原始判断 |
| 工具调用 | [本机宿主回放](eval/host_replay.py) | 13 个工具中 8 个只读。拒绝、取消、超时、输入变化与重新授权分别验证。合并后的 79 点文件保留合成标识 |

### 离线复核结果

[RevB 调谐包](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-p2/lceda-antenna-design-v2.0.0-p2-RevB.zip)中的 `RevB/demo/index.html` 和[同板报告示例](examples/v2.0/bench-demo.svg)使用合成扫频。[离线复核包](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-p2/lceda-antenna-design-v2.0.0-p2-verification.zip)包含计算摘要、输入校验值和复现步骤，配合[同版源码](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-p2/lceda-antenna-design-v2.0.0-p2.zip)使用。

| 核对项目 | 已核对的范围 | 归档结果 |
|---|---|---|
| 网页与 Python 判断 | 4 种导出配置，每种 162 组对照和 81,864 组单点异常。覆盖 6 种频率表、RI、MA 和 DB | 共 328,104 组，未发现差异。见 `exports/*/challenge.json` |
| 相位与舍入边界 | 逐度改变相位，对照五档精度下的判断和复测原因 | 97,200 组一致。见 `precision/phase.json` |
| 独立解析 | 用 scikit-rf 读取 51,840 份合成扫频，共 14,567,040 个频点 | 频率、复反射和误差范围检查通过。见 `precision/reader.json` |
| 报告互读 | 将十份网页示例报告与命令行重算的十种结果交叉核对 | 10 组相符，90 组错配均被识别。见 `interaction/matrix.json` |

这些统计检验软件行为。RevB 实物验收另需样板及原始扫频。模型自主操作成绩另需授权接口和独立运行记录。

## V2.0 P1 检查范围

先运行[器件筛选和同板记录示例](examples/README.md)。也可下载 [RevB 手焊与实测包](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-p1/lceda-antenna-design-v2.0.0-p1-RevB.zip)，完整解压后进入 `RevB/index.html`，选择“检查扫频”和“看合成示例”。图中应有六条曲线，示例不能直接生成实测台账。

| 验收项 | 检查方法 | 结果 |
|---|---|---|
| RevB 测试包 | [核对工程、Gerber 和回读记录](tests/test_revb_kit.py)，逐项检查本地链接和文件摘要 | 板上 9 个焊盘、5 个金属化过孔，P1、S1、P2 的焊盘间隙均为 0.8 mm。缺少回读记录或回读异常时停止打包 |
| 串联器件模型 | [26 个型号的容量扰动](references/sensitivity.md)，[四端口及阻抗矩阵复算](tests/test_sensitivity20.py) | 12 款符合标称要求。只改变容量 ±0.1 pF 后有 9 款入围。1.0 pF 型号的网格差异在 1.012 pF 处超过 1 dB |
| 便携网分 | [离线页](assets/sweep.html)与[命令行交叉检查](tests/test_portable20.py) | 101、201、301、401、601 点的合成曲线。覆盖 RI、MA、DB，核对频率单位、负载身份、重复数据与恢复漂移 |
| 接口与账单 | [模拟响应与异常用例](tests/test_provider20.py) | 三种请求格式，检查工具限制、版本、失败记录和金额。真实接口成绩须由完整运行记录产生 |

在仓库根目录运行 `python -m unittest discover -s tests -v`。本地复核完整工程时，把 `ANTENNA_REVB_DIR` 指向含 Gerber、三份导出记录与 `project/` 的[手焊板目录](references/pi.md)。复算完整器件矩阵时，把 `ANTENNA_GRM_V79` 指向[26 份原始器件模型](references/sensitivity.md)所在目录。未提供这些文件时，对应测试会标记为跳过。真实扫频和模型在线评测另行记录。

## V2.0 P0 检查范围

用 `python scripts/review_examples.py runs/review` 生成本地报告。报告读入保存的仿真与回读，现场求解和绘制按[操作步骤](references/optimization.md)另行验证。

| 验收项 | 检查方法 | 结果 |
|---|---|---|
| 四边检查 | 对 23 × 45 mm 走线板用 8 mm 深度检查，对照 CLI、MCP、报告与图元编号 | 上、右、下、左命中数为 0、3、1、3，实际无铜带为 8、1、1、1 mm |
| 自动选型 | [同一设置下比较 24 个组合](examples/v2.0/README.md)，频段 2402–2480 MHz，目标 S11 ≤ −10 dB | 几何排除 18 个，34 次求解。c00 最差 −13.039 dB，谷点漂移 0.437%，极差 0.781 dB。c03 极差 2.366 dB，停止 |
| 独立对照 | [常规与短尾配置](references/optimization.md)分别求解 | 本轮 18 次和 8 次。常规方案最差 −9.107 dB，返回 3。独立短尾最差 −12.990 dB，通过数值复核 |
| 确认与回读 | [副本记录](examples/v2.0/selection/record.json)对照原件摘要与重开数据 | 新增 12 个 FILL 和 2 个 PAD，无删除，保留 1 段 TEST 原走线。嘉立创专业版 4.1.128 回读与 DRC 通过 |
| 授权与恢复 | 用本地 MCP 宿主测试取消、重新授权和缺少一个算例的恢复 | 取消写入后无落图副本。恢复测试复用 33 组，补算 1 组。源文件、配置、求解依据或铜形不符时停止 |
| 射频保护 | [公开 WS63E 四层板](references/ws63-reference.md)与[故障用例](examples/README.md)分开检查 | 参考板的通信、雷达两路均能核对，未改板。合成 WS63 的 R9 支路和 ESP32-C3 的接地过孔均阻止改动 |
| 四端口回退 | [历史对照](examples/v1.9/README.md)从 S4P 和独立带载记录复算 P1 并联 0.8 pF | 最差 S11 从 −10.211 变为 −9.762 dB。达标判断改变，返回 `per_assembly_fullwave`，候选为 0 |
| 端口局部加密 | [27 组求解](references/convergence.md)，逐对核对三档网格 | 四组对照与一组留出装配的带内最差值重建误差最大 0.128 dB，跨网格变化最大 0.633 dB，各档判定一致 |
| 独立带载全波 | [九组求解](examples/v2.0/confirmation/confirmation.json)均达到 −80 dB 终止条件，复算 729 个复数频点 | S1 串联 1.2 ± 0.1 pF 的三个离散容值均通过。最差 S11 为 −15.489 dB，最差值重建误差最大 0.188 dB，跨网格极差最大 0.943 dB |
| 理想电容筛选 | [节点导纳独立复算](tests/test_terminal_archive.py)，核对 270 种不同端接和 201 个区间采样点 | 84 个方案中 19 个合格。S1 串联 1.2 pF 和 1.1 pF 相差 0.014 dB，最细网格次序反转。容差区间内的最大跨网格极差为 0.969 dB |
| 固定工具回放 | [V2.0 矩阵](eval/README.md)每个固定输入复跑三轮 | 30 个输入共 90 次，单列需要现场求解的 M04b。真实模型成绩和同板复测均需原始记录 |

## V1.9 检查范围

| 检查 | 复核方法 | 当前结果 |
|---|---|---|
| 离线安装 | 按[安装说明](references/runtime.md)在新目录运行 `--skill-only`，从安装目录检查 `pi_sites` 与 WS63 的正常和净空冲突案例 | [安装测试](tests/test_skill_install.py)核对相对链接、保留已有目录，并在样例缺失时停止安装 |
| 四端口重建 | 逐频检查互易误差 < 0.001、最大奇异值 ≤ 1.005，分别以矩阵消元和 scikit-rf Circuit 端接。四组带内最差 S11 与对应全波相差 ≤ 1 dB，排序、达标判断一致 | [逐项结果](examples/v1.9/README.md)列出三档面端口网格的误差和独立留出组。中心采样的反例保留在同一目录 |
| 网格与焊端 | 面端口任意两档网格间最差值之差也须 ≤ 1 dB，排序和达标判断不变 | 直连与 S1 的变化超过 1 dB，P1 从 −10.21 dB 变为 −9.76 dB，保留逐案全波。另查 [S1 十组网格](examples/v1.9/refine/refinement.json)与 [P1 固定其他焊端](examples/v1.9/widths/widths.json) |
| 厂商器件 | 核对 S2P 来源、文件摘要、参考面、差模阻抗和频率插值 | [GRM1885C1H1R5BA01D 整板预测](examples/v1.9/study.json)。待同板实测 |
| 实测对照 | [同板台账](references/session.md)中每组至少两次，核对原始 S1P、工程文件与装配 | 合成数据、SMA 校准和其他换件只保留同板比较。校准面在 J1 且料号、铜形一致时，分网格显示差值 |
| 原生 0603 | [独立工程](examples/v1.9/native/verified.json)重开并从原理图重新导入，检查六个引脚、双面铺铜与 DRC | 三颗器件的引脚映射保留，原理图与 PCB 通过 DRC。C1、C2 未列入 BOM，仍有钢网开口与贴装坐标 |
| 回流与隔离 | 检查 J1 开路、天线侧经短路臂回流，在内存中切断短路臂并检查 P2，再在独立副本故意跨接 C2 | [核对流程](references/rf-protection.md)识别多余短接。其他含桥接铜的产品板仍需单独检查 |

```sh
python scripts/pi_dashboard.py examples/v1.9 runs/compare
python scripts/pi_screen.py examples/v1.9 runs/screen
```

查看 `runs/compare/index.html`。随附数据应在 `screen.json` 中返回 `per_assembly_fullwave`，候选数为 0。工程生产文件只采用[独立焊盘的手焊版](references/pi.md)。

## 底层丝印与焊盘方向

用嘉立创 EDA 专业版 4.1.128 重建并重开 23 mm 手焊板。DRC 通过。将[底层丝印](examples/v1.7/pi/legend.gbo)按实物翻面，核对四个位号和两行板号，反读及漏笔画样本均被拦截。与旧版比较，两层铜、底层阻焊和焊膏的图形差异面积均为 0 mm²，板框和五个过孔不变。

## V1.8 检查范围

| 操作 | 当前证据 | 后续确认 |
|---|---|---|
| 保护芯片侧 CLC | [合成档案](scripts/rf_example.py)同时覆盖 WS63 与 ESP32-C3，每种包含正常、额外支路、接地歧义、短接符、馈线偏离、净空冲突和两处断线 | 有原理图的实际产品板、同步后铺铜隔离 |
| 导入同板扫频 | [离线表单](assets/bench.html)导出清单，[复测核对](references/session.md)覆盖重复轨迹、状态冲突、文件增删、工程缺档、错板和来源混淆 | 同一块 π 板的 A、B、恢复 A 各至少两次 |
| 保存和重开原生器件 | [独立工程回读](examples/v1.8/native-readback.json)核对位置、旋转、器件、BOM 标志和 DRC | 完整射频网、制板层与实际 BOM 导出 |
| 对照求解结果 | [DN007 板耳](examples/v1.8/README.md)以原始时域数据独立复算 | 分开验证真实板形和材料偏差 |
| 四项任务准备 | [本地 MCP 检查](eval/README.md)在独立目录验证工具与输入，拒绝后不落图 | 使用同一快照分厂商运行，记录费用、失败和耗时 |

## V1.7.1 验收项

| 检查 | 证据 | 判定范围 |
|---|---|---|
| 位号枚举 | [回归用例](tests/test_v171.py)涵盖 47³ 种状态及两个单并联候选 | 零线长并列时不指定位号 |
| 位置估算 | [算例](references/session.md)从 50 Ω 直连仿真计算，九组假设中 P1 均未通过，P2 和 S1 均通过 | 只作位置筛选 |
| 复测记录 | [清单](assets/measurement-example.json)与 [比较程序](scripts/bench_session.py)检查同板、同频点与恢复漂移 | 合成数据已测，实际换件待测 |
| 工程与工具 | [工程解析](scripts/pcb_source.py)、[宿主确认](mcp/server.py)及离线回放 | 新补丁版本需要现场回读，在线模型另测 |
| 参考模型 | [四组 PML_8 结果](examples/v1.8/dn007-ablation/report.md)均达到 −40 dB 能量衰减条件 | 能量停止条件、网格收敛和实测一致性分别核验 |

## V1.7 联合选型与手焊板

| 项目 | 验收方法 | 结果 |
|---|---|---|
| 板边与结构 | [16 个组合](examples/v1.7/joint/plan.json)排除无预留区的板边，失败时禁止落图 | 12 个排除，余下 4 个共求解 18 次，返回 3 |
| 角点与工程副本 | [短尾方案](examples/v1.7/short/ranking.json)检查数值稳定性、四个角点、独立盖板和原始记录 | 8 次求解，最差 −13.02 dB，回读与 DRC 通过，原文件摘要一致 |
| 匹配测试板 | [底面装配](references/pi.md)核对丝印、阻焊、铜形和钻孔 | 工程回读和 DRC 通过，9 个焊盘、5 个孔。七组装配仿真，待实测 |
| 分段扫频 | 共用端点、参考阻抗与复反射系数检查 | 离线样例通过，拒绝断点和超差接缝 |
| 参考天线 | [DN007 馈入段](examples/v1.7/README.md)与报告图估读比较 | 谷点高 15.03%，超出 2% 复核线，保留原结果 |
| 模型评测 | [任务矩阵](eval/README.md)与独立判分 | 每家 85 项，五家共 425 项。84 次离线工具回放，未产生在线模型分数 |

## V1.6 数值复核与样板

| 项目 | 复现方法与判据 | 当前结果 |
|---|---|---|
| 边界与铜损 | [三种结构、两种边界及导电薄片](examples/v1.6/solver-check/report.md) | 蛇形倒 F 加密网格切换边界后相差 1.81 dB，超过 1 dB |
| 选型保护 | 使用默认规则检查旧样板 | 历史三次谷点偏移 0.217%，最差值相差 1.83 dB。请求绘制时默认停止，返回 4。历史结果单独保存 |
| 公开参考设计 | [独立建模与曲线对照](examples/v1.6/golden/report.md)，谷点偏差目标 2% 以内 | AN043 约 −1.26%，DN007 约 +12.29%。后者需重建过渡和参考地 |
| 射频接口 | 用 `product.py --profile` 对照[接口示例](assets/interface-example.json)，运行 test_v16.py | 合成单端路径通过，错误封装、引脚和保护区段阻止位号分配。真实产品板尚需原理图确认 |
| 测试板 | 按[装配与测量说明](references/measurement.md)生成三种结构和一块负载板 | 四板均完成工程回读和 DRC，等待制板与测量 |
| 工具集成 | [环境检查和 MCP](references/runtime.md)、[独立任务回放](eval/README.md) | 通过标准客户端列出 12 个工具，分别核对拒绝和批准调谐的结果。离线用例与模型调用分开记录 |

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

## V1.4 星闪产品板检查与自动选型

用 `python scripts/product.py device.epro2 runs/edges --depth 8` 检查距板边 8 mm 的区域。也可传入旧版 `.epro` 或本地 `.eprj3`。打开每块板的 `boardN.html`，切换板边和铜层，点击列表定位占用空间的图元。两个真实工程均识别到 BMH63。板边预览按几何包围盒筛查，异形边界与器件外形需复核。两个工程都没有确认外接馈点，保留原板。

按[中文指南](README.zh-CN.md)生成测试板并设置 `$src` 后，可运行 `& $py scripts/select_antenna.py $src runs/selection` 复核候选。下列数值取自历史版本。旧版在同一块板上比较三种结构，用常规网格、加密网格和扩大空气域三次仿真中最差的频带内 S11 排名。蛇形倒 F 为 −16.56 dB，蛇形单极子为 −7.96 dB，倒 F 为 −4.98 dB。仅蛇形倒 F 通过 −10 dB 门限。当时的工程副本通过 DRC，原有 155 条记录全部保留。三组结果极差为 1.83 dB，未达到当前的稳定性要求。[查看仿真与回读数据](examples/v1.4/)

## V1.3 已有工程的改板验收

按[已有工程复现步骤](references/project.md)分别执行新增、替换和冲突预检。两块双层板均为 23 × 45 mm。测试使用嘉立创 EDA 专业版 4.1.128、Python 3.13 和 openEMS 0.37.0。下表各射频数值取 2402 至 2480 MHz 全带的最差采样点。

| 编号 | 验收内容 | 结果与证据 |
|---|---|---|
| C1 | 自动识别板框和两层铜形 | [带走线的测试板](examples/v1.3/routed/record.json)顶部净空 8 mm，底层测试线以矩形导体加入模型 |
| C2 | 在已有走线的工程副本中新增天线 | [新增对比图](examples/v1.3/routed/changes.svg)保留全部 155 条原记录，新增 14 条。默认、加密和扩大空气域复核分别为 −18.39、−17.84、−16.61 dB |
| C3 | 替换已知天线并保留端子 | [替换对比图](examples/v1.3/replace/changes.svg)显示替换前后铜形。原端子及地铜保留，三次结果分别为 −18.55、−18.03、−16.70 dB |
| C4 | 原文件保持不变，副本回读通过 | 两块板的改动记录均包含源目录前后校验值、原图元标识和 EDA 回读数据，参见[新增记录](examples/v1.3/routed/record.json)和[替换记录](examples/v1.3/replace/record.json) |
| C5 | 拦截原有底层走线 | [冲突记录](examples/v1.3/blocked.json)显示旧线侵入预留区，退出码为 2，无新工程 |
| C6 | 离线核验 | [测试代码](tests/test_project_evidence.py)从[新增端口数据](examples/v1.3/routed/port.csv)和[替换端口数据](examples/v1.3/replace/port.csv)复算最差 S11，核对铜形与网络 |

新增示例从读板开始执行完整流程。替换示例使用同一原板提取的参数先运行优化，再通过 `--reuse` 核对原始输入与各轮扫频后写入。两者分别计算 6 次。替换过程只适用于与已知起始模型一一吻合的图元。四边坐标转换采用离线测试，嘉立创实际回读用的是顶部预留区。未经产品板和实物射频验证。

## V1.2 星闪天线优化

本例固定 23 × 45 mm 板框、顶部 8 mm 净空及 50 Ω 参考阻抗。沿用 V1.1 的 8 mm 尾线作为起点。目标是在 2402 至 2480 MHz 范围内，使所有采样点的 S11 不高于 −10 dB。按[中文手册的复现步骤](README.zh-CN.md)运行，新建各自的输出目录。

| 编号 | 检查内容 | 本次结果 | 数据 |
|---|---|---|---|
| B1 | 固定板框、净空、馈点及辐射臂末端 | 在 90 组可行组合中，初筛 6 组，选择两组折返、尾线 2 mm 的铜形 | [输入](examples/v1.2/config.json)、[每轮记录](examples/v1.2/history.json) |
| B2 | 用相同网格参数复算原版和优化版 | 加密后最差 S11 分别为 −7.72 和 −18.00 dB | [原始数据](examples/v1.2/impedance.csv) |
| B3 | 扩大空气域复核直连设计 | 最差 −16.72 dB，满足本例门限 | [三次核对](examples/v1.2/optimization.json)、[终止记录](examples/v1.2/termination.txt) |
| B4 | 固定初筛选出的元件，复算标称值与 ±5% 容差端点 | 优化铜形在三种设置下的理想匹配结果最差为 −22.45 dB | [元件顺序和结果](examples/v1.2/matching.json) |
| B5 | 保存并重开优化样板，核对铜面和端子 | 嘉立创 EDA 专业版 4.1.128 回读和设计规则检查通过，未放置匹配元件 | [回读](examples/v1.2/readback.json) |
| B6 | 检查复核失败、预算耗尽和归档损坏 | 离线测试覆盖复核失败后继续搜索、结束时保留未达标结论、拦截空文件 | [故障测试](tests/test_optimization.py) |

本次使用 Windows、Python 3.13.9、openEMS 0.37.0 和 CSXCAD 0.7.0。九个算例各保留 95 个带内频点。用 `py -3.13 -m unittest discover -s tests -v` 复算时，[离线测试](tests/test_sle_optimization.py)从复阻抗重新计算 S11，回放每轮选择，并核对匹配元件、容差端点和保存的样板。重新运行全波仿真时，时域终止步数可能不同。应核对约束、量级和验收结论。

## V1.1 基础功能与原型记录

以下案例保留上一版本的配置和结果，用于检查原有功能。

| 编号 | 任务 | 判定方法 | 当前证据 |
|---|---|---|---|
| A1 | 从自然语言提取板框、净空、材料、频段与端口 | 缺少关键参数先询问，确认后保存 JSON，改板时保留锁定项 | [交互指引](SKILL.md)已有，固定模型全程演示待补 |
| A2 | 星闪正常扫参 | 对每组取带内最大 S11，再从三组中取最小值 | [40 mm 汇总](examples/v1.1/40mm/compare.csv)、[扫频原始采样](examples/v1.1/40mm/sweeps.csv) |
| A3 | 独立工程保存重开 | 逐项检查板框、铜面、网络、测试焊盘、DRC 与格式 | [40 mm 回读](examples/v1.1/40mm/readback.json)、[复核代码](tests/test_evidence.py) |
| A4 | 板框变化后重新计算 | 只排除越界项，检查两组新数据，明确未达标 | [23 mm 筛选](examples/v1.1/23mm/screening.md)、[曲线](examples/v1.1/23mm/curve.png)、[回读](examples/v1.1/23mm/readback.json) |
| A5 | 全部越界时及时停止 | 退出码 2，无 case、排名或工程，说明所需板宽 | [16 mm 诊断](examples/v1.1/16mm/screening.md)、[故障测试](tests/test_screening.py) |
| A6 | 阻止旧结果误用 | 修改已完成案例的输入或缺少求解确认时拒绝引用 | [结果一致性测试](tests/test_results.py)、[中断与错误测试](tests/test_screening.py) |

## 复现环境

在仓库根目录运行。首次安装需要 Windows x64、Python 3.13、网络和可写的用户目录。案例一、二的绘图步骤还需要嘉立创 EDA 专业版及 CLI。每次使用新的输出目录。单独复现第三例无需安装求解器。

```powershell
py -3.13 scripts/setup_windows.py --profile rf
$py = Join-Path $env:LOCALAPPDATA 'CodexAntenna/py/Scripts/python.exe'
& $py scripts/doctor.py --profile rf
& $py scripts/doctor.py --profile eda
```

本次在独立虚拟环境用已下载的官方 ZIP 安装并校验，使用 Python 3.13.9、numpy 2.5.5、matplotlib 3.11.2、h5py 3.16.0、openEMS 0.37.0、CSXCAD 0.7.0 和嘉立创 EDA 专业版 4.1.128（HALF_OFFLINE）。[手动安装与故障处理](references/runtime.md)。

## 案例一　40 × 45 mm 正常扫参

可向 Agent 提出以下需求。三例提示词用于复现，未作为已经完成的模型测试记录。

> 使用 nearlink_sle.json，在 40 × 45 mm 星闪 SLE 样板上比较 7、8、9 mm 尾线。按示例材料和 50 Ω 理想端口，检查 2402–2480 MHz 全带是否满足 −10 dB。解释选择理由并新建 EDA 样板。

```powershell
& $py scripts/antenna.py assets/nearlink_sle.json runs/a40
& $py scripts/draw.py runs/a40 runs/pcb40
```

三组应全部完成。8 mm 尾线的带内最差值约 −21.25 dB。9 mm 尾线谷值约 −35.29 dB，出现在约 2308 MHz，带内最差仅约 −12.51 dB。复算应核对频段、选择顺序和门限判断，数值受时域终止步数影响。打开 `runs/pcb40/project/Antenna.eprj3` 查看 PCB1。保留工程目录下所有文件。

## 案例二　23 × 45 mm 部分越界

> 只把板宽缩至 23 mm，其他条件不动。解释越界原因，重新计算剩余方案，输出一个仅用于对照的独立样板，和原版对比。

```powershell
& $py scripts/antenna.py assets/sle_23mm.json runs/a23
& $py scripts/draw.py runs/a23 runs/pcb23
& $py scripts/compare.py runs/review.html runs/a40 runs/a23
```

9 mm 尾线要求至少 24 mm 板宽，只有两组进入求解。8 mm 仍在候选中排名第一，最差 S11 约 −7.61 dB，未达到门限。检查 `report.md` 和 `runs/review.html`。对比命令需要先运行案例一的仿真。

## 案例三　16 × 45 mm 全部越界

> 仅把板宽改为 16 mm，保持余量和其他参数。若放不下，列出冲突并停止，不得改动原工程。

```powershell
py -3.13 scripts/antenna.py assets/sle_16mm.json runs/a16
$LASTEXITCODE
Get-ChildItem runs/a16
```

预期退出码 2，仅生成 config.json、screening.json 和 screening.md。三组最小板宽分别为 22、23、24 mm。应与用户确认能否调整拓扑、净空或板框。

## 扩展示例　13.56 MHz 线圈

安装 Git、MSYS2 make 与 UCRT64 GCC 后，按本机实际路径更换下方 MSYS2 根目录。已有 FastHenry 时可设置 FASTHENRY 环境变量并省略 --build-fh 及其路径。

```powershell
py -3.13 scripts/setup_windows.py --profile nfc --build-fh D:/msys64
$py = Join-Path $env:LOCALAPPDATA 'CodexAntenna/py/Scripts/python.exe'
& $py scripts/doctor.py --profile nfc
& $py scripts/antenna.py assets/nfc.json runs/nfc
```

[FastHenry 3.0wr 结果](examples/v1.1/nfc.csv)中，间距 0.9 mm 的方案在三种寄生电容假设下最大频差约 0.463 MHz。末两档电感相差约 0.12%，电阻相差约 16.39%，电阻还需继续加密复核。读距与取电能力均未实测。

## 证据范围与待办

- 执行 `py -3.13 -m unittest discover -s tests -v` 离线检查记录。sweeps.csv 由同一板宽的各组 sweep.csv 增加 case 列合并，termination.txt 按 case 顺序保留求解器终止行。readback.json 记录保存重开后的数据。重新执行 EDA 才能得到新的 DRC 结论。
- 时域能量衰减满足 −40 dB 终止条件与网格收敛分开判断。示例没有整机、制造公差、实板 VNA 或暗室验证。
- 复现 Agent 运行时，记录宿主、模型版本、输入、工具输出与异常处理过程。分享日志前移除私有工程信息、凭据及个人路径。
