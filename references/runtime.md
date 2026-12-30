# 安装与运行环境

先按任务选择安装范围。所有命令从解压后的仓库或 Skill 根目录运行。下面的 PowerShell 示例使用 Python 3.13，`py -3.13` 可以换成对应解释器的完整路径。

| 任务 | 需要准备 | 检查方法 |
|---|---|---|
| [在新目录复核安装与同板流程](rc.md) | 基础流程用 Python 标准库，完整复现另用 NumPy、Node.js、jsdom 和 MCP | `python scripts/rc_check.py runs/check` |
| 体验 [WS63 示例](../examples/README.md)、检查工程或导入扫频 | Python 标准库 | `python scripts/doctor.py --profile skill` |
| 查看[联合选型](../examples/v2.0/README.md)和[四端口复算](four-port.md) | Python 和 NumPy | `python scripts/doctor.py --profile replay` |
| 交叉核对[公开 WS63E 参考板](ws63-reference.md) | Python、NumPy、Shapely 2 | `python scripts/doctor.py --profile ws63` |
| 新建全波仿真、计算线圈 | openEMS 或 FastHenry | 选择 `rf` 或 `nfc` |
| 在副本绘制天线 | 嘉立创 EDA 专业版及命令行接口 | 选择 `eda` |

## 检查产品板

[产品板检查](board-review.md)需要 NumPy 和 Shapely 2。在同一 Python 环境下运行 `python -m pip install "numpy>=2.1,<3" "shapely>=2.0,<3"`，再用 `python scripts/doctor.py --profile board` 检查。读取已保存的 `.eprj3` 和 `.epro2` 不需要 EDA 客户端。

## 只安装 Skill 和离线案例

只跑脚本可以直接使用解压目录。要在 Codex 中使用，可以在 PowerShell 中按下列步骤安装并检查文件。若自定义了 Codex 技能目录，请替换目标路径。

```powershell
$skill = Join-Path $HOME '.codex/skills/lceda-antenna-design'
python scripts/setup_windows.py --skill-only $skill
python "$skill/scripts/doctor.py" --profile skill
```

`--skill-only` 复制当前源码中的 Skill、[命令索引](../scripts/README.md)、案例、依赖文件和许可。全程离线，不创建虚拟环境。目标目录必须是新目录。升级前保留自定义配置备份，选择空闲路径。若设置过 `ANTENNA_SKILL_HOME`，检查时应指向这次安装的位置。安装程序始终使用当前脚本所在的源码。

看到 `[OK] Offline resources` 表明主要入口和样例文件存在。运行下方命令可验证 WS63 案例。打开 `runs/ws-check/review/board1.html` 同时查看保护区和可调位号。

```powershell
python "$skill/scripts/rf_example.py" ws63 runs/ws-check
```

## Windows 仿真环境

这一步需要 Windows x64、CPython 3.13，并能访问 PyPI 和 GitHub。默认安装射频环境。若已复制 Skill，直接使用下方命令即可。只有使用工程生成和回读功能时才需要单独安装嘉立创 EDA 专业版并启用 CLI。已核对的版本为嘉立创 EDA 4.1.128、openEMS 0.37.0、CSXCAD 0.7.0 和 FastHenry 3.0wr。

```powershell
py -3.13 scripts/setup_windows.py
$py = Join-Path $env:LOCALAPPDATA 'CodexAntenna/py/Scripts/python.exe'
& $py scripts/doctor.py --profile rf
& $py scripts/doctor.py --profile eda
```

- 脚本将科学计算包安装到独立环境，从 GitHub 下载固定版 openEMS，解压前比较 SHA-256。下载受阻时用 --archive 指定同一个官方 ZIP，仍需要可用的 Python 包源。已安装的 openEMS 目录会复用。
- 如果还没有复制 Skill，也可在第一条安装命令中追加 `--skill "$env:USERPROFILE/.codex/skills/lceda-antenna-design"`。已有目标目录会中止复制。升级前保留自定义配置备份，换用新目录。
- 只需要 NFC 时用 `--profile nfc`。可将 FASTHENRY 指向可运行的程序，或安装 Git 和 MSYS2 的 make、mingw-w64-ucrt-x86_64-gcc，再执行 `py -3.13 scripts/setup_windows.py --profile nfc --build-fh D:/msys64`。替换为本机 MSYS2 根目录。编译只使用下文指定的上游提交。
- --root 可更换运行环境位置。后续会话须沿用安装结束时打印的 OPENEMS_INSTALL_PATH、FASTHENRY 和解释器路径。若环境损坏，改用新目录重装。
- `& $py scripts/doctor.py --profile all --json` 输出结构化结果，成功退出码为 0，缺依赖为 1。缺 EDA 时仍能用 rf 或 nfc。不要直接公开含个人目录的诊断记录。

