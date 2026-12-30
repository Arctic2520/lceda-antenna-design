# RevB 首测、分批复查和离线复现

| 手头的资料 | 从这里开始 | 先看什么 |
|---|---|---|
| 刚拿到几份 S1P | [离线扫频页](../assets/sweep.html) → 逐文件预检 | 哪份能保留、哪份能从仪器重新导出、哪份需要重测 |
| 同一块板做过两次校准 | 离线扫频页 → 分批复查 | 批号对应的本机文件、接线和姿态差异、各批独立结论 |
| 只有源码，想试跑 | Windows 双击 [rc_check.cmd](../scripts/rc_check.cmd)，其他系统运行 [rc_check.py](../scripts/rc_check.py) | 打开新目录里的 `index.html`，看本机完成了哪些检查 |

## 先看四份文件，决定是否拆下 0 Ω

RevB 的 P1、P2 留空，S1 焊 0 Ω。按[手焊与采集步骤](decision.md)设置网分。例如扫 2390–2490 MHz、201 点，确认有 2402、2480 MHz 两个原始频点。每次等待仪器完成新一轮采集，保存 50 Ω 单端口复数 S1P。

| 文件 | 对象 | 何时需要 |
|---|---|---|
| `L1.s1p`、`L2.s1p` | 独立的 50 Ω 负载 | 首测。回测原校准件只作记录 |
| `A1.s1p`、`A2.s1p` | S1 直连 0 Ω | 首测。直连稳定达标可保留 0 Ω |
| `B1.s1p`、`B2.s1p` | 仅更换 S1 | 决定试装并记录实际器件后 |
| `R1.s1p`、`R2.s1p` | 恢复 0 Ω | 试装后复核接线与恢复漂移 |

把同一批文件拖进扫频页，选择实际校准位置。校准在 SMA 时，板前转接线的影响留在结果内。仅在有板端校准依据时选 J1。有 `revb-evidence.json` 时请一并导入原始扫频和所绑定的照片。页面在摘要匹配后读取保存的校准面。手选位置发生冲突时先停下核对。没有校准面也能检查原始文件。

展开“逐文件预检”。文件头错误会定位到行号，频点问题会列出所涉及的文件和 MHz 值。清单区分五种处理方式。

| 清单标记 | 下一步 |
|---|---|
| 可保留 | 保留这份原件，继续看同批其他记录。该标记只涉及文件可用性 |
| 需核对 | 核实文件归属、重复记录、照片或频率表。频率表不同会给出第一处差异 |
| 重新导出 | 先看仪器内是否保留了原始复数数据。核对单位、格式、参考阻抗或导出位数，避免手改文件头或补零 |
| 需复测 | 核实接头、校准和摆放，按标明的组重测。校准或接法改变时新建一批 |
| 待补齐 | 先找回原件。尚未测量时，在同样条件下独立采集，不能用另一条曲线复制改名 |

例如两条直连曲线的幅度接近，复反射仍可能不同。选“看合成示例”中的相位突变案例，清单把 A1、A2 定位到 2402 MHz，两份独立负载可保留。仪器导出精度有限时，清单另列带内最粗的末位步长及最差值的舍入范围。它只描述文件中的数字，无法据此判断网分精度。

### 从命令行查看同样的清单

在源码或已安装的 Skill 根目录运行。每次选择一个新输出目录，放在原件目录外。下面各行可以单独运行。

```sh
python scripts/bench_preflight.py runs/motion --demo motion
python scripts/bench_preflight.py runs/first --folder raw/day1 --plane SMA
python scripts/bench_preflight.py runs/saved --folder raw/day1.zip
```

打开 `index.html` 或读取 `preflight.json`。`ready` 表示本批资料足以进入同板判断，最终动作见 `decision.action`。`incomplete`、`reexport`、`retest` 分别提示补资料、重新导出和复测。多个问题可以并存，按 `issues` 和每行的 `status` 处理。仅受导出精度限制时，清单先提示 `reexport`，同板判断仍保留 `retest` 以暂停换件。确认高精度原件仍无法区分时再复测。`decision` 为空时不据此拆焊。预检只列必要字段和频点，试装件、恢复对照和实测曲线见[同板报告](decision.md)。

## 同一块板做过多次校准

每次独立校准使用新编号和单独目录，沿用同一个板号。记录夹具、接线、姿态、装配和插拔次数。将每批的文件和照片单独保存为本机原件包。浏览器展开“分批复查”，一次选择 2–8 份原件 ZIP。可先选“看两批合成示例”查看报告布局。

命令行也可读带 `revb-evidence.json` 的原件目录。每批从各自原件重算，报告按输入顺序编号，条件差异相对第 1 批列出。即使第一批损坏，也会检查其余批次之间是否复用了记录。

