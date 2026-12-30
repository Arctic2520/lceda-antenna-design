"""Allowlisted operations shared by the local MCP server and evaluation runner."""

import os
from pathlib import Path
import subprocess
import sys
import math
import hashlib
import json
from bench_session import validate
from antenna import read
from tune import touchstone
from screening import plan
from product import board_data, project_digest


def inspect_data(path, profile=None, *, depth=8):
    return board_data(path, depth, profile.get("source") if profile else None, profile)


def _acquisition(root, file, *, batch=False):
    """Accept only an explicit sweep, evidence file or original ZIP in this workspace."""
    from bench_input import EVIDENCE, LOADS
    from bench_decision import SLOTS

    if not isinstance(file, str) or not file:
        raise ValueError("Missing local input")
    relative = Path(file)
    if relative.anchor or ".." in relative.parts:
        raise ValueError("Use a local workspace file")
    root = Path(root).resolve(strict=True)
    path = root
    for part in relative.parts:
        path /= part
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise ValueError("Linked input")
    path = checked(root, file)
    if path.suffix.lower() == ".zip":
        return path
    if path.name.lower() == EVIDENCE or (
        not batch
        and path.stem.upper() in (*SLOTS, *LOADS)
        and path.suffix.lower() == ".s1p"
    ):
        return path.parent
    raise ValueError("Use original RevB records")


def review_files(root, file=None, *, plane=None, scenario=None):
    from bench_preflight import preflight, ERRORS

    try:
        folder = None if file is None else _acquisition(root, file)
        return preflight(folder, plane=plane, scenario=scenario)
    except ERRORS:
        raise ValueError(
            "Check the local RevB inputs or choose one synthetic case"
        ) from None


def review_batches(root, files=None, *, demo=False):
    from bench_batches import MAX_BATCHES, review
    from bench_preflight import ERRORS

    try:
        if files is None and demo is True:
            return review(demo=True)
        if (
            demo is not False
            or not isinstance(files, list)
            or not 2 <= len(files) <= MAX_BATCHES
        ):
            raise ValueError("Choose original batches")
        return review([_acquisition(root, f, batch=True) for f in files])
    except ERRORS:
        raise ValueError(
            "Use 2–8 relative RevB records or private ZIPs, or choose the demonstration alone"
        ) from None


