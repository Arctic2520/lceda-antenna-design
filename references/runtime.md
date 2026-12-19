# 本机运行条件与迁移

本机使用 Windows 专业版 lceda-pro 4.1.128、Python 3.13、FastHenry 3.0wr、openEMS 0.37.0 和 CSXCAD 0.7.0。技能包只含脚本、配置和说明，二进制运行环境留在本机。迁移时先查目标环境，已有可用安装优先复用。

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

- 射频依赖 [openEMS Windows 发行包](https://github.com/thliebig/openEMS-Project/releases/tag/v0.37.0)。按[官方安装说明](https://docs.openems.de/en/stable/install/manual_install.html)核对版本、哈希和 Python ABI。将压缩包解到 $rt/ems，保留 openEMS 目录。建立 Python 3.13 venv 于 $rt/py，在该环境先安装 numpy、h5py、matplotlib，再用下方命令安装同包的两个 wheels。本机虚拟环境复用已有科学计算包，不修改全局 PATH。其他位置可用 OPENEMS_INSTALL_PATH 指向含 DLL 的目录。
```powershell
& $py -m pip install --no-index --find-links "$env:OPENEMS_INSTALL_PATH/python" openEMS
```
- CLI 可通过 LCEDA_CLI 指定。脚本面向本地或半离线模式。检查客户端 --help 和 doc api、doc format 后再适配不同版本。4.1.128 原生保存可能省略 PREFERENCE.preferenceConfig 和 PRIMITIVE.display，脚本仅在自建工程关闭后补齐缺失字段并校验。保持记录流末尾无多余换行，否则该版本重开可能漏读最后一个图元。不得对用户的现有工程批量改写。打开项目后等待目标 PCB 出现在工程树，操作前等待文档 ready，避免复用其他窗口。
