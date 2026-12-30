"""Read-only environment checks. Runs without third-party Python packages."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

BASE = Path(os.getenv("LOCALAPPDATA", Path.home() / ".local/share")) / "CodexAntenna"
ROOT = Path(os.environ.get("ANTENNA_SKILL_HOME", Path(__file__).resolve().parents[1]))
PYTHON = Path(os.environ.get("ANTENNA_PY", sys.executable))


def command(argv, timeout=25):
    run = subprocess.run(
        argv,
        capture_output=True,
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return (
        run.returncode,
        (run.stdout + run.stderr).decode("utf8", "replace").strip(),
        run.stdout.decode("utf8", "replace").strip(),
    )


def locate_eda():
    return (
        os.environ.get("LCEDA_CLI")
        or shutil.which("lceda-pro")
        or shutil.which("easyeda-pro")
    )


def locate_fh():
    return (
        os.environ.get("FASTHENRY")
        or shutil.which("fasthenry")
        or str(BASE / "fasthenry.exe")
    )


def missing_resources(root):
    """Check the entry points and data used by the bundled offline examples."""
    required = (
        "SKILL.md",
        "agents/openai.yaml",
        "scripts/README.md",
        "scripts/antenna.py",
        "scripts/doctor.py",
        "scripts/rc_check.py",
        "scripts/rc_check.cmd",
        "scripts/rc_report.py",
        "scripts/rc_mcp.py",
        "scripts/rc_probe.py",
        "scripts/rc_package.py",
        "scripts/rc_viewer.js",
        "scripts/approval_replay.py",
        "scripts/rf_example.py",
        "scripts/toolkit.py",
        "scripts/joint.py",
        "scripts/joint_record.py",
        "scripts/placement_review.py",
        "scripts/selection_plot.py",
        "scripts/review_examples.py",
        "scripts/board_inputs.py",
        "scripts/board_schematic.py",
        "scripts/board_ports.py",
        "scripts/board_geometry.py",
        "scripts/board_return.py",
        "scripts/board_example.py",
        "scripts/board_review.py",
        "scripts/ws63_board.py",
        "scripts/ws63_layout.py",
        "scripts/kicad_flat.py",
        "scripts/pi_convergence.py",
        "scripts/pi_confirm.py",
        "scripts/pi_catalog.py",
        "scripts/bench_check.py",
        "scripts/bench_preflight.py",
        "scripts/bench_review.py",
        "scripts/bench_batches.py",
        "scripts/bench_decision.py",
        "scripts/bench_input.py",
        "scripts/bench_parts.py",
        "scripts/bench_precision.py",
        "scripts/bench_report.py",
        "scripts/bench_verify.py",
        "scripts/bench_archive.py",
        "scripts/bench_reference.py",
        "assets/sweep.html",
        "assets/bench.html",
        "assets/revb.html",
        "scripts/revb_kit.py",
        "scripts/pi_sensitivity.py",
        "examples/v2.0/parts/sensitivity.json",
        "examples/v2.0/parts/catalog.json",
        "examples/v2.0/parts/nominal.json",
        "scripts/pi_resolve.py",
        "scripts/pi_chart.py",
        "mcp/server.py",
        "references/runtime.md",
        "references/rc.md",
        "references/decision.md",
        "assets/rf/ws63-example.json",
        "assets/rf/esp32-c3-example.json",
        "assets/rf/rules.json",
        "assets/rf/ports.json",
        "assets/rf/board-review.html",
        "assets/joint_auto_23mm.json",
        "assets/four-port.html",
        "assets/review.html",
        "assets/rf/ws63e-reference.json",
        "examples/README.md",
        "examples/v1.7/pi/direct.s1p",
        "examples/v1.9/study.json",
        "examples/v2.0/selection/record.json",
        "examples/v2.0/selection/ports.csv",
        "examples/v2.0/selection/overview.svg",
        "examples/v2.0/convergence/study.json",
        *(
            f"examples/v2.0/confirmation/{item}"
            for item in ("plan.json", "loaded.csv", "probes.json", "confirmation.json")
        ),
        *(
            f"examples/v2.0/convergence/{grid}/{item}"
            for grid in ("thirds", "quarters", "fifths")
            for item in (
                "fixture.s4p",
                "comparison.csv",
                "quality.csv",
                "review.json",
                "mesh.json",
                "ports.json",
                "quadrature.json",
                "batch.json",
                "holdout-batch.json",
            )
        ),
        "REUSE.toml",
        "LICENSE",
        "LICENSES/MIT.txt",
        "LICENSES/GPL-3.0-or-later.txt",
        "LICENSES/CC-BY-4.0.txt",
        "LICENSES/CERN-OHL-P-2.0.txt",
    )
    return [
        name
        for name in required
        if not (root / name).is_file() or not (root / name).stat().st_size
    ]


def check(profile):
    rows = []

    def add(name, ok, detail, hint):
        rows.append(dict(name=name, ok=bool(ok), detail=detail, fix="" if ok else hint))

    add(
        "Skill home",
        (ROOT / "scripts/antenna.py").is_file() and (ROOT / "SKILL.md").is_file(),
        str(ROOT),
        "Set ANTENNA_SKILL_HOME to the installed directory",
    )
    add(
        "Interpreter",
        PYTHON.is_file() and PYTHON.resolve() == Path(sys.executable).resolve(),
        str(PYTHON),
        "Run doctor with ANTENNA_PY",
    )
    add(
        "Python",
        sys.version_info >= (3, 10),
        sys.version.split()[0] + " " + sys.executable,
        "Use Python 3.13 x64 for the Windows bundle.",
    )
    if profile in ("skill", "board", "all"):
        missing = missing_resources(ROOT)
        add(
            "Offline resources",
            not missing,
            ", ".join(missing) if missing else "entry points and samples present",
            "Install from a complete source archive into a new directory.",
        )
    if profile in (
        "rf",
        "nfc",
        "all",
        "four-port",
        "native",
        "replay",
        "ws63",
        "board",
    ):
        mods = ["numpy"]
        if profile in ("rf", "nfc", "all", "four-port"):
            mods += ["matplotlib"]
        if profile in ("rf", "all", "four-port"):
            mods += ["h5py", "openEMS", "CSXCAD"]
        if profile == "four-port":
            mods += ["skrf", "skrf.circuit"]
        if profile in ("native", "ws63", "board"):
            mods += ["shapely"]
        probe = """import sys,os