def execute(root, op, file, *, profile=None, depth=8, board=None, span=14):
    root = Path(root).resolve(strict=True)
    if op == "bench_decision":
        from bench_input import EVIDENCE, capture

        try:
            record = checked(root, file)
            if record.name.lower() != EVIDENCE or (root / file).is_symlink():
                raise ValueError("Expected a local acquisition record")
            run = capture(record.parent)
        except (
            KeyError,
            TypeError,
            ValueError,
            OSError,
            ArithmeticError,
            RecursionError,
        ):
            # Keep workstation paths, identifiers and untrusted text out of model context.
            raise ValueError(
                "Check revb-evidence.json against the original sweeps and photo hashes locally"
            ) from None
        public = run.decision.copy()
        if public["candidate"]:
            public["candidate"] = public["candidate"].copy()
            public["candidate"].pop("study_sha256", None)
        return dict(
            plane=run.board.summary["plane"],
            band_mhz=[2402, 2480],
            project_verified=False,
            **public,
        )
    if op == "rf_review" and profile is None:
        from board_review import for_tool

        return for_tool(root, file, board=board, depth=depth, span=span)
    p = checked(root, file)
    if op == "rf_review" and p.suffix.lower() == ".kicad_pcb":
        from ws63_board import review

        paired = checked(root, profile)
        result, _ = review(p, paired)
        return dict(ok=False, reason="ws63e_reference_only", **result)
    if op in ("inspect", "trace", "rf_review"):
        if p.suffix.lower() not in (".epro", ".epro2", ".eprj3"):
            raise ValueError("Unsupported board")
        if p.suffix.lower() == ".eprj3" and any(
            q.is_symlink() or getattr(q, "is_junction", lambda: False)()
            for q in p.parent.rglob("*")
        ):
            raise ValueError("Linked project")
        if op == "rf_review":
            cfg = read(checked(root, profile))
            if not isinstance(cfg, dict) or not cfg.get("rule"):
                raise ValueError("Expected a reviewed radio rule")
            before = project_digest(p)
            boards = inspect_data(p, cfg)
            if len(boards) != 1 or project_digest(p) != before:
                raise ValueError("Expected one stable PCB")
            return dict(project_sha256=before, **boards[0]["interface_check"])
        boards = inspect_data(p, depth=depth)
        if op == "trace":
            if any(d.get("inspection_error") for d in boards):
                raise ValueError(
                    "Select one PCB with a supported contour before tracing"
                )
            return [d["rf_paths"] for d in boards]
        return [
            dict(
                pcb_index=d["pcb_index"],
                project_sha256=d["project_sha256"],
                inspection_error=d.get("inspection_error"),
                method=d["method"],
                depth_mm=d["depth_mm"],
                frame=d["frame"],
                edges=d["edges"],
                unresolved=d["unresolved"],
                unresolved_items=d["unresolved_items"],
                geometry_check=d["geometry_check"],
                size_mm=d["size_mm"],
                **({"bridges": d["bridges"]} if d.get("bridges") else {}),
                **(
                    {"interface_check": d["interface_check"]}
                    if "interface_check" in d
                    else {}
                ),
                **({"ws63_ports": d["ws63_ports"]} if "ws63_ports" in d else {}),
                modules=d["modules"],
                conflicts=[x["id"] for x in d["items"] if "top" in x["edges"]],
            )
            for d in boards
        ]
    if op == "screen":
        if p.suffix.lower() != ".json":
            raise ValueError("Expected configuration")
        cfg = read(p)
        if cfg.get("type") == "nfc":
            raise ValueError("RF only")
        return plan(cfg, cfg.pop("scan", {}))
    if op == "sweep_quality":
        from sweep_check import inspect

        if p.suffix.lower() != ".s1p":
            raise ValueError("Expected S1P")
        return inspect(p)
    if op in ("pi_sites", "pi_compare", "pi_terminal"):
        from line_screen import screen
        from tune import window

        reference = Path(__file__).resolve().parents[1] / "examples/v1.7/pi/direct.s1p"
        if p.suffix.lower() != ".s1p" or p.read_bytes().replace(
            b"\r\n", b"\n"
        ) != reference.read_bytes().replace(b"\r\n", b"\n"):
            raise ValueError("Use only the bundled 23 mm J1 simulation")
        _, rows = window(p, 2402, 2480)
        data = dict(
            kind="simulation",
            model="uniform_lossless_line",
            assignment={},
            candidates=screen(rows, -10),
        )
        if op in ("pi_compare", "pi_terminal"):
            if op == "pi_terminal":
                from pi_convergence import summary

                four_port = summary(reference.parents[2] / "v2.0/convergence")
            else:
                from pi_stability import reference_summary

                four_port = reference_summary(reference.parents[2] / "v1.9")
            # A transmission-line estimate and an independent loaded solve use
            # different launch models. Never merge their rankings.
            return dict(
                kind="simulation",
                model="fixture_comparison",
                use=four_port["use"],
                measured=False,
                assignment={},
                candidates=[],
                line_reference=data,
                four_port=four_port,
            )
        return data
    if op == "sweep":
        if p.suffix.lower() != ".s1p":
            raise ValueError("Expected s1p")
        ref, points = touchstone(p)
        return dict(
            reference_ohm=ref,
            first_mhz=points[0][0],
            last_mhz=points[-1][0],
            samples=len(points),
        )
    raise ValueError("Read-only tools cannot launch a job")


def checked(root, name):
    if not isinstance(name, str) or Path(name).is_absolute():
        raise ValueError("Use relative paths")
    p = (root / name).resolve(strict=True)
    if not p.is_file() or not p.is_relative_to(root):
        raise ValueError("Outside workspace")
    return p


