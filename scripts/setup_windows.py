"""Copy the offline Skill or set up an isolated Windows simulation environment."""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from doctor import BASE, locate_fh, missing_resources

# Upgrade from this checkout even if the active Skill points to an older copy.
ROOT = Path(__file__).resolve().parents[1]

URL = "https://github.com/thliebig/openEMS-Project/releases/download/v0.37.0/openEMS_x64_v0.37.0_msvc.zip"
SHA = "e4f14fd6e9be7d0c1fd9c244768c21c1c2b62b8aa81f08253ebf6e06040cda5a"
FH_COMMIT = "06c2ab71f7aca3a0a5bf0485fdf4cc072728e3a9"


SKILL_FOLDERS = (
    "assets",
    "references",
    "agents",
    "scripts",
    "mcp",
    "examples",
    "LICENSES",
)
SKILL_FILES = ("SKILL.md", "LICENSE", "REUSE.toml")


def install_skill(dest):
    """Stage a self-contained copy next to the destination, then publish it."""
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f"{dest} exists. Back up and update deliberately.")
    target = dest.resolve()
    if any(
        target.is_relative_to((ROOT / folder).resolve()) for folder in SKILL_FOLDERS
    ):
        raise ValueError(
            "Choose a destination outside the bundled resource directories."
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / "skill"
        for folder in SKILL_FOLDERS:
            shutil.copytree(
                ROOT / folder,
                staged / folder,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
            )
        for name in SKILL_FILES:
            shutil.copy2(ROOT / name, staged)
        missing = missing_resources(staged)
        if missing:
            raise ValueError("Missing Skill resources: " + ", ".join(missing))
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"{target} exists. Choose a new directory.")
        staged.rename(target)


def ems_bundle(base, archive):
    home = base / "ems" / "openEMS"
    if (home / "openEMS.exe").is_file():
        return home
    if (base / "ems").exists():
        raise RuntimeError("Incomplete ems folder. Choose another --root.")
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        folder = Path(tmp)
        if not archive:
            print("Downloading openEMS 0.37.0 from GitHub", flush=True)
            archive = folder / "openems.zip"
            with (
                urllib.request.urlopen(URL, timeout=90) as resp,
                archive.open("wb") as out,
            ):
                shutil.copyfileobj(resp, out)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA:
            raise ValueError("Unexpected openEMS SHA-256. Archive not installed.")
        with zipfile.ZipFile(archive) as z:
            z.extractall(folder / "ems")
        if not (folder / "ems/openEMS/openEMS.exe").is_file():
            raise ValueError("Unexpected archive layout")
        (folder / "ems").rename(base / "ems")
    return home


def build_fh(base, msys):
    gcc = msys / "ucrt64/bin/gcc.exe"
    make = msys / "usr/bin/make.exe"
    if not (gcc.is_file() and make.is_file() and shutil.which("git")):
        raise RuntimeError(
            "Install Git, MSYS2 make and UCRT64 gcc or provide FASTHENRY. See references/runtime.md."
        )
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        src = Path(tmp) / "src"
        subprocess.run(
            [
                "git",
                "clone",
                "--quiet",
                "--no-checkout",
                "--single-branch",
                "--branch",
                "WRCad",
                "https://github.com/ediloren/FastHenry2.git",
                str(src),
            ],
            check=True,
            timeout=240,
        )
        subprocess.run(
            ["git", "checkout", "--quiet", "--detach", FH_COMMIT], cwd=src, check=True
        )
        code = src / "src/fasthenry"
        with (code / "resusage.h").open("a", encoding="ascii") as f:
            f.write(
                "\n#ifdef OTHER\n#include <time.h>\n#define SRWSECONDS static double srw_seconds(void){return (double)clock()/CLOCKS_PER_SEC;}\n#endif\n"
            )
        env = dict(os.environ)
        env["PATH"] = os.pathsep.join([str(gcc.parent), str(make.parent), env["PATH"]])
        flags = "-O2 -DOTHER -DNO_GETHOSTNAME -std=gnu89 -fcommon -Wno-error=implicit-int -Wno-error=implicit-function-declaration -Wno-error=incompatible-pointer-types -Wno-error=int-conversion"
        subprocess.run(
            [str(make), "-f", "Makefile.mingw", "-j4", "CC=gcc", "CFLAGS=" + flags],
            cwd=code,
            env=env,
            check=True,
            timeout=300,
        )
        shutil.copy2(src / "bin/fasthenry.exe", base / "fasthenry.exe")