### 四端口与原生封装复核

复算已保存的四端口数值只依赖 NumPy。重跑电磁分析和独立电路检查时添加 `--pi`，使用安装脚本准备的解释器。此选项同时加入原生试验所需的 Shapely 2。

```powershell
py -3.13 scripts/setup_windows.py --pi
$py = Join-Path $env:LOCALAPPDATA 'CodexAntenna/py/Scripts/python.exe'
& $py scripts/doctor.py --profile replay
& $py scripts/doctor.py --profile four-port
& $py scripts/doctor.py --profile native
```

- `replay` 检查离线数值复算环境。`four-port` 再检查 openEMS、CSXCAD、scikit-rf 与 Circuit。已有射频环境可安装 `scikit-rf==2.3.0`。
- `native` 需要 Shapely 2 和嘉立创专业版 CLI。已复核版本为 `shapely==2.2.0`。原生器件试验单独使用 `--system-library`，会到系统库核对器件。
- MCP 的 `pi_sites(file, include_four_port=True)` 只接受随包的 23 mm J1 直连仿真。`grid_profile="historical"` 复算历史网格，`grid_profile="terminal"` 复算三档端口网格。`line_reference` 保留均匀线估算，`four_port` 单列独立对照，顶层候选和位号分配留空。省略 `include_four_port` 时只做均匀线初筛。以上操作均不运行电磁求解或改板。

详见[四端口复核](four-port.md)和[原生器件检查](rf-protection.md)。

## 手动核查与构建细节

```powershell
$rt = Join-Path $env:LOCALAPPDATA CodexAntenna
$py = Join-Path $rt 'py/Scripts/python.exe'
$env:OPENEMS_INSTALL_PATH = Join-Path $rt 'ems/openEMS'
& $py -c "import numpy,h5py,matplotlib,openEMS,CSXCAD;print(openEMS.__version__)"
& "$rt/fasthenry.exe" -h
lceda-pro doctor
lceda-pro mode query
```