def prepare(
    root,
    op,
    file,
    *,
    config=None,
    manifest=None,
    segments=None,
    plane=None,
    lo=2402,
    hi=2480,
    draw=False,
    fixture=False,
    resume_plan=None,
):
    root = Path(root).resolve(strict=True)
    if resume_plan is not None and op != "joint":
        raise ValueError("Recovery is supported on joint only")
    dest = root / "results"
    if (
        dest.exists()
        or dest.is_symlink()
        or getattr(dest, "is_junction", lambda: False)()
    ):
        raise FileExistsError("Use a fresh workspace")
    p = checked(root, file)
    files = {p}
    args = [p, dest]
    solves = 0
    builtin = None
    script = {
        "solve": "antenna",
        "place": "select_antenna",
        "joint": "joint",
        "tune": "tune",
        "stitch": "stitch",
    }[op]
    if op in {"place", "joint"}:
        if p.suffix.lower() != ".eprj3" or p.parent == root:
            raise ValueError("Use a nested folder project")
        for item in p.parent.rglob("*"):
            if item.is_symlink() or getattr(item, "is_junction", lambda: False)():
                raise ValueError("Linked project")
            if item.is_file():
                files.add(item)
        if op == "joint":
            cfg = checked(root, config)
            files.add(cfg)
            c = read(cfg)
            n = len(c["structures"]) * len(c["edges"]) * len(c["offsets_mm"])
            if not 1 <= n <= 96:
                raise ValueError("Invalid search grid")
            from joint import candidates, variations
            from pcb_source import Board

            possible, rejected = candidates(Board(p), c)
            solves = sum(
                len(group)
                for _, _, model, _ in possible
                for group in variations(model, c)
            )
            # Do not authorize unknown geometry during the solver request.
            args = [p, cfg, dest]
            if resume_plan is not None:
                from pcb_copy import snapshot, fingerprint

                archive = checked(root, resume_plan)
                prior = archive.parent
                if (
                    archive.name != "plan.json"
                    or prior == root
                    or prior.is_relative_to(p.parent)
                    or p.parent.is_relative_to(prior)
                    or cfg.is_relative_to(prior)
                    or read(archive)
                    != dict(
                        source_hash=fingerprint(snapshot(p.parent)),
                        config=c,
                        viable=[label for label, *_ in possible],
                        rejected=rejected,
                    )
                ):
                    raise ValueError(
                        "Use the matching plan.json in a separate recovery folder"
                    )
                for item in prior.rglob("*"):
                    if (
                        item.is_symlink()
                        or getattr(item, "is_junction", lambda: False)()
                    ):
                        raise ValueError("Linked recovery files")
                    if item.is_file() and item.suffix.lower() in {
                        ".json",
                        ".log",
                        ".csv",
                        ".s1p",
                    }:
                        files.add(item)
                args.extend(["--resume", prior])
        else:
            library = (
                Path(__file__).resolve().parents[1] / "assets/nearlink_candidates.json"
            )
            builtin = hashlib.sha256(library.read_bytes()).hexdigest()
            solves = sum(
                c["optimization"]["max_trials"] + 2 + int(bool(c.get("verify_pml")))
                for c in read(library)
            )
            args += ["--draw"] + (["--rank", "legacy"] if fixture else [])
    elif op == "solve":
        solves = sum(r["status"] == "eligible" for r in execute(root, "screen", file))
    elif op == "tune":
        if not 0 < lo < hi or not math.isfinite(hi):
            raise ValueError("Check band")
        execute(root, "sweep", file)
        if fixture:
            plane = "published input"
        else:
            m = checked(root, manifest)
            files.add(m)
            plane = validate(m, p)["plane"]
            args += ["--manifest", m]
        args += ["--band", lo, hi, "--plane", plane, "--kind", "measurement"]
    elif op == "stitch":
        if (
            not segments
            or not 1 <= len(segments) <= 15
            or plane not in ("SMA", "J1", "bare_load")
        ):
            raise ValueError("Confirm calibration plane and ordered segments")
        rest = [checked(root, n) for n in segments]
        files.update(rest)
        args = [dest, p, *rest, "--plane", plane]
    inputs = {
        q.relative_to(root).as_posix(): hashlib.sha256(q.read_bytes()).hexdigest()
        for q in sorted(files)
    }
    if builtin:
        inputs["@built-in/nearlink_candidates.json"] = builtin
    return dict(
        solves_upper_bound=solves,
        operation=op,
        **({"review_copper": bool(draw)} if op == "joint" else {}),
        script=script,
        arguments=list(map(str, args)),
        destination=str(dest),
        inputs=inputs,
        digest=hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest(),
    )


