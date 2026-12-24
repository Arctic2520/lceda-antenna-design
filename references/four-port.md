# 23 mm 手焊板的四端口仿真

换一颗电容还要再跑一次全波吗？先让四端口电路重建四种已知装配，再用同一块板的独立全波结果检验。只有结果的排序、达标判断和误差均合要求，才用电路做初筛。

本方法只对应 [23 × 45 mm 手焊板](pi.md)的铜形，底面三处匹配间隙均为 0.80 mm。旧板与 RevB 共用这组模型。使用系统库封装的[原生器件检查板](rf-protection.md)间隙不同，要另建模型。

## 先离线复算

在仓库根目录运行。下列命令使用随包的 S4P 和独立全波复数曲线，安装 NumPy 即可。输出目录应为新目录。

```sh
python scripts/doctor.py --profile replay
python scripts/pi_replay.py examples/v1.9/sheet-base examples/v1.9/sheet-fine examples/v1.9/sheet-confirm examples/v1.9/narrow-base examples/v1.9/narrow-fine examples/v1.9/center-24
python scripts/pi_dashboard.py examples/v1.9 runs/compare
python scripts/pi_screen.py examples/v1.9 runs/screen
```

打开 `runs/compare/index.html`。选一个装配，切换网格或探针，比较带边、最差 S11 和逐点误差。图中“全波”取自单独带载求解。页面重算理想器件曲线，厂商模型只显示原先记录的整板预测。复算不启动求解器。

**查看输入阻抗**　点击“史密斯图”并拖动频率滑块，读取 J1 在该点的复阻抗。图中按 50 Ω 归一化，数字栏以 Ω 显示，浅绿色表示 |Γ| ≤ 0.3162。两条曲线贴得很近时可放大轨迹，或切到“逐频误差”。跨网格对照时，两条曲线都来自独立全波。

查看 `runs/compare/verification.json`，核对输入摘要、重算组数和选值状态。安装 scikit-rf 后可直接从 S4P 重建所有理想器件的电路，核对端口顺序、频率和复反射，无须重跑场求解器。

```sh
python scripts/pi_dashboard.py examples/v1.9 runs/rebuilt --circuit-check
```

要用本地厂商数据复核保存的各档整板预测，在上面的命令中将输出目录换成新目录，并传入 `--s2p 路径/GRM1885C1H1R5BA01.s2p`。`component_archive_checked` 为真表示重新计算的结果与存档相符。常规离线复算没有读取该文件，这个字段为假。

在 `runs/screen/screen.json` 中查看筛选状态。随附案例中，S1 结果的跨网格差异超过 1 dB，因此程序返回 `per_assembly_fullwave`，保留逐案全波。筛选通过时，`ideal.csv` 给出 84 个理想电容方案。P1、S1、P2 各试 28 个标称值，从 0.3 到 3.0 pF，步进 0.1 pF。每档网格分别比较标称值和 ±0.1 pF，将所有组合中最差的带内 S11 作为排名依据。并联位置保留 S1 铜桥。±0.1 pF 是本次灵敏度分析的取值，实际元件应查具体料号与容差。

对于通过筛选条件的输入，运行 `pi_screen.py` 时加上 `--circuit-check`，可用 scikit-rf 独立复核每个位置表现最佳的一个标称值在各档网格、三种容值下的结果。使用两档时共 18 次，三档时共 27 次。超过网格复核条件时不导出候选表。不能依据该表直接下换件单。

## 固定装配和参考面

从板的顶面看，左上角为原点，x 向右，y 向下。z = 0 为顶层，z = −1 mm 为底层。各端口参考阻抗 50 Ω。电压定义为终点相对起点的电位，电流以流入板为正。

| 次序 | 端口 | 方向和坐标，单位 mm | 物理含义 |
|---|---|---|---|
| 1 | J1 | +z，−1.8 到 −1，x 为 7.25–7.75，y 为 17.25–17.50 | 从抬高的接地桥到信号延伸片，桥两端接地 |
| 2 | P1 | +x，8 到 8.8，中心 y 为 14.3 | 接口侧信号与旁路接地焊盘之间 |
| 3 | S1 | +y，11.5 到 12.3，中心 x 为 7.5 | 由天线侧跨到接口侧，两脚均为信号 |
| 4 | P2 | +x，8 到 8.8，中心 y 为 9.5 | 天线侧信号与旁路接地焊盘之间 |