from pathlib import Path
if os.name=='nt':
    folder=os.getenv('OPENEMS_INSTALL_PATH') or str(Path(os.environ['LOCALAPPDATA'])/'CodexAntenna/ems/openEMS')
    if Path(folder).is_dir():
        os.environ['OPENEMS_INSTALL_PATH']=folder
        dll=os.add_dll_directory(folder)
import importlib
for name in sys.argv[1:]:
    m=importlib.import_module(name)
    if name=="shapely" and not hasattr(m,"get_parts"):
        raise ImportError("Need Shapely 2")
    if name=="skrf.circuit" and not hasattr(m,"Circuit"):
        raise ImportError("Need scikit-rf Circuit")
    print(name,getattr(m,'__version__','loaded'))
"""
        try:
            rc, msg, _ = command([sys.executable, "-B", "-c", probe, *mods], 60)
            add(
                "Python modules",
                rc == 0,
                msg.replace("\r", "")
                if not rc
                else msg.splitlines()[-1]
                if msg
                else str(rc),
                'Install "numpy>=2.1,<3" "shapely>=2,<3" with this Python interpreter.'
                if profile == "board"
                else "Use scripts/setup_windows.py --pi or install the optional packages in references/four-port.md."
                if profile in ("native", "four-port", "ws63")
                else "Run the setup command, then use its Python. Check OPENEMS_INSTALL_PATH and matching wheels.",
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            add(
                "Python modules",
                False,
                str(exc),
                "Check Python and shared library paths.",
            )
    if profile in ("nfc", "all"):
        exe = locate_fh()
        try:
            _, msg, _ = command([exe, "-h"])
            add(
                "FastHenry",
                "fasthenry" in msg.lower(),
                exe
                + " "
                + next((t for t in msg.splitlines() if "version" in t.lower()), ""),
                "Check the FastHenry binary and runtime libraries.",
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            add(
                "FastHenry",
                False,
                f"{exe} {exc}",
                "Set FASTHENRY to a working executable. See references/runtime.md.",
            )
    if profile in ("eda", "native", "all"):
        exe = locate_eda()
        try:
            if not exe:
                raise FileNotFoundError("lceda-pro")
            rc, msg, _ = command([exe, "--help"])
            add(
                "CLI",
                not rc and "invoke" in msg and "format" in msg,
                exe + " " + next((x for x in msg.splitlines() if "Pro 4." in x), ""),
                "Set LCEDA_CLI to the supported desktop Pro executable.",
            )
            for args in (["doctor"], ["mode", "query"]):
                rc, _, out = command([exe, *args])
                data = json.loads(out)
                if rc or not data.get("ok"):
                    raise ValueError(data.get("error", {}).get("message", "CLI error"))
                value = data["value"]
                if args[0] == "doctor":
                    live = value.get("connected")
                    add(
                        "Bridge",
                        not live or value.get("versionMatch") is True,
                        "connected" if live else "idle (headless open supported)",
                        "Close conflicting versions before opening another session.",
                    )
                else:
                    add(
                        "Local projects",
                        value.get("mode") in ("HALF_OFFLINE", "OFFLINE", "ONLINE"),
                        str(value.get("mode")),
                        "Check CLI run mode. Only local file paths will be opened.",
                    )
        except (ValueError, KeyError, OSError, subprocess.TimeoutExpired) as exc:
            add(
                "EDA",
                False,
                str(exc),
                "Install JLCEDA Pro or set LCEDA_CLI. Simulation works independently.",
            )
    return {"profile": profile, "ready": all(row["ok"] for row in rows), "checks": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile",
        choices=[
            "skill",
            "rf",
            "nfc",
            "eda",
            "native",
            "replay",
            "four-port",
            "ws63",
            "board",
            "all",
        ],
        default="all",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = check(args.profile)
    if args.json:
        print(json.dumps(report, ensure_ascii=True, indent=2))
    else:
        for r in report["checks"]:
            print("[OK]" if r["ok"] else "[FAIL]", r["name"], r["detail"])
            if r["fix"]:
                print("  ->", r["fix"])
    return 0 if report["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
