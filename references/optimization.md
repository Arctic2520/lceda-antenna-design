# 迭代优化与阻抗匹配

如果板框已经定了，先确定哪些尺寸还可以动。以 [23 mm 星闪示例](../assets/sle_23mm_opt.json) 为例，板宽、净空、馈点、端口间隙、介质和线宽都沿用原设计。天线末端距右板边 1 mm。优化器只改变折返组数、节距、深度和短路臂位置，并据此重算尾线长度。

## 从已有配置开始

自动优化支持倒 F、蛇形倒 F、蛇形单极子、倒 L、直单极子和平衡偶极子。复制对应的 JSON 配置，保留原始尺寸，删去 `scan`，写明 `band_mhz`、`s11_limit_db` 和 `optimization`。频段应覆盖目标频率。下面的片段适用于本例的蛇形倒 F。

```json
{
  "optimization": {
    "axes": {
      "folds": [1, 2],
      "pitch_mm": [2, 2.5, 3],
      "depth_mm": [2, 2.5, 3, 3.5, 4],
      "short_mm": [2, 3, 4]
    },
    "hold_tip": true,
    "min_trials": 6,
    "max_trials": 10,
    "reserve_db": 5
  }
}
```

每个列表都要递增且包含原始值。不写入 `axes` 的参数保持原值。蛇形结构启用 `hold_tip` 后，程序固定辐射臂末端的横坐标，自动调整 `tail_mm`。此时无需将尾线列入搜索参数。普通倒 F 可以把 `axes` 换成 `{"tail_mm":[14,15,16],"short_mm":[2,3,4]}`，并关闭 `hold_tip`。

板框、净空和端口间隙始终锁定。若项目允许移动馈点，可将 `feed_mm` 列入搜索范围。重新检查馈线和短路臂是否有足够空间。脚本最多预检 4096 种组合，最多初筛 64 组，复核次数另计。原始几何无效时，先修正起点。其他越界组合写入 `domain.json`。

## 下一轮怎么选

程序先用 openEMS 全波电磁求解器计算起点。每轮从尚未尝试的组合中寻找相邻方案。相邻程度按各参数在列表中的位置差绝对值之和计算。距离相同，优先从带内最差 S11 更低的已算方案继续。再遇到并列，按参数声明顺序优先改变靠前的轴，同轴先试较大值。已计算过的组合不会重复初筛。

本例中，S11 表示端口反射系数的分贝值。程序比较 2402 至 2480 MHz 范围内所有采样点，最大值决定该方案的得分。初筛至少六组后，若最佳候选比 −10 dB 门限多出 5 dB 余量，即进入复核。预算耗尽或没有新组合时，程序也会复核尚未复核的最佳候选。这个搜索过程可能漏掉全局最优解。

复核时，程序将网格参数 `mesh` 增加 6，板厚方向分层和窄导体分段各增加 1。随后保持加密网格参数，把吸收边界再向外移 0.1 个目标波长。三次结果均须满足门限。若复核失败且仍有预算，程序继续搜索。时域求解器报错或日志没有确认能量衰减达到 −40 dB 时，程序停止并保留日志。

在仓库根目录运行以下命令。输出目录应为新路径。

```powershell
$py = Join-Path $env:LOCALAPPDATA 'CodexAntenna/py/Scripts/python.exe'
& $py scripts/optimize.py assets/sle_23mm_opt.json runs/auto23
$LASTEXITCODE
```

退出码 0 表示直连铜形通过三次检查。退出码 3 表示已完成计算，仍有检查未达标，可查看匹配建议。退出码 2 表示输入、文件或求解异常。先读 `report.md` 和 `review.html`，再查 `history.json` 中每轮的参考方案和参数。`selection.json` 指向加密算例，`optimization.json` 记录三次结果中最差的一次。不能仅凭选中算例判断是否通过。

## 单独评估阻抗匹配