P1、P2 的正向坐标从信号指向接地焊盘。矩阵提取和端接使用相同方向。三个匹配端口均测量焊盘间的差分量。S1 没有额外对地支路。这里的 50 Ω 是波量归一化阻抗，不代表 PCB 上每段走线的实际特性阻抗。

| 标识 | P1 | S1 | P2 | 用途 |
|---|---|---|---|---|
| direct | 空 | 铜桥 | 空 | 直连基线 |
| series | 空 | 1.5 pF | 空 | 串联 |
| input | 0.8 pF | 铜桥 | 空 | 接口侧并联 |
| output | 空 | 铜桥 | 0.8 pF | 天线侧并联 |
| holdout | 0.4 pF | 1.2 pF | 0.5 pF | 独立留出装配，不参与四组排名和选值 |

以上器件均为理想模型。板材厚 1 mm，εr 为 4.3，损耗按 2441 MHz 下 tanδ = 0.018 换算为电导率。开放边界采用 PML_8，空气区约为中心波长的 0.40 倍。金属为理想导体，过孔用方柱近似，馈电用简化桥接结构。板上保留走线、焊盘和回流过孔。模型没有逐一还原连接器内部、锡量、阻焊和实际材料批次。J1 的反射不能推导辐射效率或通信距离。

## 从场提取四端口

