---
name: lceda-antenna-design
description: 为嘉立创 EDA 专业版设计、仿真、复核与绘制 PCB 天线。支持 NFC 线圈与直线 Gerber 复算，倒 F、蛇形倒 F、蛇形单极、倒 L、直单极、偶极和微带贴片。适用于星闪 SLE、WS63、蓝牙、Wi-Fi 等射频天线选型，FastHenry、openEMS 扫参，S11 对比与独立 .eprj3 样板验证。
---

# 嘉立创天线设计与仿真

先确定用户要的是计算、既有板复核、独立样板还是整板集成。沿用项目实际板框、芯片、净空、层叠与工艺。缺少会改变拓扑、目标或验收的重要参数时先与用户沟通，能独立开展的检查继续做。把示例值、估计、仿真和实测明确分开。未获授权不改原工程、不发板、不上传。

## V1.1 检查和决策

1. 记录板框、可用净空、频段、参考阻抗、板材、地平面和锁定条件。用 JSON 的 s11_limit_db 指定负数门限，未给门限则只排名。示例的 −10 dB 是演示假设。星闪是应用场景，不能仅凭协议名确定芯片接口和天线拓扑。
2. 在对应环境执行 scripts/doctor.py --profile rf 或 nfc，绘图另查 --profile eda。缺依赖时先依据运行环境说明排查。只检查几何可使用普通 Python 3.13。
3. 先用 --plan-only 预检。查看 screening.md 中被排除的组合和边界，保留可行项。全被排除时说明冲突，询问可调整的尺寸或拓扑，禁止静默放大板框或沿用旧结果。
4. 换新目录正式求解。遇到 solver_error 或 convergence_unconfirmed 时检查 execution.json 和 run.log，不把失败任务写成已完成。射频时域能量衰减满足终止条件后仍须检查网格敏感性。
5. 先报告带内最差值与门限的差距。未达标的方案仅按需生成对比样板，明确标注未达标，禁止承诺可投产。将几何、仿真、EDA 回读与实测分别列出。

## 运行

以下是本机 PowerShell 示例，使用新工作目录。若环境迁移、缺少依赖或版本变化，参见 [运行环境](references/runtime.md)。脚本相对路径基于本技能目录。先将相应配置复制到工作区，修改副本，不改内置例子。

```powershell
$sk = Join-Path $env:USERPROFILE '.codex/skills/lceda-antenna-design'
$py = Join-Path $env:LOCALAPPDATA 'CodexAntenna/py/Scripts/python.exe'
& $py -B "$sk/scripts/doctor.py" --profile rf
if ($LASTEXITCODE) { throw '请先修复射频环境' }
Copy-Item "$sk/assets/nearlink_sle.json" ./design.json
& $py -B "$sk/scripts/antenna.py" ./design.json ./plan --plan-only
if ($LASTEXITCODE) { throw '检查参数和几何约束' }
& $py -B "$sk/scripts/antenna.py" ./design.json ./sim
```

- **近场线圈** 用 assets/nfc.json。设定目标调谐频率、线宽、间距、匝数、铜厚和芯片输入电容。矩形线圈可直接生成，已有走线可用 scripts/gerber.py 或传入路径。详见 [线圈与 Gerber](references/nfc.md)。
- **板边天线与平衡偶极子** 从 assets/ifa.json、mifa.json、meander.json、inverted_l.json、monopole.json、dipole.json 选择。星闪 SLE 参考 assets/nearlink_sle.json。先核对端口形式和有限地，阅读 [平面模型与星闪](references/planar.md)。上述模型共用顶层铜形，底层无铜。倒 F 的两个端子经短路臂直流相通。整板不得直接把芯片射频网改为地。
- **微带贴片** 用 assets/patch.json，核对层厚、介电常数和馈电位置，详见 [贴片与射频模型](references/rf.md)。
- **射频对比** 运行 `& $py -B "$sk/scripts/compare.py" ./review.html ./simA ./simB`。可传多个仿真目录或单独 case。查看铜形、S11、目标阻抗和频段内最差采样点。报告标出各自的频段与板框，跨尺寸比较时解释差异。输入有变更就新建目录复算，勿手动改写已求解的 case。新版 case 存有 checksums.json。
- 可删去 scan 只跑一组。扫描为笛卡尔积，先小范围初筛，按需要细化。输出每组输入、原始求解记录、曲线数据、几何、compare.csv、curve.png、report.md 和 selection.json。脚本遇错检查相应 case 的 run.log，已有输出目录不会复用。
- 自动选择只是给定组合里误差或最差采样点 S11 最低的候选。按项目指标另行判断，通过加密网格、改变边界和检查工差检验结论。不能把仿真最佳写成达标。不要从单个 S11 推断效率，也不要从电感推断取电功率。

## 绘图和验证

仅当任务要求绘图时执行。先查看选中 case 的 input.json、geometry.json、result.json。下列命令在新目录生成独立双层几何样板，输入也可直接选具体 case。坐标单位 mm，原点左上，Y 向下，自动转为 EDA 的 mil 和向上 Y。

```powershell
& $py -B "$sk/scripts/draw.py" ./sim ./board
```

1. 脚本为新工程生成随机 ID，只打开自己的无界面会话。写入板框、线圈或铜面和对应层的测试焊盘，保存后关闭重开，按几何和网络回读，执行严格 DRC 和文件校验。仅全部通过才保留 geometry-only.zip。失败检查 readback.json、错误信息和客户端版本。不要隐藏违规或删网规避 DRC。
2. 交付时保留整个 project 目录，含 Antenna.eprj3 和 pcb/PCB1.epcb2。给出仿真条件、关键指标、未满足项与测试建议。**样板不含真实连接器、芯片、匹配网络，未写入实际板材层叠或生产订单参数**。贴片两面焊盘表示端口位置，不能把两面直接短接。Gerber 仅用于核对铜形。
3. 需要整板集成时，依据 geometry.json 和 scripts/draw.js 的单位转换，在授权工程副本中映射实际焊盘、网络和禁布区，核对端点与回流。不要用独立样板替换整板。优先使用已有 easyeda-cli 技能（如可用）及当前客户端 doc api 查询具体接口。回读最终工程，复跑整板 DRC、飞线检查及最终几何仿真。分开交代已验证和未验证的部分。
