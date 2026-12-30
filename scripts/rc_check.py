"""Install an isolated Skill and reproduce the offline RevB checks. No downloads or live board writes."""

import argparse
from datetime import datetime
import importlib.util
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import BadZipFile

from rc_package import PackageError, fingerprint, manifest, validate_package
from setup_windows import ROOT, SKILL_FOLDERS, install_skill
from rc_report import render

ACTIONS = {
    "keep": "keep_link",
    "candidate": "try_series",
    "calibration": "complete_record",
    "motion": "retest",
    "restore": "restore_link",
    "complete": "confirm_trial",
    "partial": "review_match",
    "small": "inconclusive",
    "worse": "reject_trial",
    "drift": "retest",
}
CASES = list(ACTIONS)
TITLE = {
    "archive": "压缩包校验",
    "copy": "独立安装",
    "skill": "运行环境与随包资源",
    "cli": "命令行预检与报告",
    "viewer": "离线网页判断",
    "dom": "网页操作与下载",
    "mcp": "MCP 本地调用与授权",
    "engineering": "工程与仿真回放",
    "stable": "安装和源文件复核",
}
HINTS = {
    "archive": "核对发布的源码 ZIP 和 SHA256SUMS.txt，使用同版源码重新解压。",
    "copy": "请使用完整源码，并在可写的新目录运行。",
    "skill": "请检查 Python 版本、解释器和资源目录。",
    "cli": "请复核同版的脚本、示例和离线扫频页。",
    "viewer": "安装 Node.js 24 后重新运行。仅使用扫频页无需安装 Node.js。",
    "dom": "让 Node.js 能解析 jsdom 27.4.0，详见安装指南。",
    "mcp": "请在当前 Python 环境安装 MCP SDK 并核对工作区权限。",
    "engineering": "在当前 Python 环境安装 NumPy，再复核归档仿真与工程回读。",
    "stable": "请确保源文件和安装副本在检查期间保持不变。",
}


class CheckError(Exception):
    pass


def require(condition, why):
    if not condition:
        raise CheckError(why)


def compare(observed, expected, where=""):
    """Exact keys, types and cases. Float tolerance only for computed numbers."""
    if isinstance(expected, dict):
        require(
            isinstance(observed, dict) and set(observed) == set(expected),
            where + " keys",
        )
        for key, value in expected.items():
            compare(observed[key], value, where + "." + key)
    elif isinstance(expected, list):
        require(
            isinstance(observed, list) and len(observed) == len(expected),
            where + " length",
        )
        for i, item in enumerate(expected):
            compare(observed[i], item, where + f"[{i}]")
    elif type(expected) in (int, float):
        require(
            type(observed) in (int, float)
            and math.isfinite(observed)
            and abs(observed - expected) <= 1e-9,
            where + " value",
        )
    else:
        require(
            type(observed) is type(expected) and observed == expected, where + " value"
        )


