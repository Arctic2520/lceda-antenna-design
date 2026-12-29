# 23 mm 走线板的自动选型与回读

下文的走线板用于检查放置与回读。对底面馈电的 RevB 手焊板，请另看[同板测量流程](../../references/decision.md)和[合成示例摘要](bench-demo.svg)。

这块演示板的尺寸为 23 × 45 mm，底层保留一段 TEST 走线。目标是 2402–2480 MHz 全带 S11 ≤ −10 dB。四条板边分别尝试两个馈点偏移，每个位置比较两种蛇形倒 F 和一种普通倒 F。共 24 个组合，18 个被几何检查排除，余下 6 个都位于上边。

![23 mm 板的铜形与六个候选的带内最差 S11](selection/overview.svg)

## 离线复算

```sh
python scripts/review_examples.py runs/review
python scripts/joint_record.py
```

第一条命令生成 `runs/review/index.html`。点击“查看四边与图层”可切换图层，点选右侧的三个命中项即可定位。8 mm 初筛区内上、右、下、左分别命中 0、3、1、3 个图元。同一图元可以进入多条边的检查区。上边的实际无铜带为 8 mm，其余三边各为 1 mm。

第二条命令单独输出选型 JSON。程序会重建样板的 5 个既有铜形包围盒与板边关系、局部坐标和拟添加的铜形指令，核对归档的配置、排名和确认摘要。源工程、编辑器会话及求解器原始日志不随复算记录分发。

使用 Python 和 NumPy。程序从[复阻抗表](selection/ports.csv)读取 34 组扫频，每组 481 个频点。按 50 Ω 换算反射系数，重算带内最差值、谷点变化、平移余量和稳健排名，最后把选中方案的铜形与[保存的嘉立创回读](selection/record.json)核对。输出中的 `replay` 表示本次只读复算，DRC 字段来自原来的副本检查。

| 编号 | 结构 | 馈点参数 mm | 仿真次数 | 最差 S11 | 数值复核 |
| --- | --- | ---: | ---: | ---: | --- |
| c00 | 蛇形倒 F，尾段 1 mm | 6.75 | 8 | −13.039 dB | 通过 |
| c01 | 蛇形倒 F，尾段 2 mm | 6.75 | 8 | −9.825 dB | 未达标 |
| c02 | 倒 F | 6.75 | 1 | −5.919 dB | 初筛停止 |
| c03 | 蛇形倒 F，尾段 1 mm | 5.75 | 8 | −10.054 dB | 极差超限 |
| c04 | 蛇形倒 F，尾段 2 mm | 5.75 | 8 | −8.391 dB | 未达标 |
| c05 | 倒 F | 5.75 | 1 | −6.762 dB | 初筛停止 |

每组先解基准模型。通过初筛后，加密网格、扩大空气域，再算四个材料与线宽组合和一个独立外壳场景。最差值统计前七个工况，外壳单列。两组倒 F 在初筛停止，所以实际求解 34 次，预算上限为 48 次。表中馈点参数为 `feed_mm`，表示走线起始边的位置，焊盘中心另见几何记录。

## 为什么选 c00

c00 的谷点漂移为 0.437%，带内最差值极差为 0.781 dB。c03 虽达到 −10 dB，极差却有 2.366 dB，超过 1 dB 限值。改变馈点偏移时短路臂也随之平移，不能把两组差异全部归于馈点。

工程副本添加 12 个顶层铜形和 2 个测试焊盘，保留原走线与原有铜形。相接矩形在邻接铜区内搭接最多 0.03 mm，减少 mil 坐标取整引入的断缝。嘉立创专业版重开后回读一致，DRC 通过。测试端子未接入收发器，射频指标均为仿真结果。

## 在本机重新求解

按[联合选型指南](../../references/optimization.md)生成走线样板，用 [joint_auto_23mm.json](../../assets/joint_auto_23mm.json) 预检、求解并确认实际铜形。仅在需要写入副本时提供本轮确认摘要。重新求解可能有微小数值差异，请查看本轮报告。

要生成自己的公开样板记录，在完成副本核验后执行下列命令。只支持上述演示板与配置。导出目录必须是新目录。

```sh
python scripts/joint_record.py --export runs/auto runs/checked runs/selection
python scripts/joint_record.py --reference runs/selection
```

[WS63E 公开板核对](../../references/ws63-reference.md)使用另一份四层板工程。两组板的层叠、射频接口和验证范围不同。

## 单独复算底面馈电的 π 型板

执行 `python scripts/pi_confirm.py replay examples/v2.0/convergence examples/v2.0/confirmation` 核对[带载复数扫频](confirmation/loaded.csv)。程序从父级四端口重新筛选，检查[装配和网格](confirmation/plan.json)、[探针记录](confirmation/probes.json)及[九组结果](confirmation/confirmation.json)。默认离线报告同时展示这些曲线和三组容值对应的电路预测。

[三档端口网格](convergence/study.json)的 27 组求解使用 J1 参考面。每档有四次独立激励、四组装配对照和一组留出装配。[按步骤复算](../../references/convergence.md)可以查看 84 个方案的排名，比较每个容值在各档网格的效果。这个案例只比较手焊板，不能把容值直接移到上面的走线板。

## RevB 的 0603 器件对照

[器件清单](parts/catalog.json)保留原文件摘要。[标称结果](parts/nominal.json)和[容量扰动](parts/sensitivity.json)来自同一组板级四端口。使用下列命令查看 26 款型号在三档网格下的差异，打开第二份报告查看内部峰值。复算方法及原文件要求见[容量扰动说明](../../references/sensitivity.md)。

```sh
python scripts/pi_catalog.py runs/nominal
python scripts/pi_sensitivity.py runs/sensitivity
```
