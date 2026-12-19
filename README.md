# 嘉立创 PCB 天线设计与仿真

用一份几何参数生成求解模型和可编辑的嘉立创 EDA 专业版样板。项目可以作为 Codex Skill 使用，也能单独运行 Python 脚本。

支持 8 种结构。射频模型输出 S11、阻抗、Touchstone 单端口数据和可选的方向图切面。线圈模型提取电感与交流电阻，按假设的寄生电容估算谐振频率。

![六种 PCB 天线的铜形和扫频示例](references/preview.png)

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

Windows 上验证过的组合为 Python 3.13、openEMS 0.37.0、CSXCAD 0.7.0、FastHenry 3.0wr、嘉立创 EDA 专业版 4.1.128。参见[运行环境和依赖](references/runtime.md)。求解器和 EDA 均须另行安装。只做仿真可不启动 EDA，纯 Python 单元测试不需要第三方软件。

在仓库根目录打开 PowerShell。下面使用已安装对应求解器的 Python 环境，输出目录应为新路径。

```powershell
python scripts/antenna.py assets/nearlink_sle.json runs/sle
python scripts/antenna.py assets/ifa.json runs/ifa
python scripts/compare.py runs/review.html runs/sle runs/ifa
python scripts/draw.py runs/sle runs/board
```

打开 runs/review.html 比较铜形、目标阻抗和带内最差 S11。每组仿真保留输入、几何、求解记录和曲线，selection.json 记录候选。修改输入后重新运行。脚本会核对新生成的校验值，避免将旧数据配给新尺寸。

绘图步骤新建独立工程，写入后关闭并重开，核对铜面、焊盘、网络和板框，执行严格 DRC 与格式校验。请保留完整的 runs/board/project 目录，使用嘉立创专业版打开 Antenna.eprj3，再展开 Board1，双击 PCB1。geometry-only.zip 只供核对铜形。

## 在 Codex 中使用

把含 [SKILL.md](SKILL.md) 的目录放到用户技能目录下，目录名为 lceda-antenna-design。以下请求适用于已配置好求解器与 EDA 的环境。

> 用 $lceda-antenna-design 给一块 40 × 45 mm 的板比较倒 F 和蛇形倒 F。板厚 1 mm，顶部净空 8 mm，目标 2402–2480 MHz。先说明材料和馈电假设，再扫参，复核候选网格并生成独立工程。

## 示例验证

下表是 50 Ω 理想端口下的仿真记录，取 2402–2480 MHz 内最差采样点。前三款的板框均为 40 × 45 mm。默认和加密分别采用 mesh / z_cells / subdivisions 为 22 / 3 / 2 与 28 / 4 / 3。不同运行的终止步数可能略有差异。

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