如果铜形不能改，可以用已有射频扫频目录单独计算。下例将元件容差设为 ±5%。

```powershell
& $py scripts/matching.py runs/auto23/case00 runs/original-match --tolerance 0.05
```

程序从扫频文件读取各频点的复阻抗，核对阻抗计算出的 S11 与求解器输出是否一致。程序比较直连、单个串联或并联元件、两种次序的 L 形网络。元件库含 22 个电容值和 24 个电感值。电容单位为皮法（pF），电感单位为纳亨（nH）。元件取值表见 [matching.py](../scripts/matching.py)。

`source_to_load` 按信号源到天线的顺序排列。串联元件的阻抗直接相加，并联元件的导纳相加。程序从天线端向信号源逐段折算输入阻抗，再用参考阻抗计算反射系数。每组按标称值及各元件上下限的全部组合取最差值。自动优化时，程序用初筛数据选择元件，再用同一组元件复算加密和边界结果。

计算采用理想元件。实际选型需要检查器件的自谐振频率、品质因数、焊盘和接地过孔。若铜形直连已经达标，建议先测试直连版本，并在产品板上预留调整位置。倒 F 天线的短路臂形成直流通路，接入芯片前应核对芯片接口和隔直要求。

## 样板与数据复核

确认优化结论后再绘图。以下两步需要已安装嘉立创 EDA 专业版，第二步读取第一步生成的样板和回读结果。

```powershell
& $py scripts/draw.py runs/auto23 runs/pcb23
& $py scripts/archive_run.py runs/auto23 runs/pcb23 runs/evidence23
```

绘图脚本只生成天线铜形、地和测试端子。归档程序核对每轮校验值、时域终止记录、带内采样、板框、铜形、设计规则检查结果以及导出文件。归档目录保留复算所需数据，原始求解日志和完整工程留在运行目录。

## 边界、导体与复核指标

以下字段放在模型顶层。默认使用 MUR、理想导体和 1e-4 的能量终止条件。MUR 计算量较小，适合初筛。设置 `"boundary": "PML_8"` 可以单独求解吸收层模型，空气区按目标频率至少留四分之一波长，网格外侧另加八层。要在优化时追加第四次复核，保留 MUR 并设置 `"verify_pml": true`。

设置 `"copper_model": "sheet"` 使用 35 μm、5.8 × 10⁷ S/m 的薄片。在平面结构上同时设置 `"far_field": true`，按目标频率计算辐射功率与端口净输入功率之比，总效率再乘以 1 − |S11|²。未计算的效率留空。高 Q 结构可将 `"end_criteria"` 收紧到 1e-5。一次只改一个设置便于判断误差来源。

optimization.json 的 passed 只表示直连门限。stability 比较全扫频谷点的最大频差相对加密网格谷点的百分比，以及各次带内最差 S11 的极差。要求前者小于 0.5%，后者小于 1 dB。边缘谷点需扩展扫频。select_antenna.py 默认在直连通过的方案中优先比较双向平移余量的较小值，再比较加密网格总效率。lower_bound 列出的方向只给出下界。平移量来自连续达标采样区间，不外推。默认自动绘图要求稳定性通过。历史选项 `--rank legacy` 仅用于复现旧排名及绘制条件。

## 板边、偏移与结构联合选型

先生成带走线的演示板。常规配置复现历史搜索，短尾配置单独求解。要在同一网格设置下比较两种尾长和普通倒 F，使用 [四边联合选型配置](../assets/joint_auto_23mm.json)。


```sh
python scripts/demo_project.py runs/source
python scripts/joint.py runs/source/project/Antenna.eprj3 assets/joint_23mm.json runs/plan --plan-only
python scripts/joint.py runs/source/project/Antenna.eprj3 assets/joint_23mm.json runs/all
python scripts/joint.py runs/source/project/Antenna.eprj3 assets/joint_short.json runs/short
python scripts/joint.py runs/source/project/Antenna.eprj3 assets/joint_short.json runs/review --replay runs/short
```

