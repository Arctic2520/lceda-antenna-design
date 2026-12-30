# 命令索引

在仓库或已安装的 Skill 根目录运行 `python scripts/doctor.py --profile skill`，再用 [WS63 合成样板](../examples/README.md)试跑。检查文件和运行这组案例只需 Python 标准库。各脚本的 `--help` 列出输入和输出参数。

## 产品板与原理图

有原理图和 PCB 时，先用 `python scripts/doctor.py --profile board` 核对 Python、NumPy 和 Shapely 2。随后运行 `python scripts/board_review.py device.epro2 runs/device`，也可传入带配套图页的 `.eprj3`。多板序号从 1 起算。返回 3 时打开 `runs/device/index.html` 查看需要核对的项目。

没有工程时用 `python scripts/board_review.py --demo ws63e runs/dual`。若需单独的合成输入文件，运行 `python scripts/board_example.py ws63e runs/raw --folder`。参数与输出见[产品板检查](../references/board-review.md)。

## 检查与仿真

| 想做什么 | 脚本 | 运行前后看什么 |
|---|---|---|
| 在新目录复现安装与核对 | [rc_check.py](rc_check.py) · [Windows 入口](rc_check.cmd) | 核对安装资源、合成扫频、离线页与本机 MCP。可加 `--archive` 校验源码 ZIP，见[复现步骤](../references/rc.md) |
| 逐份检查首测文件 | [bench_preflight.py](bench_preflight.py) | 支持缺件、损坏记录和完整原件包。按文件定位行号、频点及导出精度 |
| 分开复核多次校准 | [bench_batches.py](bench_batches.py) | 2–8 批分别重算，核对校准编号和曲线复用。`--archive-raw` 另存每批私有原件 |
| 看离线选型、阻断与回退 | [review_examples.py](review_examples.py) | 用 NumPy 生成[演示报告](../examples/v2.0/README.md)，打开 `index.html` |
| 整理 RevB 打样和测量文件 | [revb_kit.py](revb_kit.py) | 核对[原工程及 Gerber](../references/pi.md)，生成可离线打开的工作目录 |
| 检查换件前的原始扫频 | [bench_check.py](bench_check.py) | 检查 50 Ω 负载，或按[采集顺序](../references/session.md)检查 2、4 或 6 份 S1P。也可用[离线页](../assets/sweep.html) |
| 复核容量扰动 | [pi_sensitivity.py](pi_sensitivity.py) | 检查[区间内部峰值和网格差异](../references/sensitivity.md) |
| 比较 0603 串联电容 | [pi_catalog.py](pi_catalog.py) | 查看[三档网格的器件预测](../references/session.md)，按料号核对同板记录 |
| 从复阻抗复算并核对铜形 | [joint_record.py](joint_record.py) · [selection_plot.py](selection_plot.py) | 先核对 34 组曲线和原来的确认摘要，再按同一数据生成 SVG |
| 核对三档端口网格 | [pi_convergence.py](pi_convergence.py) | `plan` 查看预算。`replay` 只复算，`solve` 才运行 openEMS。[复核方法](../references/convergence.md) |
| 安装并检查环境 | [setup_windows.py](setup_windows.py) · [doctor.py](doctor.py) | [离线安装](../references/runtime.md)用 `--skill-only`。求解器和 EDA 分开检查 |
| 查板边、元件和射频网络 | [product.py](product.py) · [rf_example.py](rf_example.py) | 按[原理图](../references/rf-protection.md)核实引脚，打开 `board1.html` |
| 核对 WS63E 收发和雷达接收路径 | [ws63_board.py](ws63_board.py) | 用[公开四层板](../references/ws63-reference.md)核对原理图与 PCB，打开 `index.html` |
| 比较单个结构的参数 | [antenna.py](antenna.py) · [optimize.py](optimize.py) | 先用 `antenna.py --plan-only` 筛查几何，再[搜索和复核](../references/optimization.md) |
| 切换天线结构 | [select_antenna.py](select_antenna.py) | 先用默认规则核对 `ranking.json`、`curves.html` 与 `design.html` |
| 比较板边、偏移、材料和线宽 | [joint.py](joint.py) | [联合选型](../references/optimization.md)先用 `--plan-only`，检查 `plan.json` 中排除的组合 |
| 复算已有时域端口 | [port_review.py](port_review.py) | 用 NumPy 复核[DN007 示例](../examples/v1.8/README.md) |
| 提取已画好的 NFC 线圈 | [gerber.py](gerber.py) · [antenna.py](antenna.py) | [线圈路径与 FastHenry 求解](../references/nfc.md) |

## 工程与测量

| 想做什么 | 脚本 | 操作边界 |
|---|---|---|
| 生成测试工程并核对原板 | [demo_project.py](demo_project.py) · [project.py](project.py) | 在[已有工程](../references/project.md)上用 `--inspect` 只读检查 |
| 生成独立样板 | [draw.py](draw.py) · [coupons.py](coupons.py) | 复查工程、设计规则和[测量条件](../references/measurement.md) |
| 比较 0603 匹配方案 | [pi_board.py](pi_board.py) · [pi_solve.py](pi_solve.py) | 区分[手焊板](../references/pi.md)与顶层馈电的选型样板 |
| 重看四端口与独立全波 | [pi_dashboard.py](pi_dashboard.py) · [pi_screen.py](pi_screen.py) | Python + NumPy，读取保存的端口数据，输出交互报告与筛选结论 |
| 重跑或恢复四端口研究 | [pi_workflow.py](pi_workflow.py) · [pi_extract.py](pi_extract.py) | 先运行 `plan` 查看任务。求解、续算和波形复核见[四端口指南](../references/four-port.md) |
| 核对手焊板与原生器件 | [fixture_view.py](fixture_view.py) · [fixture_compare.py](fixture_compare.py) · [native_fixture.py](native_fixture.py) | 两种封装分开验证。原生器件使用独立工程，见[器件同步流程](../references/rf-protection.md) |
| 同一块板上比较预测与测量 | [pi_bench.py](pi_bench.py) | 保留 J1 的参考面、装配差异与重复测量，见[同板条件](../references/session.md) |
| 检查和合并扫频 | [sweep_check.py](sweep_check.py) · [stitch.py](stitch.py) | [分段测量](../references/measurement.md)应采用相同参考面和装配 |
| 根据端口数据计算匹配 | [tune.py](tune.py) · [matching.py](matching.py) | [调谐说明](../references/tuning.md)区分公开实测、仿真和裸负载 |
| 比较直连、换件和恢复直连 | [bench_ledger.py](bench_ledger.py) · [bench_session.py](bench_session.py) | [同板复测](../references/session.md)保留原始文件和校准记录 |
| 检查直连是否值得换件 | [bench_check.py](bench_check.py) · [bench_decision.py](bench_decision.py) | 先检查频率表和独立负载，核对装配与复数重复差，见[判定方法](../references/decision.md) |
| 生成同板报告 | [bench_report.py](bench_report.py) · [离线扫频页](../assets/sweep.html) | 从原件目录、本机 ZIP 或台账复算。默认导出分享版，`--local --archive-raw` 另存私有原件 |
| 复核已有报告 | [bench_verify.py](bench_verify.py) | 用原件重新计算后比较 HTML 或 JSON 中的数据。分享版只能核对公开字段 |

本地 MCP 服务读写权限和主机确认方式见[运行说明](../references/runtime.md)。开发时可从 [toolkit.py](toolkit.py) 查看工具如何调用脚本，从 [outcome.py](outcome.py) 查看任务如何记录状态。