def approved(root, job, **request):
    if prepare(root, **request) != job:
        raise ValueError("Plan changed since confirmation")
    return _run(job)


def placement_job(root, job):
    from pcb_copy import snapshot, fingerprint
    from placement_review import approval_details, digest, file_sum

    root = Path(root).resolve(strict=True)
    if job["operation"] != "joint" or not job.get("review_copper"):
        raise ValueError("No placement requested")
    source, cfg, review = map(Path, job["arguments"][:3])
    target = root / "placed"
    if (
        review != root / "results"
        or review.resolve(strict=True) != review
        or not source.resolve(strict=True).is_relative_to(root)
        or not cfg.resolve(strict=True).is_relative_to(root)
        or target.exists()
        or target.is_symlink()
        or target.is_junction()
    ):
        raise ValueError("Keep the review and the new copy in the current workspace")
    manifest = snapshot(review)
    for key, sha in job["inputs"].items():
        if file_sum(checked(root, key)) != sha:
            raise ValueError("Source or configuration changed since solver approval")
    preview = read(review / "preview.json")
    decision = read(review / "decision.json")
    token = preview["approval_sha256"]
    summary = approval_details(preview)
    if (
        decision["stage"] != "pending"
        or decision["confirmation"] != summary
        or read(review / "status.json")["exit_code"] != 0
        or digest({k: v for k, v in preview.items() if k != "approval_sha256"}) != token
        or fingerprint(snapshot(source.parent)) != preview["source_sha256"]
        or file_sum(cfg) != preview["config_file_sha256"]
    ):
        raise ValueError("Recheck the approval preview")
    return dict(
        operation="place_reviewed",
        script="joint",
        solves_upper_bound=0,
        destination=str(target),
        review=str(review / "index.html"),
        summary=summary,
        review_sha256=fingerprint(manifest),
        arguments=list(
            map(
                str,
                [
                    source,
                    cfg,
                    target,
                    "--replay",
                    review,
                    "--draw",
                    "--confirm-preview",
                    token,
                ],
            )
        ),
    )


def decline_placement(root, job, proposal, result):
    """Keep field evidence and explicitly close the pending placement request."""
    from pcb_source import Board
    from placement_review import publish
    from antenna import save

    if placement_job(root, job) != proposal:
        raise ValueError("Review changed before cancellation")
    source, _, folder = map(Path, job["arguments"][:3])
    decision = read(folder / "decision.json")
    publish(
        folder,
        Board(source),
        read(folder / "plan.json"),
        decision["solves_upper_bound"],
        "declined",
        read(folder / "ranking.json"),
        read(folder / "preview.json"),
        mode=decision["mode"],
    )
    status = dict(
        read(folder / "status.json"),
        status="declined",
        message="Simulation retained. No PCB copy created.",
    )
    save(folder / "status.json", status)
    return {
        **result,
        **status,
        "decision": read(folder / "decision.json"),
        "review": proposal["review"],
    }


def place_reviewed(root, job, proposal):
    if placement_job(root, job) != proposal:
        raise ValueError("Preview changed since confirmation")
    return _run(proposal)


def _run(job):
    dest = Path(job["destination"])
    script = job["script"]
    proc = subprocess.run(
        [
            os.environ.get("ANTENNA_PY", sys.executable),
            "-B",
            str(Path(__file__).with_name(script + ".py")),
            *job["arguments"],
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=7200,
    )
    answer = (
        read(dest / "status.json")
        if (dest / "status.json").is_file()
        else dict(status="tool_error", exit_code=proc.returncode)
    )
    for key in ("tuning", "ranking", "selection", "segments", "decision"):
        if (dest / (key + ".json")).is_file():
            answer[key] = read(dest / (key + ".json"))
    return answer