在新目录中运行统一参数的对照。确认前两条命令的输出目录与其他任务分开。

```sh
python scripts/joint.py runs/source/project/Antenna.eprj3 assets/joint_auto_23mm.json runs/auto-plan --plan-only
python scripts/joint.py runs/source/project/Antenna.eprj3 assets/joint_auto_23mm.json runs/auto
```

打开 `runs/auto/index.html`。在预览中核实候选编号、馈点、最差工况、拟新增的铜形和原始文件摘要。通过且可绘制时，报告会给出完整的确认摘要。确定需要副本后，用报告中的 64 位摘要替换下方 HASH。

```sh
python scripts/joint.py runs/source/project/Antenna.eprj3 assets/joint_auto_23mm.json runs/checked --replay runs/auto --draw --confirm-preview HASH
```

程序从原始求解记录重算排名，核对源工程、配置、逐项铜形和证据摘要，再打开临时副本。回读和 DRC 通过后，查看 `runs/checked/placement/project`、`diff.json`、`readback.json` 和 `changes.svg`。新旧确认不通用。只读回放不复制完整原始数据，绘制时应指向保留算例的求解目录或续算目录。

报告中的 `project_sha256` 覆盖工程描述与 PCB 文件，可和板边检查结果对照。`source_sha256` 覆盖工程目录全部文件，用于确认和副本校验。两种摘要的输入范围与计算方式不同。核对时请比较同名字段。

### 求解中断后继续

```sh
python scripts/joint.py runs/source/project/Antenna.eprj3 assets/joint_auto_23mm.json runs/continued --resume runs/auto
```

原工程、选型配置和旧计划必须一致。已完成的算例先校验后复用，缺失的算例补算。报告内的 `new_solves` 和 `reused_cases` 分列本轮求解与复用次数。若校验失败，需要核对输入，不能把损坏的算例当成已完成。使用 MCP 时把旧结果放在独立的 `previous` 目录，以 `resume_plan="previous/plan.json"` 请求续算。授权界面显示按完整方案计算的预算上限。取消写入后保留仿真与预览，`decision.json` 记为 `declined`。

软件重开副本时，若编辑器只返回空 PCB 列表，会先关闭本次会话、确认副本摘要未变，再重开一次。两次都失败时保留 `unverified` 供检查。板号不符、回读差异和 DRC 失败直接停止。只使用 `copy_verified=true` 对应的 `placement/project`。

使用 MCP 的 joint 且请求绘制时，宿主第一次确认求解预算。求解通过后再单独展示预览位置和铜形摘要。第二次取消只保留仿真记录。宿主不能询问时，在独立终端核对后操作。验收前请核对以下条件。

1. 每次使用新目录。配置中的 edges、offsets_mm 和 structures 笛卡尔积上限为 96。偏移同时移动馈电和短路支路。先看 plan.json 的 viable 与 rejected，确认预留区。样例只在上边有可识别的参考地。
2. 名义全带最差 S11 超过门限即停止该候选。其他候选复核网格与空气域，再检查可选的四组材料和线宽端点。盖板单列。谷点变化须小于 0.5%，最差值差须小于 1 dB。优先比较通过且稳定的候选，按双向频偏余量中较小者降序排列。仅在全部可选方案都有总效率时以其打破平局。
3. 读 ranking.json 和 report.md。全组合样例返回 3 表示无合格方案。短尾样例是独立配置，须另行运行。返回 4 表示需复核数值或绘制条件。仅符合工程规则的倒 F 和蛇形倒 F 可在副本绘制。
4. `--replay` 校验已有输出与原工程，缺记录时停止。`--resume 旧目录` 在新目录中复用已核验的算例并补齐余项。必须使用相同工程文件和配置。重新生成的工程可能有不同标识，需重新求解。