- NFC 用环境变量 FASTHENRY 指定可执行文件绝对路径，否则依次查 PATH 和上述本机目录。用 [FastHenry2](https://github.com/ediloren/FastHenry2/tree/WRCad) 的 WRCad 分支构建。本次 commit 为 06c2ab71f7aca3a0a5bf0485fdf4cc072728e3a9。在 MSYS2 UCRT64 编译时，src/fasthenry/resusage.h 末尾针对 OTHER 宏加入以下计时兼容代码，未调整数值求解逻辑。

```c
#ifdef OTHER
#include <time.h>
#define SRWSECONDS static double srw_seconds(void){return (double)clock()/CLOCKS_PER_SEC;}
#endif
```

在 src/fasthenry 下用 MSYS make 及 MinGW gcc 执行，产物为 ../../bin/fasthenry.exe。

```bash
make -f Makefile.mingw -j6 CC=gcc 'CFLAGS=-O2 -DOTHER -DNO_GETHOSTNAME -std=gnu89 -fcommon -Wno-error=implicit-int -Wno-error=implicit-function-declaration -Wno-error=incompatible-pointer-types -Wno-error=int-conversion'
```

- 射频依赖 [openEMS Windows 发行包](https://github.com/thliebig/openEMS-Project/releases/tag/v0.37.0)。按[官方安装说明](https://docs.openems.de/en/stable/install/manual_install.html)核对版本、哈希和 Python ABI。将压缩包解到 $rt/ems，保留 openEMS 目录。建立 Python 3.13 venv 于 $rt/py，在该环境先安装 numpy、h5py、matplotlib，再用下方命令安装同包的两个 wheels。安装器使用隔离虚拟环境，不修改全局 PATH。其他位置可用 OPENEMS_INSTALL_PATH 指向含 DLL 的目录。
```powershell
& $py -m pip install --no-index --find-links "$env:OPENEMS_INSTALL_PATH/python" openEMS
```
- CLI 可通过 LCEDA_CLI 指定。完整绘图验证使用 HALF_OFFLINE。ONLINE 仅验证过打开本地空白项目并核对路径与项目 ID，尚未验证完整保存回读。脚本不主动切换模式，仅操作自建本地工程。检查客户端 --help 和 doc api、doc format 后再适配不同版本。4.1.128 原生保存可能省略 PREFERENCE.preferenceConfig 和 PRIMITIVE.display，脚本仅在自建工程关闭后补齐缺失字段并校验。保持记录流末尾无多余换行，否则该版本重开可能漏读最后一个图元。不得对用户的现有工程批量改写。打开项目后等待目标 PCB 出现在工程树，操作前等待文档 ready，避免复用其他窗口。

## Portable entry points

Set ANTENNA_SKILL_HOME to the directory containing SKILL.md and ANTENNA_PY to an absolute interpreter path. By default the tools use the package containing the script and the running Python interpreter. Run doctor.py with that interpreter. Use --profile rf, nfc or eda. Set LCEDA_CLI if the desktop executable cannot be discovered.

Main workflows record status.json in a newly created output directory. Fields are status, exit_code, message and evidence. Check stderr for diagnostics if validation fails before directory creation. Never reuse an output tree.

| Code | Meaning |
|---|---|
| 0 | Operation completed. Check the design metrics separately. |
| 2 | Invalid arguments, missing input or failed preflight. Inspect the message. |
| 3 | No direct candidate passes the band gate. |
| 4 | The feed or numerical stability needs review before placement. |
| Other nonzero | Inspect the tool error and any partial results. |

Status values are ok, missing_input, conflict and tool_error. An existing directory is never updated just to record a failure.

## RevB 报告与本机记录

浏览器直接打开当前源码中的 [assets/sweep.html](../assets/sweep.html)。普通同板报告只用 Python 标准库，可先运行 `python scripts/bench_report.py runs/demo --demo`。若需核对实际工程、原台账或 J1 模型，应一并配置数值复算环境。[文件命名与输出](decision.md)

## Local MCP service

Install the optional Python package `mcp` in the server environment. Start `python mcp/server.py` using a stdio client with ANTENNA_WORKSPACE set to an existing dedicated directory containing only authorized inputs. Use relative paths inside that directory. Keep the source project in a subdirectory. Configure ANTENNA_PY if the solver uses a separate environment.

- Ten tools read inputs without changing them. They are `inspect`, `trace`, `screen`, `sweep`, `sweep_quality`, `pi_sites`, `rf_review`, `bench_decision`, `bench_preflight` and `bench_batches`. `pi_sites` checks the published direct simulation. Omit `profile` for a paired JLCEDA `.eprj3` or `.epro2` check with `rf_review`. Use optional `board` (one-based), `span` and `depth` (mm) only in this mode. For the earlier rule-based check, supply a reviewed profile in the same workspace. For a WS63E .kicad_pcb, supply the paired .kicad_sch as the profile. This check always returns an empty editable list.
- Use `bench_preflight(file="raw/A1.s1p", plane="SMA")` for a per-file review. The server also checks the other RevB files in that directory. Omit the plane if unknown. For separate calibrations, use `bench_batches(files=["day1/revb-evidence.json", "day2.zip"])`. It returns individual decisions and changed conditions without combining the sweeps. [Input and output details](rc.md)
- Use `bench_decision(file="raw/revb-evidence.json")` with the original sweeps and any linked photos beside the record. The server rechecks the files and returns the decision, limits, issue codes and comparison metrics. It omits handwritten identifiers, file digests, raw samples and photo content.
- `solve`, `place`, `joint`, `tune` and `stitch` require a fresh results directory. Keep a separate workspace for each write.
- Review the operation, input hashes, destination and arguments in the trusted host. The service requests a decision through MCP elicitation. It rechecks the plan before execution. Declining the first request leaves the output directory untouched. For joint, decline the second request to retain the simulations without creating a PCB copy. Use `resume_plan="previous/plan.json"` in a fresh workspace to check previous records and solve missing cases. Tool annotations describe intent only.
- If the host cannot ask, save only the returned request object as request.json outside the input project. Review it in a separate interactive terminal with `python scripts/authorize.py WORKSPACE request.json`. Type the displayed challenge once to execute that plan, or press Enter to cancel. Do not delegate the response to the model.
- Use trusted local clients. The service cannot verify that the host actually displayed its approval form. Limit filesystem access separately and retain audit records. The offline evaluator uses fixed local fixtures. It cannot authorize MCP requests.
