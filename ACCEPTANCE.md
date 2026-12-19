# V1.1.0 目标验收表

作者 [Arctic2520](https://github.com/Arctic2520) · [返回使用说明](README.md)

这是项目自测及拟立项目标。最终验收以主办方批准的目标为准。首个 Git 提交导入已有本地原型，早期开发没有连续的 Git 记录。可查看[实际提交历史](https://github.com/Arctic2520/lceda-antenna-design/commits/main/)。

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
- 正式投稿前确认立项与原型复用资格，记录同版宿主、模型厂商、模型名称和版本、输入、澄清过程、实际工具输出和异常处置，补录演示视频。不要公开用户工程、凭据或含个人路径的诊断文件。