def command(root, argv, input_data=None):
    # Do not inherit an active Skill path or any model-provider credentials.
    allowed = {
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "LOCALAPPDATA",
        "APPDATA",
        "HOME",
        "USERPROFILE",
        "TMP",
        "TEMP",
        "TMPDIR",
        "PYTHONPATH",
        "NODE_PATH",
        "LANG",
        "LC_ALL",
        "OPENBLAS_NUM_THREADS",
        "OMP_NUM_THREADS",
        "LD_LIBRARY_PATH",
        "VIRTUAL_ENV",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env.update(
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
        ANTENNA_SKILL_HOME=str(root),
        ANTENNA_PY=sys.executable,
    )
    proc = subprocess.run(
        argv,
        cwd=root,
        env=env,
        input=input_data or "",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if proc.returncode:
        raise CheckError(f"{Path(argv[0]).name} · exit {proc.returncode}")
    return proc.stdout


def run_python(root, script, *args, input_data=None):
    switches = ["-B", "-X", "utf8"]
    if sys.flags.no_site:
        switches.append("-S")
    return command(
        root,
        [sys.executable, *switches, "scripts/" + script, *map(str, args)],
        input_data,
    )


def has_module(name):
    spec = importlib.util.find_spec(name)
    return bool(spec and spec.origin)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def save(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf8",
        newline="\n",
    )


def exercise_cli(root, out):
    cases = {}
    for key, action in ACTIONS.items():
        target = out / "checks" / key
        run_python(root, "bench_preflight.py", target, "--demo", key)
        data = read(target / "preflight.json")
        require(
            data["source"] == "synthetic"
            and not data["assignment"]
            and data["decision"]["action"] == action
            and (target / "index.html").is_file(),
            key + " decision",
        )
        cases[key] = data
    run_python(root, "bench_batches.py", out / "batches", "--demo")
    batches = read(out / "batches/batches.json")
    require(
        batches["source"] == "synthetic"
        and not batches["merged"]
        and batches["status"] == "separate"
        and [b["decision"]["action"] for b in batches["batches"]]
        == ["keep_link", "confirm_trial"],
        "batches",
    )
    run_python(root, "bench_report.py", out / "report", "--demo")
    run_python(root, "bench_verify.py", out / "report/index.html", "--demo")
    run_python(root, "bench_verify.py", out / "report/report.json", "--demo")
    bad = run_python(root, "rc_probe.py", out / "report/report.json")
    require(
        json.loads(bad)
        == {"stale_report": True, "stale_files": True, "originals_unchanged": True},
        "changed inputs",
    )
    return dict(checks=cases, batches=batches)


def check_engineering(root, out):
    run_python(root, "review_examples.py", out / "review")
    review = read(out / "review/review.json")
    selected = review["selection"]
    require(
        selected["replay"]
        and selected["drc"]
        and selected["readback"]
        and selected["source_unchanged"]
        and selected["approval_matches"]
        and selected["selected"] == "c00"
        and not review["provider_calls"]
        and not review["field_solver_run"]
        and not review["live_eda"]
        and not review["measured"]
        and len(review["guards"]) == 2
        and all(not g["ok"] for g in review["guards"]),
        "engineering",
    )
    return f"候选 {selected['selected']}，{selected['verified_cases']} 组仿真记录。已核对归档 DRC、工程回读及两种停止条件。"


def check_install(out, archive=None, checksums=None):
    report = dict(
        schema="revb-offline-check/1",
        status="failed",
        checks=[],
        archive=None,
        source_snapshot=None,
        installed_snapshot=None,
        measured=False,
        solver_runs=0,
        board_writes=0,
        model_requests=0,
        scenarios=[],
        full=False,
        python=sys.version.split()[0],
    )

    def add(key, state, detail):
        report["checks"].append(
            dict(
                key=key,
                name=TITLE[key],
                status=state,
                detail=detail,
                fix=HINTS[key] if state in ("failed", "missing") else "",
            )
        )

    def failure(key, exc):
        msg = (
            str(exc)
            if isinstance(exc, (PackageError, CheckError))
            else type(exc).__name__
        )
        if isinstance(exc, BadZipFile):
            msg = "ZIP 格式或文件校验失败，请重新获取完整压缩包。"
        add(key, "failed", msg)

    root = out / "lceda-antenna-design"
    key = "copy"
    try:
        before = manifest(ROOT)
        report["source_snapshot"] = fingerprint(before)
        if archive:
            key = "archive"
            report["archive"] = validate_package(
                archive, checksums or archive.with_name("SHA256SUMS.txt"), before
            )
            add(key, "passed", f"ZIP 的 SHA-256 和 {len(before)} 份安装文件逐项相符。")
        else:
            add("archive", "not_requested", "从目录安装，未指定待核对的压缩包。")
        key = "copy"
        install_skill(root)
        actual = manifest(root)
        report["installed_snapshot"] = fingerprint(actual)
        require(actual == before, "copy differs from source")
        add(key, "passed", f"新目录内 {len(actual)} 份文件与源文件一致。")
        key = "skill"
        doctor = json.loads(
            run_python(root, "doctor.py", "--profile", "skill", "--json")
        )
        require(doctor["ready"], "environment")
        add(
            key,
            "passed",
            f"Python {report['python']}，安装副本的解释器和入口文件已核对。",
        )
        key = "cli"
        reference = exercise_cli(root, out)
        for k, v in reference["checks"].items():
            d = v["decision"]
            report["scenarios"].append(
                dict(
                    example=k,
                    action=d["action"],
                    status=v["status"],
                    reasons=[i["code"] for i in v["issues"]],
                    peaks=d["peaks"],
                )
            )
        add(
            key,
            "passed",
            "10 种合成扫频、两批独立校准、HTML 与 JSON 原件复算、错配报告和输入变更检查通过。",
        )
    except (
        CheckError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RuntimeError,
        BadZipFile,
        subprocess.SubprocessError,
    ) as exc:
        failure(key, exc)
        return report
    optional = (
        CheckError,
        OSError,
        ValueError,
        KeyError,
        IndexError,
        BadZipFile,
        TypeError,
        RuntimeError,
        subprocess.SubprocessError,
    )
    payload = json.dumps(CASES)
    node = shutil.which("node")
    if node:
        try:
            result = json.loads(command(root, [node, "scripts/rc_viewer.js"], payload))
            compare(result["checks"], reference["checks"], "viewer")
            compare(result["batches"], reference["batches"], "viewer.batches")
            add(
                "viewer",
                "passed",
                "Node.js " + result["node"] + "。10 份清单及分批判断与命令行逐项一致。",
            )
            add(
                "dom",
                "passed" if result["dom"] else "missing",
                "已操作示例、下载和清空按钮，复核导出的清单。"
                if result["dom"]
                else "仅执行网页内的计算脚本。",
            )
        except optional as exc:
            failure("viewer", exc)
            add("dom", "missing", "网页对照未完成。")
    else:
        add("viewer", "missing", "未找到 Node.js。")
        add("dom", "missing", "未运行页面操作测试。")
    if has_module("mcp"):
        try:
            result = json.loads(run_python(root, "rc_mcp.py", input_data=payload))
            compare(result["checks"], reference["checks"], "MCP")
            compare(result["batches"], reference["batches"], "MCP.batches")
            host = result["host"]
            require(
                result["tools"] == 15
                and result["read_only"] == 10
                and len(host["events"]) == 9
                and [e["written"] for e in host["events"]] == [False] * 8 + [True]
                and host["snapshot"] == report["installed_snapshot"]
                and host["originals_unchanged"]
                and host["simulation_label_preserved"]
                and not host["solver_runs"]
                and not host["model_requests"]
                and not host["board_writes"],
                "approval checks",
            )
            save(out / "host.json", host)
            add(
                "mcp",
                "passed",
                f"本机连接 {result['tools']} 个工具，其中 {result['read_only']} 个只读。清单、分批结果及 {len(host['events'])} 个授权事件通过。",
            )
        except optional as exc:
            failure("mcp", exc)
    else:
        add("mcp", "missing", "未找到 Python MCP SDK。")
    if has_module("numpy"):
        try:
            add("engineering", "passed", check_engineering(root, out))
        except optional as exc:
            failure("engineering", exc)
    else:
        add("engineering", "missing", "未找到 NumPy，跳过归档工程计算。")
    try:
        require(manifest(ROOT) == before == manifest(root), "files changed")
        if archive:
            require(
                report["archive"]
                == validate_package(
                    archive, checksums or archive.with_name("SHA256SUMS.txt"), before
                ),
                "archive changed",
            )
        add("stable", "passed", "检查前后，源文件和安装副本的内容一致。")
    except optional as exc:
        failure("stable", exc)
    states = {r["status"] for r in report["checks"]}
    report["status"] = (
        "failed" if "failed" in states else "partial" if "missing" in states else "full"
    )
    report["full"] = report["status"] == "full"
    return report


def build(target, *, archive=None, checksums=None):
    if checksums and not archive:
        raise ValueError("--checksums requires --archive")
    if target.exists() or target.is_symlink():
        raise FileExistsError("Choose a new output folder")
    target = target.resolve()
    if any(target.is_relative_to(ROOT / k) for k in SKILL_FOLDERS):
        raise ValueError("Keep checks outside the Skill resource folders")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / "checked"
        stage.mkdir()
        result = check_install(stage, archive=archive, checksums=checksums)
        save(stage / "check.json", result)
        (stage / "index.html").write_text(render(result), encoding="utf8", newline="\n")
        if target.exists() or target.is_symlink():
            raise FileExistsError("Destination changed during the check")
        stage.rename(target)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "output",
        type=Path,
        nargs="?",
        help="New output directory. Defaults to a new folder under runs.",
    )
    p.add_argument(
        "--archive",
        type=Path,
        help="Also verify an official Skill ZIP against this source tree",
    )
    p.add_argument(
        "--checksums",
        type=Path,
        help="By default use SHA256SUMS.txt alongside the archive",
    )
    p.add_argument(
        "--full",
        action="store_true",
        help="Require NumPy, Node.js, jsdom and MCP checks",
    )
    p.add_argument(
        "--show", action="store_true", help="Windows only. Open the final local report"
    )
    args = p.parse_args()
    folder = args.output or ROOT / "runs" / datetime.now().strftime(
        "rc-%Y%m%d-%H%M%S-%f"
    )
    try:
        report = build(folder, archive=args.archive, checksums=args.checksums)
    except (ValueError, OSError) as exc:
        p.error(str(exc))
    for row in report["checks"]:
        print(f"[{row['status']}] {row['name']}　{row['detail']}")
        if row["fix"]:
            print("  " + row["fix"])
    print(folder.resolve() / "index.html")
    if args.show and os.name == "nt":
        os.startfile(str(folder.resolve() / "index.html"))
    if report["status"] == "failed":
        return 1
    return 2 if args.full and not report["full"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