```sh
python scripts/bench_batches.py runs/example --demo
python scripts/bench_batches.py runs/compare raw/day1 raw/day2.zip
python scripts/bench_batches.py runs/local raw/day1 raw/day2.zip --archive-raw
```

- `index.html` 和 `batches.json` 分别列出每一批的最差频点、处理建议和条件差异。`separate` 表示各批独立复核完成，`blocked` 时先处理报告中指出的批次。两种状态都保持 `merged=false`。
- 板号不同、校准编号复用、跨批复用相同带内复数曲线时，暂停有冲突批次的换件建议。原件缺失或变动时，重新提供该批的完整资料。校准编号只能核对记录，无法证明实际执行了校准。
- 不把第 1 批的直连、第 2 批的试装和第 3 批的恢复拼成一轮。要判断换件效果，必须在同一批中完成直连、试装和恢复。若第一批只测直连，保留它的独立结论。
- 默认只生成摘要。显式加 `--archive-raw` 时，程序在分批检查通过后为每批生成并回读 `private/batch-01.zip` 等原件包。它们包含原始文件、记录和所选照片，未加密，请留在本机。分享前另行检查所选摘要。

## 从源码独立复现

从 [RC1 发布页](https://github.com/Arctic2520/lceda-antenna-design/releases/tag/v2.0.0-rc.1) 下载 `lceda-antenna-design-v2.0.0-rc.1.zip` 和同页的 [SHA256SUMS.txt](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/SHA256SUMS.txt)，放在同一目录。解压源码包，在含 `SKILL.md` 的目录内运行。Windows 可以把源码 ZIP 拖到 `scripts/rc_check.cmd` 上，旁边放同版 `SHA256SUMS.txt`。直接双击脚本会核对目录内容，报告的压缩包一项标为“未指定”。默认输出位于 `runs/rc-日期-时间-序号`。

```sh
python scripts/rc_check.py runs/first-check
python scripts/rc_check.py runs/package --archive ../lceda-antenna-design-v2.0.0-rc.1.zip --full
```

将示例中的源码包名换成本机实际文件名。`--archive` 核对其 SHA-256、目录结构和每份安装资源，校验表在其他目录时另加 `--checksums 路径`。计算使用当前解压目录生成的新副本。脚本不会把待查 ZIP 中的代码直接当作命令执行。校验值用来核对文件一致性，来源须另行确认。

| 环境 | 实际检查 |
|---|---|
| Python 3.13 标准库 | 复制安装、资源清单、十组预检、两批记录、原件变化、同板报告和输入复核 |
| NumPy | 复算归档选型，核对已保存的 DRC、工程回读和两种停止条件 |
| Node.js 24 | 运行离线页的计算脚本，与命令行逐字段比较 |
| Node.js 可解析 jsdom 27.4.0 | 再核对 DOM 中的选择、下载和清空操作 |
| 同一 Python 环境可用 MCP SDK | 启动本地 stdio 客户端，核对只读工具输出，另用模拟宿主验证九次授权事件 |

完整检查可用独立环境中的 `numpy>=2.1,<3` 和 `mcp==1.30.0`。Node 依赖可安装到任意目录，例如在 PowerShell 中运行下列命令。安装依赖需要相应的软件源，检查程序本身不会下载依赖。

```powershell
python -m pip install "numpy>=2.1,<3" "mcp==1.30.0"
npm install --prefix "$env:TEMP\revb-viewer" --no-audit --no-fund --ignore-scripts --no-save jsdom@27.4.0
$env:NODE_PATH = "$env:TEMP\revb-viewer\node_modules"
python scripts/rc_check.py runs/all --full
```

查看 `index.html` 和 `check.json`。`full` 表示离线流程完成，压缩包是否核对单独记录。`partial` 会列出未运行的检查，`--full` 遇到缺项返回 2。检查失败返回 1。程序保留原安装，不启动在线模型、电磁求解器或 EDA。归档仿真、合成数据与实物测量分别核算。

### 在本机 MCP 客户端复核

把[服务工作区](runtime.md#local-mcp-service)指向专用输入目录。给工具相对文件路径，扫描范围限于该批的同级原件。以下示例分别展示单批、分批和无硬件演示。

```text
bench_preflight(file="day1/A1.s1p", plane="SMA")
bench_batches(files=["day1/revb-evidence.json", "day2.zip"])
bench_preflight(scenario="motion")
bench_batches(demo=True)
```

两个工具均为只读。返回值省去照片、原始复数采样和手填编号。若要查看具体换件建议，单批资料齐全后再用 `bench_decision` 核对。模拟宿主中的文件合并只使用有标记的合成分段，授权事件不计入模型测试。
