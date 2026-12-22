"""Inspect, optimize and draw on a verified copy of an existing JLCEDA folder."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from antenna import read, save, verified_case
from matching import review
from optimize import search, domain
from pcb_source import Board, EDGES
from pcb_copy import apply, snapshot, fingerprint
from screening import converged


def verify_run(root, config):
    if read(root / "config.json") != config:
        raise ValueError("工程提取的几何、已有铜层或仿真条件有变化，不能复用。")

    def replay(path, p, _):
        folder, actual, _, result = verified_case(root / path.name)
        if actual != p or not converged(
            (folder / "run.log").read_text(encoding="utf8", errors="replace")
        ):
            raise ValueError("算例参数或终止记录与当前工程不符。")
        return result

    with tempfile.TemporaryDirectory() as temp:
        replayed = search(config, Path(temp) / "run", replay)
    archived = read(root / "optimization.json")
    # Older three-run summaries predate the derived numerical diagnostics.
    comparison = replayed.copy()
    if (
        not config.get("verify_pml")
        and not {"stability", "mismatch_loss_db"} & archived.keys()
    ):
        comparison.pop("stability")
        comparison.pop("mismatch_loss_db")
    if comparison != archived:
        raise ValueError("原始扫频与复核结论不一致。")
    case, _, g, _ = verified_case(root)
    if case.name != replayed["fine"]:
        raise ValueError("所选方案与加密复核不一致。")
    return replayed, g


def report(out, inspection, plan, opt=None, changes=None):
    w, h = inspection["size_mm"]
    names = dict(zip(EDGES, ("上", "右", "下", "左")))
    lines = [
        "# 工程副本检查记录",
        "",
        f"矩形板框 {w:g} × {h:g} mm。以下距离按两层现有铜形的外接矩形计算，包含原有天线。",
        "",
        "| 板边 | 到最近铜形的距离（mm） |",
        "|---|---:|",
    ]
    for edge, v in inspection["edges"].items():
        lines.append(f"| {names[edge]} | {v['strip_mm']:g} |")
    lines += [
        "",
        f"选用{names[plan['edge']]}边。参考地距板边 {plan['available_mm']:g} mm，板边余量 {plan['margin_mm']:g} mm。",
    ]
    if plan["remove"]:
        lines.append(
            f"起始配置与 {len(plan['remove'])} 块旧天线铜形和两个测试端子一一吻合。仅在副本中替换这些铜形，沿用原端子。"
        )
    else:
        lines.append("保留原参考地和走线，计划添加倒 F 天线及两个测试端子。")
    if plan["existing_boxes"]:
        lines.append(
            "已有直线走线及圆形焊盘在仿真中按矩形近似。原工程内的几何形状保持不变。"
        )
    if opt:
        lines += [
            "",
            f"共执行 {opt['solves']} 次全波计算。选中铜形在启用的仿真设置下的带内最差 S11 为 {opt['worst_db']:.2f} dB，门限为 {opt['limit_db']:g} dB。",
        ]
    if opt and "stability" in opt:
        lines.append(
            f"失配损耗（dB）{opt.get('mismatch_loss_db')}。数值稳定性 {opt['stability']}。"
        )
    if changes:
        lines += [
            "",
            f"副本新增 {len(changes['added'])} 条记录，移除 {len(changes['removed'])} 条原天线记录。其他 {changes['preserved_records']} 条原记录保持不变，其中包括 {changes['preserved_lines']} 条原走线。原工程文件校验值未变。",
            "",
            "嘉立创 EDA 专业版已打开副本并核对铜形、板框、走线、焊盘及网络。设计规则检查通过。样板仅提供测试端子，未连接收发器，未加入匹配元件。",
        ]
    else:
        lines += ["", "尚未生成通过验证的副本。"]
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf8")


def run(
    project,
    out,
    config,
    *,
    replace=False,
    edge=None,
    plan_only=False,
    reuse=None,
    legacy=False,
):
    source = project.resolve(strict=True)
    base = source.parent
    out = out.resolve()
    if out.is_relative_to(base) or (reuse and out.is_relative_to(reuse.resolve())):
        raise ValueError("请在源工程和仿真目录之外指定新目录。")
    if project.is_symlink() or project.suffix.lower() != ".eprj3":
        raise ValueError("请提供本地 .eprj3 文件。")
    before = snapshot(base)
    board = Board(source)
    info = board.inspect()
    out.mkdir(parents=True)
    save(out / "inspection.json", info)
    try:
        p, plan = board.prepare(config, replace, edge)
        domain(p)
    except (ValueError, KeyError, TypeError) as error:
        save(out / "blocked.json", {"reason": str(error)})
        from product import audit

        try:
            audit(source, out / "conflicts", config.get("clearance_mm", 8))
        except (ValueError, KeyError, TypeError, IndexError, OSError) as exc:
            save(out / "map_error.json", {"reason": str(exc)})
        raise
    save(out / "plan.json", plan | dict(source_hash=fingerprint(before)))
    save(out / "derived.json", p)
    report(out, info, plan)
    if plan_only:
        return 0
    if reuse:
        root = reuse.resolve(strict=True)
    else:
        root = out / "simulation"
        search(p, root)
        review(root)
    opt, g = verify_run(root, p)
    save(out / "verification.json", opt)
    report(out, info, plan, opt)
    if not opt["passed"]:
        print("直连复核未全部达标，未绘制副本。")
        return 3
    if not legacy and not opt.get("stability", {}).get("converged"):
        print("复核结果不稳定，未绘制副本。")
        return 4
    changes = apply(board, plan, g, out, before)
    from project_view import render

    render(board, out)
    report(out, info, plan, opt, changes)
    print("已核对原工程和副本，DRC 通过。", out / "project" / source.name)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("project", type=Path)
    ap.add_argument("output", type=Path, nargs="?")
    ap.add_argument(
        "--config",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "assets/project_sle.json",
    )
    ap.add_argument("--edge", choices=EDGES)
    ap.add_argument(
        "--legacy-replay",
        action="store_true",
        help="Reproduce the historical band-only placement gate",
    )
    ap.add_argument("--replace-known", action="store_true")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--plan-only", action="store_true")
    group.add_argument("--reuse", type=Path)
    group.add_argument("--inspect", action="store_true")
    args = ap.parse_args()
    from outcome import outcome

    with outcome(None if args.inspect else args.output):
        try:
            if args.inspect:
                print(
                    json.dumps(
                        Board(args.project).inspect(), ensure_ascii=False, indent=2
                    )
                )
                return 0
            if not args.output:
                ap.error("必须指定新输出目录。")
            raise SystemExit(
                run(
                    args.project,
                    args.output,
                    read(args.config),
                    replace=args.replace_known,
                    edge=args.edge,
                    plan_only=args.plan_only,
                    reuse=args.reuse,
                    legacy=args.legacy_replay,
                )
            )
        except (
            KeyError,
            IndexError,
            ValueError,
            TypeError,
            OSError,
            RuntimeError,
            subprocess.SubprocessError,
        ) as exc:
            ap.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
