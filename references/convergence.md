# 23 mm π 型板的端口网格复核

同一块 [RevB 手焊板](pi.md)，P1 位于连接器侧，P2 位于天线侧，中间为 S1。所有输入反射都在 J1 参考面以 50 Ω 计算。这里使用底层馈线。带走线板的[顶层测试焊盘](../examples/v2.0/README.md)使用另一套馈电模型。

## 两个需要分开回答的问题

1. 在同一网格上，从四端口计算的 S11 能否复现直接安装理想元件后重新求解的 S11？
2. 改变局部网格后，装配排序、带内最差值和 −10 dB 达标判断是否仍一致？

[早期记录](../examples/v1.9/README.md)里，P1 并联 0.8 pF 的两次全波结果为 −10.211 dB 和 −9.762 dB。即使两次相差不足 1 dB，判断也已经翻转。历史数据可用 `python scripts/pi_dashboard.py examples/v1.9 runs/history` 独立复算。

## 先离线复算

```sh
python scripts/doctor.py --profile replay
python scripts/pi_convergence.py plan
python scripts/pi_convergence.py replay examples/v2.0/convergence runs/grid
```

用 Python 和 NumPy 运行，查看 `runs/grid/index.html`。在直连、串联、两种并联和留出组之间切换，实线与虚线分别展示两种求法。`replay.json` 保存数值、判据、输入摘要和失败项。`screen.json` 记录是否适合筛选理想电容。安装 scikit-rf 后可在 `replay` 命令末尾增加 `--circuit-check`，复核 Touchstone 端口顺序和电路端接。若要并入走线板报告，执行以下命令。

```sh
python scripts/review_examples.py runs/all --refined examples/v2.0/convergence --circuit-check
```

复算核对导出的网格线、探针布局、积分权重、介质、批次索引、复数响应与汇总。完整时域探针、XML 和求解日志保留在原始求解目录中。复算无需启动 openEMS。

## 如何看懂筛选排名

27 组求解中，四组对照和留出组在同一网格上的带内最差 S11 重建误差最大为 0.128 dB。三档网格两两比较的最大变化为 0.633 dB。三档都把 P1 并联 0.8 pF 判为未达标。每个装配先在带内取 S11 最大值，随后在容差和网格之间取最大值，数值越低越好。

| S1 串联 | 三等分 | 四等分 | 五等分 | 三档最差 |
|---|---:|---:|---:|---:|
| 1.2 ± 0.1 pF | −16.450 | −15.941 | −15.651 | −15.651 |
| 1.1 ± 0.1 pF | −15.637 | −15.852 | −15.989 | −15.637 |

表内为四端口电路预测值，单位 dB。两者相差 0.0137 dB，五等分时 1.1 pF 领先。筛选按事先确定的最差值规则选择 1.2 pF 进入下一步。该排名无法确认哪款实物电容更好。

启用 `--circuit-check` 后，scikit-rf 分别检查 15 组对照与留出端接，以及 270 种去重后的候选端接。另用节点导纳法直接求各端口电压和 J1 电流，逐项核对筛选值。报告的 `tolerance.csv` 以 0.001 pF 步进检查 1.100–1.300 pF。仅看三个容值时极差最大为 0.927 dB，考虑全部 201 个采样点后为 0.969 dB，出现在 1.166 pF。细扫固定频点和四端口网络，不能替代独立带载全波。

## 固定几何和装配

使用 23 × 45 mm 双层手焊板、1 mm 厚基材、介电常数 4.3、损耗角正切 0.018。三档都使用 raised 馈电模型、0.8 mm 面端口和 PML_8 边界，网格参数固定为 36。终止阈值为 −80 dB，步数上限 100000。每条曲线在 2402–2480 MHz 取 81 点。端口顺序固定为 J1、P1、S1、P2。

| 局部细分 | J1 高度方向 | 板厚方向 | P1 和 P2 各自的间隙 | S1 间隙 |
|---|---:|---:|---:|---:|
| thirds | 3 | 12 | 6 | 3 |
| quarters | 4 | 16 | 8 | 4 |
| fifths | 5 | 20 | 10 | 5 |

P1、P2 的 0.8 mm 间隙内有一条固定网格线，两侧分别细分。三档同时改变上表中的离散方式，不能把变化全部归因于某一个坐标方向。查看[旧版独立对照](../examples/v1.9/refine/refinement.json)可以分开检查板厚与馈电高度。

每档运行 4 次端口激励、4 次独立装配和 1 次留出装配，合计 27 次。留出组在搜索前固定，独立复核。

| 装配 | P1 | S1 | P2 |
|---|---|---|---|
| 直连 | 空 | 铜桥 | 空 |
| 串联 | 空 | 1.5 pF | 空 |
| 输入旁路 | 0.8 pF | 铜桥 | 空 |
| 输出旁路 | 空 | 铜桥 | 0.8 pF |
| 留出组 | 0.4 pF | 1.2 pF | 0.5 pF |

