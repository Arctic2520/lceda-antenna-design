# 本机运行条件与迁移

本机使用 Windows 专业版 lceda-pro 4.1.128、Python 3.13、FastHenry 3.0wr、openEMS 0.37.0 和 CSXCAD 0.7.0。技能包只含脚本、配置和说明，二进制运行环境留在本机。迁移时先查目标环境，已有可用安装优先复用。

## Windows 快速安装

以下命令在仓库或技能根目录运行。准备 Windows x64、CPython 3.13、可访问 PyPI 和 GitHub 的网络。默认只安装射频环境；嘉立创 EDA 专业版需自行安装并启用 CLI。命令中的 py -3.13 可换成对应 Python 的完整路径。

```powershell
py -3.13 scripts/setup_windows.py
$py = Join-Path $env:LOCALAPPDATA 'CodexAntenna/py/Scripts/python.exe'
& $py scripts/doctor.py --profile rf
& $py scripts/doctor.py --profile eda
```

- 脚本将科学计算包安装到独立环境，从 GitHub 下载固定版 openEMS，解压前比较 SHA-256。下载受阻时用 --archive 指定同一个官方 ZIP，仍需要可用的 Python 包源。已安装的 openEMS 目录会复用。
- 首装技能时追加 `--skill "$env:USERPROFILE/.codex/skills/lceda-antenna-design"`。已有目标目录会中止复制。升级前保留自定义配置备份，换用新目录。
- 只需要 NFC 时用 --profile nfc。可将 FASTHENRY 指向可运行的程序，或安装 Git 和 MSYS2 的 make、mingw-w64-ucrt-x86_64-gcc，再执行 `py -3.13 scripts/setup_windows.py --profile both --build-fh D:/msys64`。替换为本机 MSYS2 根目录。编译只使用下文指定的上游提交。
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
- MCP 的 `pi_sites(file, include_four_port=True)` 只接受随包的 23 mm 直连仿真文件，用 `four_port` 给出独立的四端口数值对照和网格敏感装配。`line_reference` 保留均匀线估算，顶层候选与位号分配留空。默认调用仍使用均匀传输线初筛。两种输出都保留空位号分配，均不启动求解或改板。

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

## Local MCP service

Install the optional Python package `mcp` in the server environment. Start `python mcp/server.py` using a stdio client with ANTENNA_WORKSPACE set to an existing dedicated directory containing only authorized inputs. Use relative paths inside that directory. Keep the source project in a subdirectory. Configure ANTENNA_PY if the solver uses a separate environment.

- inspect, trace, screen, sweep, sweep_quality, pi_sites and rf_review only read inputs. pi_sites checks the published direct simulation. rf_review requires a reviewed profile in the same workspace. solve, place, joint, tune and stitch require a fresh results directory. Keep a separate workspace for each write.
- Review the operation, input hashes, destination and arguments in the trusted host. The service requests a decision through MCP elicitation. It rechecks the plan before execution. Declining the request leaves the output directory untouched. Tool annotations describe intent only.
- If the host cannot ask, save only the returned request object as request.json outside the input project. Review it in a separate interactive terminal with `python scripts/authorize.py WORKSPACE request.json`. Type the displayed challenge once to execute that plan, or press Enter to cancel. Do not delegate the response to the model.
- Use trusted local clients. The service cannot verify that the host actually displayed its approval form. Limit filesystem access separately and retain audit records. The offline evaluator uses fixed local fixtures. It cannot authorize MCP requests.
