# 嘉立创 PCB 天线设计与仿真 · V1.1.0

作者 [Arctic2520](https://github.com/Arctic2520)　·　#嘉立创EDA AI生态热身赛　·　[目标验收表与复现步骤](ACCEPTANCE.md)

用一份几何参数生成求解模型和可编辑的嘉立创 EDA 专业版样板。项目可以作为 Codex Skill 使用，也能单独运行 Python 脚本。

支持 8 种结构。射频模型输出 S11、阻抗、Touchstone 单端口数据和可选的方向图切面。线圈模型提取电感与交流电阻，按假设的寄生电容估算谐振频率。

![六种 PCB 天线的铜形和扫频示例](references/preview.png)

## 星闪样板缩窄后，还能沿用原天线吗？

用同一组蛇形倒 F 参数，将板宽从 40 mm 逐步减到 16 mm。板长 45 mm，顶部净空 8 mm，比较 7、8、9 mm 尾线。以下门限为示例约定，目标为 2402–2480 MHz 内所有采样点 S11 ≤ −10 dB。

| 板宽 | 几何可行 | 选中尾线 | 最差 S11 | 样板与复核 |
|---|---:|---:|---:|---|
| [40 mm](examples/v1.1/40mm) | 3/3 | 8 mm | −21.25 dB | 仿真达到示例门限，回读和 DRC 通过 |
| [23 mm](examples/v1.1/23mm) | 2/3 | 8 mm | −7.61 dB | 回读和 DRC 通过，射频超出门限 2.39 dB |
| [16 mm](examples/v1.1/16mm/screening.md) | 0/3 | 无 | 无 | 说明尺寸冲突，停止求解和绘图 |

23 mm 板上，8 mm 尾线仍放得下，仿真最低点却移至约 3041 MHz。若板框锁定，下一步应重新设计辐射臂或评估其他拓扑。16 mm 的结论只覆盖本次三组参数。

## 选择模型

| 任务 | 配置文件 | 求解与说明 |
|---|---|---|
| 13.56 MHz 矩形线圈、已有导体路径 | [nfc.json](assets/nfc.json) | [FastHenry 与 Gerber](references/nfc.md) |
| 微带矩形贴片 | [patch.json](assets/patch.json) | [openEMS 集总馈电](references/rf.md) |
| 倒 F、蛇形倒 F | [ifa.json](assets/ifa.json)、[mifa.json](assets/mifa.json) | [短路臂和端口](references/planar.md) |
| 蛇形单极子、倒 L、直单极子 | [meander.json](assets/meander.json)、[inverted_l.json](assets/inverted_l.json)、[monopole.json](assets/monopole.json) | 顶层铜和有限地 |
| 平衡偶极子 | [dipole.json](assets/dipole.json) | 双臂、中心平衡端口 |
| 星闪 SLE 尾线长度比较 | [nearlink_sle.json](assets/nearlink_sle.json) | 复用蛇形倒 F，比较 7、8、9 mm |

## 快速开始

在仓库根目录打开 PowerShell。只需 Windows x64 和 Python 3.13 即可检查几何、复核仓库附带的数据。输出目录须为新路径，重复运行时请更换目录名。

```powershell
py -3.13 scripts/antenna.py assets/sle_23mm.json runs/plan --plan-only
py -3.13 -m unittest discover -s tests -v
```

预期保留 7、8 mm，排除要求至少 24 mm 板宽的 9 mm。打开 `runs/plan/screening.md` 查看理由。离线测试会重新计算示例的带内最差值并检查已保存的 EDA 回读记录。

### 首次安装并仿真

默认安装射频依赖，自动下载并校验 openEMS 安装包。已有技能目录时省略 `--skill` 和后面的目标路径。NFC、已有 ZIP、自定义环境和升级说明见[运行环境](references/runtime.md)。

```powershell
py -3.13 scripts/setup_windows.py --skill "$env:USERPROFILE/.codex/skills/lceda-antenna-design"
$py = Join-Path $env:LOCALAPPDATA 'CodexAntenna/py/Scripts/python.exe'
& $py scripts/doctor.py --profile rf
& $py scripts/antenna.py assets/nearlink_sle.json runs/sle
& $py scripts/antenna.py assets/sle_23mm.json runs/narrow
& $py scripts/compare.py runs/review.html runs/sle runs/narrow
```

打开 `runs/review.html` 比较铜形、目标阻抗和带内最差 S11。每组保留输入、几何、求解记录和曲线。用 `s11_limit_db` 设置负数门限，省略时只作排名。几何越界会单独排除，求解异常或无法确认时域终止条件会停止排名。修改输入后须换目录重新求解。

### 绘制独立样板

另行安装嘉立创 EDA 专业版并确保 CLI 可用。完整流程在 4.1.128 的半离线模式验证。

```powershell
& $py scripts/doctor.py --profile eda
& $py scripts/draw.py runs/sle runs/board
```

绘图步骤新建独立工程，写入后关闭并重开，核对铜面、焊盘、网络和板框，执行严格 DRC 与格式校验。请保留完整的 runs/board/project 目录，使用嘉立创专业版打开 Antenna.eprj3，再展开 Board1，双击 PCB1。geometry-only.zip 只供核对铜形。

## 在 Codex 中使用

把含 [SKILL.md](SKILL.md) 的目录放到用户技能目录下，目录名为 lceda-antenna-design。以下请求适用于已配置好求解器与 EDA 的环境。

> 用 $lceda-antenna-design 给一块 40 × 45 mm 的板比较倒 F 和蛇形倒 F。板厚 1 mm，顶部净空 8 mm，目标 2402–2480 MHz。先说明材料和馈电假设，再扫参，复核候选网格并生成独立工程。

## 其他结构与网格复核记录

下表为早期独立运行的记录。采用 50 Ω 理想端口，取 2402–2480 MHz 内最差采样点。前三款的板框均为 40 × 45 mm。默认和加密分别采用 mesh / z_cells / subdivisions 为 22 / 3 / 2 与 28 / 4 / 3。不同运行的终止步数可能略有差异。

| 结构 | 默认网格 | 加密复核 |
|---|---:|---:|
| 蛇形倒 F | −21.28 dB | −21.69 dB |
| 倒 F | −19.02 dB | −17.96 dB |
| 蛇形单极子 | −12.85 dB | −12.97 dB |
| 倒 L | −17.32 dB | 未复核 |
| 直单极子 | −12.91 dB | 未复核 |
| 平衡偶极子 | −12.53 dB | 未复核 |

样板未包含 WS63 芯片、完整匹配网络、实际连接器、外壳或电池。几何样板没有写入真实材料层叠。S11 表示端口匹配，无法据此确定整机效率、读距或吞吐量。倒 F 的辐射臂与地经短路臂直流相连，接入产品之前须单独处理馈电和网络边界。已有板的 Gerber 导入只支持指定格式的线圈走线。

## 测试

```powershell
python -m unittest discover -s tests -v
```

自动测试覆盖直流连通、铜面并集、端口间隙、异常尺寸、输入与历史结果一致性等。GitHub Actions 配置只运行离线测试。全波仿真、EDA 回读和硬件验收需在相应环境执行。
