# 板耳天线仿真与射频路径复核

[板框与参考地](dn007-ablation/report.md) · [射频保护](../../references/rf-protection.md) · [同板复测](../../references/session.md) · [23 mm 走线板](../v1.7/README.md)

## 改变网格和空气域，带内结论是否改变？

以 DN007 板耳近似模型为基准，分别改变最大网格步长和空气域。三组都采用 openEMS 0.37.0、CSXCAD 0.7.0、PML_8 和 50 Ω 端口，保留几何锚点、参考地和激励。全频段共 481 点，其中 95 点位于 2402–2480 MHz，含两个带边。表中谷点取全扫频最小值所在的采样频率，最差 S11 取带内最大值。

| 记录 | 最大步长 / mm | 空气域 / mm | 实际步数 | 终止能量 / dB | 谷点 / MHz | 最差 S11 / dB |
|---|---:|---:|---:|---:|---:|---:|
| [板耳基准](dn007-ablation/ear/sweep.csv) | 3.3 | 50 | 86,436 | −40.47 | 2458.5500 | −16.84 |
| [加密网格](dn007-checks/mesh/sweep.csv) | 2.8 | 50 | 85,050 | −40.70 | 2456.6000 | −17.01 |
| [扩大空气域](dn007-checks/air/sweep.csv) | 3.3 | 60 | 81,774 | −40.33 | 2456.3783 | −16.90 |

三组谷点最大差为 2.17 MHz，约占基准的 0.088%。按未舍入数据，带内最差 S11 相差 0.163 dB。三组均低于 −10 dB。改变空气域也会改变自动网格，不能将差异全部归于边界。以上结论仅适用于该板耳模型。23 mm 蛇形倒 F 的历史记录仍有 1.83 dB 差异，见[三次仿真记录](../v1.4/report.md)。

相同输入曾另跑一次，两组求解均达到能量停止条件，后处理保存中断。该轮的时域端口复算得到 2455.625 MHz、−17.034 dB 和 2457.575 MHz、−16.838 dB。与表中对应组比较，谷点相差不超过 1.20 MHz，最差 S11 相差不超过 0.06 dB。表中只采用从求解到结果保存都完成的记录。精确到单个采样点的变化不宜解释为设计改善。

### 直接复算已存的端口数据

在仓库根目录运行，需要 NumPy。每条命令使用独立的新输出目录。

```sh
python scripts/port_review.py examples/v1.8/dn007-ablation/ear runs/check-ear
python scripts/port_review.py examples/v1.8/dn007-checks/mesh runs/check-mesh
python scripts/port_review.py examples/v1.8/dn007-checks/air runs/check-air
```

脚本对电压和电流分别按各自的时间戳计算傅里叶变换，保留采样时间偏移。由 Z = U / I 和 Γ = (Z − 50) / (Z + 50) 重算阻抗、复反射系数和 S11。逐点核对 sweep.csv 与 antenna.s1p，再比对 result.json。三组 S11 与导出值的最大绝对差均小于 10⁻⁶ dB。每个 port-review.json 保留各项差值及输入摘要。复算核对的是相同求解数据的处理过程。

### 重新求解

需安装 [openEMS 和 Python 接口](../../references/runtime.md)。基准最多 90,000 步，两个对照组最多 130,000 步。求解器检查能量的时刻可能有差异。请比较终止记录和带内指标。

```sh
python scripts/reference_boards.py DN007-ear runs/ear
python scripts/reference_boards.py DN007-ear runs/mesh --check mesh
python scripts/reference_boards.py DN007-ear runs/air --check air
```

## 射频通路和原生器件

WS63、ESP32-C3 各有八种[合成工程](../../scripts/rf_example.py)。正常双脚天线和已核对的短接符示例均保留 C1、L1、C2，仅允许在 C3、L2、C4 计算匹配。额外分支、天线信号与地合并、净空内过孔、馈线偏离信号焊盘、滤波段断线、天线段断线均停止分配。程序核对三段顶层信号网的线段和焊盘。实物导通、封装和地回流还需对照产品板。

嘉立创 EDA 专业版 4.1.128 在独立空白工程中试放三个底层原生 0603 器件。保存并重开后，R1 旋转 90° 并加入 BOM，C1、C2 保留位置且不加入 BOM，DRC 通过。见[回读数据](native-readback.json)。这次试放未连接射频网，实际 BOM 导出、原理图同步与制板层仍待验证。

## 扫频文件和实测范围

| 样本 | 结果 |
|---|---|
| [NanoVNA-Saver 测试文件](https://github.com/NanoVNA-Saver/nanovna-saver/tree/3445a0ab86161f9c886c9d6f215eb57cab9b6f45/tests/data) | 10 份 S1P 中 8 份可解析，其中 6 份存在反射系数模长 ≥ 1 的点。另两份分别为点数不足和频率顺序错误。均未进入本频段匹配计算 |
| [LibreVNA 导出格式](https://github.com/jankae/LibreVNA/blob/b282c4cd4013e26d8566828a3c194f533ce7b878/Software/PC_Application/LibreVNA-GUI/touchstone.cpp) | 按 Hz、kHz、MHz、GHz 和 RI、MA、DB 组合生成 12 组等效输入，复数结果一致。现场导出文件待补 |
| [两份公开天线数据](../v1.5/README.md) | 每份 401 点，按 50 Ω 重算，79AF 和 Dart 带内最差值分别为 −12.98 和 −4.50 dB |
| [同板复测演示](../../references/session.md) | 六条合成扫频验证分组、恢复漂移、史密斯圆图与归档核验。实际 π 板仍需采集原始曲线 |

文件能解析后，仍需核实校准面、装配和线缆姿态。只有 J1 或 SMA 端数据时只做整板比较。匹配元件的选择要等裸负载参考面和原理图核实后再确定。