铜桥是仿真几何，实板上的 0 Ω 器件另有焊盘与寄生参数。未给出同板测量时不推断焊接后的改善量。

## 检查每一对网格

- 每档需通过端口互易性、无源性和独立装配检查。最大互易误差须小于 0.001，最大奇异值须不高于 1.005。
- 每组用带内最差 S11 比较，重建误差不超过 1 dB，达标判断一致。四组主装配的排序须一致，不允许并列。留出组独立检查误差与达标判断。
- 分别检查三与四、四与五、三与五三组差异。两种计算方法各自的最差值变化都须不超过 1 dB，判断和主装配排序均保持一致。任一失败即返回 `per_assembly_fullwave`。程序保留全部带载结果，自动候选为 0。
- 全部通过时可在 P1、S1、P2 分别筛选一只理想电容，标称值从 0.3 至 3.0 pF，步进 0.1 pF。并联方案保留 S1 铜桥。每个方案检查三档网格及 ±0.1 pF 的九种组合。各组合均要达标且优于对应的直连全波结果，同一容值在三档间的差异不得超过 1 dB。
- `ideal.csv` 仅在进入筛选时生成。按最差角点排序。同分、无合适容值或未完成独立电路检查时不指定下一轮装配。`proposed_simulation` 只表示下一步值得全波复核的理想负载。实际位号分配 `assignment` 始终留空。

## 从头运行或继续中断的仿真

先按[环境说明](runtime.md)准备 openEMS 和 scikit-rf。`plan` 和 `status` 不启动求解器。`solve` 会占用较长时间，默认同时求解一个任务，`--jobs 2` 最多并发两个。用新目录承接每次运行。

```sh
python scripts/doctor.py --profile four-port
python scripts/pi_convergence.py solve runs/fields --jobs 2
python scripts/pi_convergence.py status runs/fields
python scripts/pi_convergence.py review runs/rebuilt --fields runs/fields
```

有完整的任务记录后，`status` 显示已存档的数量和待补任务。中断时可执行以下命令，程序检查原计划、批次、求解器版本、模型与探针后，复制可复用的记录。没有完整清单的任务会重新求解。

```sh
python scripts/pi_convergence.py solve runs/resumed --resume-from runs/fields
python scripts/pi_convergence.py review runs/checked --fields runs/resumed
```

已有六个独立批次时，使用 `review 输出目录 --thirds 主批次 留出批次 --quarters 主批次 留出批次 --fifths 主批次 留出批次`。不与 `--fields` 混用。`review` 需要完整原始记录，会重新积分、检查各组铜形与网格，执行独立电路复核，不会补跑缺失的全波任务。

## 对筛选出的容值重新求解

使用随包数据时，仅需执行 `python scripts/pi_confirm.py replay examples/v2.0/convergence examples/v2.0/confirmation`。各档均以 J1 为参考面，下面列出独立全波带内最差 S11，单位 dB。

| S1 理想电容 | 三等分 | 四等分 | 五等分 | 极差 | 最差频点 |
|---|---:|---:|---:|---:|---:|
| 1.1 pF | −17.697 | −17.821 | −17.892 | 0.194 | 2402 MHz |
| 1.2 pF | −17.897 | −17.295 | −16.954 | 0.943 | 2480 MHz |
| 1.3 pF | −16.304 | −15.786 | −15.489 | 0.815 | 2480 MHz |

九组都达到 −80 dB 终止条件。带内最差值的最大重建误差为 0.188 dB，729 个频点逐点比较的最大差值为 0.212 dB。1.1 pF 在这里是 1.2 pF 的容差下限。若要把 1.1 pF 作为标称值做同等验证，还需要 1.0 pF 的独立全波结果。

`plan` 从原始四端口矩阵重算候选，忽略手工修改的筛选表。`solve` 在同一铜形上分别安装理想负载，保留 J1 激励，重新求解三个容值与三档网格。中断后可向 `solve` 传入 `--resume-from 旧目录` 并指定新输出目录。

```sh
python scripts/pi_confirm.py plan examples/v2.0/convergence
python scripts/pi_confirm.py solve examples/v2.0/convergence runs/loaded --jobs 2
python scripts/pi_confirm.py review examples/v2.0/convergence runs/loaded runs/check
python scripts/pi_confirm.py replay examples/v2.0/convergence runs/check
python scripts/review_examples.py runs/combined --refined examples/v2.0/convergence --confirmation runs/check --circuit-check
```

每组都要满足 −10 dB 门槛并优于对应网格的直连。带内最差值的重建误差与同一容值的全波跨网格极差各不超过 1 dB。报告同时列出逐频差异，两类误差分开判断。九组齐全且全部通过才返回 `ideal_load_confirmed`。实物复测还需要记录元件、焊接、校准面及重复装配。
