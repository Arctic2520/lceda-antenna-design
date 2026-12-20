# 嘉立创 EDA 天线设计助手

[![自动测试](https://github.com/Arctic2520/lceda-antenna-design/actions/workflows/test.yml/badge.svg)](https://github.com/Arctic2520/lceda-antenna-design/actions/workflows/test.yml)
[中文使用手册](README.zh-CN.md) · [目标验收表](ACCEPTANCE.md) · [版本计划](ROADMAP.md) · [English](README.en.md)

作者 [Arctic2520](https://github.com/Arctic2520) · V1.5.0 · #嘉立创EDA AI生态热身赛

在一块已经布好走线的 PCB 上，哪条板边能放天线？哪种结构能在整个工作频段内达标？这套 Codex Skill 可以读取嘉立创 EDA 专业版工程，标出板边冲突，调用 openEMS 比较候选天线，并在满足绘制条件的工程副本中落图。打样后，你还可以导入矢量网络分析仪的测量文件，比较直连和匹配方案。

## 23 mm 宽的星闪测试板选哪种天线？

测试板尺寸为 23 × 45 mm，板边预留 8 mm，端口参考阻抗为 50 Ω。目标是在 2402 至 2480 MHz 范围内，让所有采样点的反射系数 S11 都不高于 −10 dB。三种结构使用相同的板框、馈点及搜索预算，只有**蛇形倒 F** 通过全部三次仿真检查。

![星闪测试板的三种候选天线对比](examples/v1.4/selection.svg)

| 天线结构 | 常规网格 | 加密网格 | 扩大空气域 | 全带最差 S11 |
|---|---:|---:|---:|---:|
| 蛇形倒 F | −18.39 dB | −17.91 dB | −16.56 dB | **−16.56 dB** |
| 蛇形单极子 | −8.33 dB | −8.44 dB | −7.96 dB | −7.96 dB |
| 倒 F | −4.98 dB | −5.05 dB | −5.14 dB | −4.98 dB |

三次直连仿真中，蛇形倒 F 的最差 S11 为 −16.56 dB，比 −10 dB 门槛低 6.56 dB，对应约 0.097 dB 的失配损耗。三次结果相差 1.83 dB，仍需[复核网格和边界条件](ROADMAP.md)。辐射效率需另行验证。

工程副本通过嘉立创 EDA 设计规则检查（DRC），回读确认原有 155 条记录全部保留。可查看 [16 次仿真记录](examples/v1.4/runs.json)、[端口数据](examples/v1.4/ports.csv)和[工程差异](examples/v1.4/diff.json)。

## 先跑三个离线案例

安装 Python 3.13，下载并解压仓库，在仓库根目录打开终端。以下案例只使用 Python 标准库，无需安装电磁仿真软件。每次运行请指定新的输出目录。

### 案例一　已经达标的天线，增加元件能改善多少？

```powershell
python scripts/tune.py examples/v1.5/79AF-01-2.4ghz.s1p runs/a --kind measurement --band 2402 2480 --plane "Published 79AF-01 input"
```

打开 `runs/a/report.html`。79AF 天线原始实测全带最差 S11 为 −12.98 dB。程序建议从信号源向负载先串联 4.7 pF 电容，再并联 9.1 nH 电感到地。考虑 ±5% 元件容差后，预测最差值为 −14.78 dB。

### 案例二　匹配元件没有带来改善时怎么办？

```powershell
python scripts/tune.py examples/v1.5/Dart-01-2.4ghz.s1p runs/b --kind measurement --band 2402 2480 --plane "Published Dart-01 input"
```

打开 `runs/b/report.html`。Dart 天线原始实测最差值为 −4.50 dB。当前搜索范围内没有更好的组合，程序保留直连并标明未达标。两个案例使用[独立天线的公开测量数据](examples/v1.5/)，匹配后的数值为计算预测。

### 案例三　馈点不明确时能否阻止错误分配？

```powershell
python -m unittest discover -s tests -p test_v15.py -v
```

预期测试全部通过，终端显示 `OK`。测试覆盖 π、T、L 型网络追踪、歧义分支、未确认馈点和测量频段不足等情况。未确认裸负载和源引脚时，程序停止按板上位号分配元件。

## 在嘉立创 EDA 工程副本中绘制天线

准备 Windows x64、Python 3.13 和带命令行接口的嘉立创 EDA 专业版。首次安装会创建独立环境并下载校验 openEMS。若只运行脚本，省略第一行的 `--skill` 及其路径。已有安装目录时请勿重复指定该目录。

```powershell
py -3.13 scripts/setup_windows.py --skill "$env:USERPROFILE/.codex/skills/lceda-antenna-design"
$py = Join-Path $env:LOCALAPPDATA 'CodexAntenna/py/Scripts/python.exe'
& $py scripts/doctor.py --profile eda
& $py scripts/demo_project.py runs/source
$src = 'runs/source/project/Antenna.eprj3'
& $py scripts/select_antenna.py $src runs/compared --draw
```

打开 `runs/compared/design.html` 查看选型、铜形变化与匹配预测。在 `placement/project` 中打开工程副本，核对新增铜形。符合条件的矩形双层板支持倒 F 和蛇形倒 F 自动绘制。需要隔离馈电的结构会先停在选型阶段。

## 检查自己的产品板

```powershell
python scripts/product.py device.epro2 runs/edges --depth 8
```

将 `device.epro2` 换成实际的 `.epro2`、`.epro` 或 `.eprj3` 文件路径。打开 `runs/edges/board1.html`，切换板边和铜层，点击冲突列表定位图元。报告还会沿焊盘网络追踪候选馈点、串并联元件及天线端口。

两份星闪产品工程均识别到 BMH63，外接馈点尚待原理图确认，因此保留原板。使用自定义网络名称时，可以用 `--feed 位号.引脚` 指定已核实的源引脚。详见[工程接入说明](references/project.md)和[实测调谐指南](references/tuning.md)。

## 在 Codex 中试用

> 用 $lceda-antenna-design 检查这块板的四条板边，标出影响天线净空的元件和走线。确认馈点后，比较三种 2.4 GHz 天线，在工程副本中绘制通过复核的方案，并输出设计报告。

更多天线模型、NFC 线圈计算和单结构优化步骤见[中文使用手册](README.zh-CN.md)。运行 `python -m unittest discover -s tests -v` 可执行全部离线测试。
