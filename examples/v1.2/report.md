# 天线优化记录

以带内最差采样点判断，门限为 -10 dB。共搜索 6 组铜形，含复核共求解 9 次。选中方案在三种设置下的最差值为 -16.72 dB，达到门限。

![加密网格下的铜形和带内反射系数](summary.svg)

## 全波仿真

下表记录每次求解的参数。folds 为折返组数，其余尺寸单位为 mm。search 表示初筛，baseline_fine 与 fine 分别指原始和选中铜形的加密复算，boundary 表示扩大空气域后的复算。

| 算例 | 阶段 | 参考算例 | 参数 | 最差 S11（dB） |
|---|---|---|---|---:|
| case00 | search | 起点 | folds=1, pitch_mm=3, depth_mm=3, short_mm=3, tail_mm=8 | -7.61 |
| case01 | search | case00 | folds=2, pitch_mm=3, depth_mm=3, short_mm=3, tail_mm=2 | -18.53 |
| case02 | search | case01 | folds=2, pitch_mm=2.5, depth_mm=3, short_mm=3, tail_mm=4 | -15.68 |
| case03 | search | case01 | folds=2, pitch_mm=3, depth_mm=3.5, short_mm=3, tail_mm=2 | -10.58 |
| case04 | search | case01 | folds=2, pitch_mm=3, depth_mm=2.5, short_mm=3, tail_mm=2 | -17.69 |
| case05 | search | case01 | folds=2, pitch_mm=3, depth_mm=3, short_mm=4, tail_mm=2 | -14.18 |
| case06 | baseline_fine | case00 | folds=1, pitch_mm=3, depth_mm=3, short_mm=3, tail_mm=8 | -7.72 |
| case07 | fine | case01 | folds=2, pitch_mm=3, depth_mm=3, short_mm=3, tail_mm=2 | -18.00 |
| case08 | boundary | case07 | folds=2, pitch_mm=3, depth_mm=3, short_mm=3, tail_mm=2 | -16.72 |

## 理想匹配网络

按信号源到天线的顺序列出元件。用初筛阻抗选值，复核时保持元件不变。每个元件按 ±5% 检查取值端点，同时保留标称结果。

原始铜形采用串联 1.2 pF 电容，再并联到地 7.5 nH 电感。下表各列均取频段内最差 S11，单位为 dB。

| 设置 | 直连 | 标称匹配 | 含容差端点 |
|---|---:|---:|---:|
| [baseline](baseline.csv) | -7.61 | -27.27 | -22.36 |
| [baseline_fine](baseline_fine.csv) | -7.72 | -28.80 | -23.36 |

优化铜形采用并联到地 9.1 nH 电感，再串联 3 pF 电容。下表各列均取频段内最差 S11，单位为 dB。

| 设置 | 直连 | 标称匹配 | 含容差端点 |
|---|---:|---:|---:|
| [search](search.csv) | -18.53 | -25.57 | -24.20 |
| [fine](fine.csv) | -18.00 | -26.30 | -23.57 |
| [boundary](boundary.csv) | -16.72 | -24.02 | -22.45 |

匹配值由端口复阻抗计算，未建模封装、焊盘、电感损耗或自谐振。样板仅包含天线铜形。容差端点检查不能覆盖全部实物偏差。