def setup(args):
    base = args.root.resolve()
    if os.name != "nt" or sys.version_info[:2] != (3, 13) or sys.maxsize <= 2**32:
        raise RuntimeError(
            "Use Windows x64 CPython 3.13. For manual setup see references/runtime.md."
        )
    base.mkdir(parents=True, exist_ok=True)
    py = base / "py/Scripts/python.exe"
    if not py.exists():
        if (base / "py").exists():
            raise RuntimeError("Incomplete virtual environment. Choose another --root.")
        subprocess.run([sys.executable, "-m", "venv", str(base / "py")], check=True)
    if not (base / "py/pyvenv.cfg").is_file():
        raise RuntimeError("Expected an isolated venv under py/")

    def run(*argv):
        subprocess.run([str(py), *map(str, argv)], check=True)

    run(
        "-c",
        "import sys;assert sys.version_info[:2]==(3,13) and sys.prefix!=sys.base_prefix",
    )
    run(
        "-m",
        "pip",
        "install",
        "--only-binary=:all:",
        "numpy>=2,<3",
        "matplotlib>=3.9,<4",
        "h5py>=3.11,<4",
    )
    if args.pi:
        run(
            "-m",
            "pip",
            "install",
            "--only-binary=:all:",
            "scikit-rf==2.3.0",
            "shapely==2.2.0",
        )
    if args.profile != "nfc":
        home = ems_bundle(base, args.archive)
        os.environ["OPENEMS_INSTALL_PATH"] = str(home)
        run(
            "-m",
            "pip",
            "install",
            "--no-index",
            "--find-links",
            home / "python",
            "openEMS==0.37.0",
            "CSXCAD==0.7.0",
        )
    if args.profile != "rf":
        exe = base / "fasthenry.exe"
        if args.build_fh and not exe.exists():
            build_fh(base, args.build_fh)
        os.environ["FASTHENRY"] = str(exe) if exe.is_file() else locate_fh()
    for profile in ["rf", "nfc"] if args.profile == "both" else [args.profile]:
        run(ROOT / "scripts/doctor.py", "--profile", profile)
    if args.pi and args.profile != "nfc":
        run(ROOT / "scripts/doctor.py", "--profile", "four-port")
    if args.skill:
        install_skill(args.skill)
    print(f"Python: {py}")
    if base != BASE:
        for key in ("OPENEMS_INSTALL_PATH", "FASTHENRY"):
            if os.getenv(key):
                print(f"$env:{key} = '{os.environ[key]}'")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--pi", action="store_true", help="Add scikit-rf and Shapely for the pi fixture"
    )
    ap.add_argument("--root", type=Path)
    ap.add_argument("--archive", type=Path, help="Previously downloaded official ZIP")
    ap.add_argument(
        "--profile", choices=["rf", "nfc", "both"], help="Solver profile (default: rf)"
    )
    ap.add_argument(
        "--build-fh",
        type=Path,
        metavar="MSYS2_ROOT",
        help="Build the pinned FastHenry source for nfc/both",
    )
    ap.add_argument(
        "--skill",
        type=Path,
        metavar="NEW_DIRECTORY",
        help="Also install the Skill in a new directory",
    )
    ap.add_argument(
        "--skill-only",
        type=Path,
        metavar="NEW_DIRECTORY",
        help="Copy just the Skill and examples without downloading or installing dependencies",
    )
    args = ap.parse_args()
    try:
        if args.skill_only is not None:
            if any(
                (
                    args.skill,
                    args.root,
                    args.profile,
                    args.archive,
                    args.pi,
                    args.build_fh,
                )
            ):
                ap.error(
                    "--skill-only cannot be combined with environment setup options"
                )
            install_skill(args.skill_only)
            print(f"Installed offline Skill in {args.skill_only}")
        else:
            args.root = args.root or BASE
            args.profile = args.profile or "rf"
            setup(args)
    except (
        OSError,
        RuntimeError,
        ValueError,
        subprocess.SubprocessError,
        zipfile.BadZipFile,
    ) as exc:
        sys.exit(f"Setup failed: {exc}")