1. 每次只激励一个端口，同时采集四个端口的电压和电流。按端口次序排成四列。电压沿平行路径按对偶网格面积加权，电流在多个磁场环路上按所占长度加权。用各自的采样时刻计算复频谱，保留电场与磁场的时间差。
2. 用 `a = (V + Z₀I) / (2√Z₀)` 和 `b = (V − Z₀I) / (2√Z₀)` 构造入射矩阵 A、反射矩阵 B。逐频求解 `B = SA`。保留非激励端口的残余入射波，不强制对称或裁剪奇异值。
3. 电流环路还包含位移电流。空置位置按被端口替换的网格截面恢复空气与基板的 `G + jωC`，不给已装的器件重复叠加同一项。检查非激励端口的离散导纳与采样电流是否相符。实现依据见 [openEMS 端口](https://docs.openems.de/en/latest/python/openEMS/ports.html)和[网格算子](https://github.com/thliebig/openEMS/blob/master/FDTD/operator.cpp)。
4. 端接三个匹配口，按分块矩阵消元求 J1 反射，再独立用 [scikit-rf Circuit](https://scikit-rf.readthedocs.io/en/latest/tutorials/Circuit.html)连接四端口与三个一端口负载。两者逐频复反射系数之差须不大于 10⁻⁸。另做逐装配全波对照，避免只检验同一矩阵的两种算法。

### 怎样判断是否能用于初筛

- 频段为 2402–2480 MHz，共 81 点，步长 0.975 MHz。带内最差 S11 指各点 dB 值中的最大值，≤ −10 dB 记为达到本项目门槛。
- 每一个频点的最大互易误差 `max |Sij − Sji|` 须小于 0.001，最大奇异值须不超过 1.005。非激励端口导纳残差须小于 10⁻⁶ S。条件数过大、非有限值、网格或端口不一致时拒绝计算。
- 四种装配分别比较两条曲线的带内最差值，差的绝对值须 ≤ 1 dB，排序和达标判断都要一致。另报逐点最大差，两者含义不同。留出装配也要满足误差和达标判断一致，允许两种方法都预测未达标。
- 对 0.80 mm 面端口逐对比较网格。三档分别用常规、局部二等分和局部三等分。全波和电路各自的排序、达标判断都要保持一致，每种装配带内最差值的变化都须 ≤ 1 dB。增加第三档会同时比较第一档与第三档。任一条件不满足，使用 `per_assembly_fullwave`。这里只检验网格敏感性。
- 窄端口和首轮中心采样是对照组。额外的 P1 宽度试验只改变电容接触宽度，S1 铜桥保持 0.80 mm。每档都锁定相同的电容边界和网格。即使电路与同宽度全波一致，也要留意接触宽度改变后的门槛变化。

## 一次安排整组求解

`plan` 只打印任务清单。`solve` 才会启动 openEMS，第一次运行需完成 64 次独立求解。想先看已有结果，可直接用上面的 `pi_dashboard.py` 命令。

```sh
python scripts/pi_workflow.py plan
python scripts/pi_workflow.py solve runs/fields
python scripts/pi_workflow.py review runs/fields runs/rebuilt-study
```

这组任务分为 18 批。三个面端口网格各做 8 次提取与对照、1 次独立留出，两个窄端口网格各做 8 次，中心采样做 8 次。另有 6 次 P1 焊端宽度对照和 7 次 S1 网格对照。S1 的十组结果中有三组来自主试验，计数时只取一次。

- `solve` 默认同时运行一个求解器。内存允许时可加 `--jobs 2`，同时运行一个批次中的两项任务。`inventory.json` 列出已复用和新求解的记录。
- 若求解中断，运行 `python scripts/pi_workflow.py solve runs/continued --resume-from runs/fields`。程序核对已完成记录，复制到新目录，补算剩余任务。复核时用 `runs/continued` 替换 `runs/fields`。
- `review` 只读原始记录，用 NumPy 和 scikit-rf 计算，不启动 openEMS。需要核对厂商器件时，可加 `--s2p` 并指定下文的本地文件。原始数据不完整或摘要不符时，先补齐原始记录。
- 打开 `runs/rebuilt-study/report/index.html`。同一目录下的 `verification.json` 记录了独立电路检查。上一级的 `audit.json` 列出原始记录数、检查结果和文件摘要。`screen/screen.json` 说明能否进入选值。`fields.csv` 逐项列出网格单元数、步数、结束时的能量衰减、日志中的求解时间和原始清单摘要。并行运行时，多项计时会重叠。

### 收尾的采样点对结果有多大影响

`time-window.csv` 单列 22 条独立带载记录。先在时域对 J1 的电压和电流分别加权，再按各自的实际时间列计算频谱。完整记录的复反射系数和主流程逐点核对，最大差须小于 10⁻⁹。另行去掉最后一个采样点或末尾 5% 的采样点（向上取整），看最差值变化和达标判断。正式比较只使用完整记录。缩短时间窗的检查与空间网格复核分别记录。

## 分批运行 openEMS

使用带 openEMS、CSXCAD、NumPy 和 scikit-rf 的 Python 环境。[运行环境](runtime.md)列出安装方法。每条命令写到一个新目录，保留 `batch.json`、网格、模型 XML、探针波形和日志。常规配置每组运行四个独立激励和四种带载全波。单独的留出命令只运行一次带载求解。

```sh
python scripts/doctor.py --profile four-port
python scripts/pi_extract.py runs/a24 --mesh 24 --width 0.8
python scripts/pi_extract.py runs/a30 --mesh 30 --width 0.8 --local-refine
python scripts/pi_extract.py runs/n24 --mesh 24 --width 0
python scripts/pi_extract.py runs/n30 --mesh 30 --width 0 --local-refine
python scripts/pi_extract.py runs/h24 --mesh 24 --width 0.8 --holdout-only
python scripts/pi_extract.py runs/h30 --mesh 30 --width 0.8 --local-refine --holdout-only
python scripts/pi_extract.py runs/control/thirds36 --mesh 36 --width 0.8 --local-refine --mesh-control thirds
python scripts/pi_extract.py runs/h36 --mesh 36 --width 0.8 --local-refine --mesh-control thirds --holdout-only
python scripts/pi_stability.py runs/study --sheet runs/a24 runs/a30 --narrow runs/n24 runs/n30 --holdout runs/h24 runs/h30 --confirm runs/control/thirds36 runs/h36
```

`--confirm` 用于第三档网格。先做两档检查时可以略去这两个原始目录及对应求解。想先看一档，在 `a24` 和 `h24` 完成后即可单独复核。

```sh
python scripts/pi_review_em.py runs/a24 runs/single --holdout runs/h24
python scripts/pi_replay.py runs/single
```

补齐 P1 接触宽度和中心采样对照后，用同一份页面检查自己的结果。中心采样组以 −60 dB 停止，面采样组以 −80 dB 停止。单独比较采样方式时，请看同一批原始波形内的 `same_grid_center`，避免把停止条件的变化算到探针上。

```sh
python scripts/pi_terminal.py runs/p24 runs/study/widths --mesh 24
python scripts/pi_terminal.py runs/p30 runs/study/widths-fine --mesh 30
python scripts/pi_extract.py runs/center --mesh 24 --width 0.8 --sampling center
python scripts/pi_review_em.py runs/center runs/study/center-24
python scripts/pi_dashboard.py runs/study runs/new-report
```

批次摘要追踪本地原始证据。不同机器的日志时间、运行速度和工具版本可能不同，复现时比较频点、模型参数及数值判据。

### 中断后继续计算

为新批次指定原目录，沿用同一网格、宽度、采样和装配设置。下例复用中断前的常规面端口任务。

```sh
python scripts/pi_extract.py runs/resumed --mesh 24 --width 0.8 --resume-from runs/a24
```

程序检查已经完成的任务和文件清单，重新读取求解器日志、探针、模型与网格，核实采样及装配后复制到新目录。未完成且没有清单的单项会重算。若已有完成清单与数据不一致，先检查原始记录。新目录内的 `resume.json` 区分复用和重算。后续命令把 `runs/a24` 换成 `runs/resumed`。

### 分开检查全局网格和局部加密

当 S1 串联 1.5 pF 的结果随网格变化时，从三档面端口的带载求解中各取一次 S1 曲线，另补七次同装配求解。上面的 `runs/control/thirds36` 已包含第三档结果。如果只做前两档，需在以下 `run` 命令末尾加上 `thirds36`，单独求解该项。

```sh
python scripts/pi_refine.py run runs/control global30 board24 launch24 vertical24 local24 global36 quarters36
python scripts/pi_refine.py review runs/control runs/a24 runs/a30 runs/study/refine
```

| 对照 | 全局参数 | S1 间隙格数 | 基板厚度格数 | J1 高度格数 |
|---|---:|---:|---:|---:|
| base | 24 | 1 | 4 | 1 |
| global30 | 30 | 1 | 4 | 1 |
| board24 | 24 | 1 | 8 | 1 |
| launch24 | 24 | 1 | 4 | 2 |
| vertical24 | 24 | 1 | 8 | 2 |
| local24 | 24 | 2 | 8 | 2 |
| fine | 30 | 2 | 8 | 2 |
| global36 | 36 | 2 | 8 | 2 |
| thirds36 | 36 | 3 | 12 | 3 |
| quarters36 | 36 | 4 | 16 | 4 |

分开看底层铜面两侧。`base → board24` 只加密基板侧，`base → launch24` 只加密接地桥侧。在 `vertical24` 中同时改变两侧。每次改变一侧时，程序会核对另一侧的全部垂直网格线，包括空气区和吸收边界。改动侧的相邻空气区随网格平滑而变化，差值只描述该侧的数值敏感性。

再看 `base → global30` 和 `local24 → fine`，这两对固定局部划分。再看 `base → vertical24 → local24`，先改垂直方向，再细分平面内的匹配区。再固定全局参数 36，对照 `global36`、`thirds36` 和 `quarters36`，观察局部二、三、四等分的变化。四等分只做 S1 单项对照。报告会将同一网格的 S1 全波轨迹与主试验逐点核对。该项只检查 S1，不能单独改变四种装配的放行判断。

## 接入一颗真实料号

本例使用 Murata [GRM1885C1H1R5BA01D](https://jlcpcb.com/partdetail/MurataElectronics-GRM1885C1H1R5BA01D/C77029)，0603、1.5 pF、C0G、±0.1 pF。S1 串联装配，P1 和 P2 空置。

从 [Murata MLCC 数据页](https://www.murata.com/en-global/tool/data/sparameterdata/sparameter-mlcc)获取 GRM 库。查找 `Temperature_compensating/1608_0603/GRM1885C1H1R5BA01.s2p`。本地核对的文件摘要为 `30187f79ee6ec37124e92d667f55161940d88ee7043ce9bf5c09583aa02b775e`。按厂商使用条件，仓库仅保存来源、文件摘要和整板预测。文件版本或参考面改变时需重新核实。

在上面的 `pi_stability.py` 命令末尾加 `--s2p 路径/GRM1885C1H1R5BA01.s2p`，选用新的输出目录。四种理想装配和留出装配都要先通过同网格对照。单批命令缺少独立留出结果时，程序保留理想器件曲线，停止厂商模型计算。厂商数据的条件为 25 °C、0 V。实际有 401 个频点，从 100 到 8500 MHz，每隔 21 MHz 一点，程序只在数据范围内插值复数。

[厂商测量说明](https://www.murata.com/en-global/tool/data/sparameterdata/sparameter-mlcc/condition)说明提取元件数据时移除了焊盘和过孔的影响。保留 PCB 模型上的焊盘和过孔，器件封装效应只随 S2P 引入一次。该文件按双端口各 50 Ω 记录，先核对互易、无源及纯串联条件，再把 100 Ω 差模参考变换到单个 50 Ω 焊盘间隙。另用 S21 的串联阻抗公式交叉检查。含对地支路的器件不适用这套变换。

理想电容的全波结果只检验理想装配。真实料号预测需另用同板实测核对。参阅[校准面、记录和复测](session.md)。
