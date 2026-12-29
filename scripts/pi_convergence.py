"""Recheck every pair of three preselected terminal grids on the 23 mm pi board."""

import argparse
import hashlib
from itertools import combinations
from pathlib import Path

import pi_extract
from antenna import read, save
from outcome import outcome, notice
from pi_extract import HOLDOUT, JOBS, PORTS, STATES, digest, gaps
from pi_faces import dielectric, probes
from pi_network import LIMIT_DB, MAX_ERROR_DB, RECIPROCITY_LIMIT, PASSIVITY_LIMIT
from pi_refine import terminal_grid
from pi_replay import check_numeric, replay, replay_circuits, valid_digest
from pi_stability import contrast
from pi_workflow import inventory, separate

GRIDS = ("thirds", "quarters", "fifths")
ARCHIVE = (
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
FALLBACK = "per_assembly_fullwave"


def plan():
    return dict(
        board="manual_v17",
        kind="simulation",
        measured=False,
        mesh=36,
        width_mm=0.8,
        sampling="face",
        local_refine=True,
        feed_model="raised",
        er=4.3,
        height_mm=1,
        tan_delta=0.018,
        boundary="PML_8",
        reference_ohm=50,
        band_mhz=[2402, 2480],
        points=81,
        end_db=-80,
        grids=list(GRIDS),
        drives=list(PORTS),
        assemblies=STATES,
        holdout=HOLDOUT,
        jobs_per_grid=len(JOBS) + 1,
        cases=len(GRIDS) * (len(JOBS) + 1),
        limit_db=LIMIT_DB,
        max_change_db=MAX_ERROR_DB,
        reciprocity_below=RECIPROCITY_LIMIT,
        singular_value_at_most=PASSIVITY_LIMIT,
        ranking="all four controls, both methods",
        comparisons="every pair, controls and independent holdout",
        search=dict(
            sites=list(PORTS[1:]),
            min_pf=0.3,
            max_pf=3.0,
            step_pf=0.1,
            offsets_pf=[-0.1, 0, 0.1],
            score="worst of all grids and tolerances",
        ),
    )


def groups():
    return {
        prefix + name: dict(control=name, cases=list(cases))
        for name in GRIDS
        for prefix, cases in (("", JOBS), ("h", ("holdout",)))
    }


def audit(root, *, partial=False):
    """Check a campaign before starting another solve, including late batches."""
    layout = groups()
    if read(root / "plan.json") != plan():
        raise ValueError("Grid plan differs from the current protocol")
    found = inventory(root, partial=partial, groups=layout)
    for name, group in layout.items():
        header = root / name / "batch.json"
        if header.is_file():
            batch = read(header)
            if batch != dict(
                mesh=36,
                width_mm=0.8,
                sampling="face",
                local_refine=True,
                mesh_control=group["control"],
                runs=batch["runs"],
            ):
                raise ValueError("Unexpected campaign batch " + name)
        for case in group["cases"]:
            key = name + "/" + case
            if key in found:
                config = read(root / key / "input.json")
                if config.get("mesh_control") != group["control"]:
                    raise ValueError("Mismatched terminal grid " + key)
    return found


def solve(out, jobs=1, source=None):
    separate(source, out)
    if jobs not in (1, 2):
        raise ValueError("Use one or two concurrent drives")
    previous = audit(source, partial=True) if source else {}
    out.mkdir(parents=True)
    save(out / "plan.json", plan())
    for name, group in groups().items():
        prior = any(name + "/" + c in previous for c in group["cases"])
        print("Checking", name, flush=True)
        with outcome(out / name):
            pi_extract.run(
                out / name,
                mesh=36,
                width=0.8,
                jobs=jobs,
                sampling="face",
                fine=True,
                holdout=group["cases"] == ["holdout"],
                resume=source / name if prior else None,
                control=group["control"],
            )
    verified = audit(out)
    if any(verified[k] != sha for k, sha in previous.items()):
        raise ValueError("Previously checked raw record changed")
    added = [key for key in verified if key not in previous]
    save(
        out / "inventory.json",
        dict(manifests=verified, reused=list(previous), solved=added),
    )
    return dict(reused=len(previous), solved=len(added))


def progress(fields):
    """List completed manifests. Full probe verification occurs on reuse or review."""
    found = audit(fields, partial=True)
    remaining = [
        name + "/" + case
        for name, group in groups().items()
        for case in group["cases"]
        if name + "/" + case not in found
    ]
    return dict(indexed=len(found), total=plan()["cases"], pending=remaining)


def inputs(fields, pairs, out):
    if fields:
        if any(pairs.values()):
            raise ValueError("Use --fields alone or provide all three batch pairs")
        separate(fields, out)
        audit(fields)
        return {k: (fields / k, fields / ("h" + k)) for k in GRIDS}
    if not all(pairs.values()):
        raise ValueError("Specify --fields or the three main and holdout pairs")
    return pairs


def canonical_copy(source, target):
    raw = source.read_bytes()
    target.write_bytes(raw.replace(b"\r\n", b"\n"))


def solver_hash(file, expected):
    # The solver writes native line endings. Git examples use LF everywhere.
    raw = file.read_bytes()
    return b"\r" not in raw and any(
        hashlib.sha256(candidate).hexdigest() == expected
        for candidate in (raw, raw.replace(b"\n", b"\r\n"))
    )


def check_archive(folder, name):
    """Verify identity and reconstruct the probe plan using the exported grid."""
    data = read(folder / "review.json")
    if name not in GRIDS or data.get("mesh_control") != name:
        raise ValueError("Expected separate terminal grid " + name)
    if (
        data.get("mesh") != 36
        or data.get("local_refine") is not True
        or data.get("width_mm") != 0.8
        or data.get("sampling") != "face"
        or "holdout" not in data
        or "component" in data
        or not data.get("openems")
        or data["openems"] == "unknown"
    ):
        raise ValueError("Missing matched sheet-port review or holdout")
    hashes = {}
    for filename, source, cases in [
        ("batch.json", data, JOBS),
        ("holdout-batch.json", data["holdout"], ("holdout",)),
    ]:
        batch = read(folder / filename)
        if (
            not solver_hash(folder / filename, source["batch_sha256"])
            or batch
            != {
                key: data[key]
                for key in (
                    "mesh",
                    "sampling",
                    "local_refine",
                    "mesh_control",
                    "width_mm",
                )
            }
            | {"runs": batch["runs"]}
            or set(batch["runs"]) != set(cases)
            or not all(valid_digest(v) for v in batch["runs"].values())
        ):
            raise ValueError("Invalid raw batch index " + name)
        hashes.update(batch["runs"])
    grid = read(folder / "mesh.json")
    detail = terminal_grid(grid, name)
    if (
        not solver_hash(folder / "mesh.json", data["mesh_sha256"])
        or data["grid"] != detail["grid"]
    ):
        raise ValueError(
            "Mesh dimensions or coordinates differ from the archived solve"
        )
    faces = read(folder / "ports.json")
    expected = {
        "J1": ["z", [7.25, 17.25, -1.8], [7.75, 17.5, -1]],
        **{k: list(v) for k, v in gaps(0.8).items()},
    }
    if faces != expected:
        raise ValueError("Unexpected terminal position, polarity or aperture")
    probe_map = {key: probes(grid, key, faces[key]) for key in PORTS}
    if probe_map != read(folder / "quadrature.json"):
        raise ValueError("Archived probe integration does not follow the grid")
    if data["cell"] != {key: dielectric(faces[key], probe_map[key]) for key in PORTS}:
        raise ValueError("Unloaded cell is not the one used by the saved probes")
    result = replay(folder)
    return data, result, detail, hashes


def compare_grids(records):
    """A same-grid match does not establish a mesh-stable decision."""
    if set(records) != set(GRIDS) or any(
        not v.get("holdout") for v in records.values()
    ):
        raise ValueError("All three preselected grids and holdouts are required")
    failures = []
    pairs = {}
    same_grid = {}
    for name in GRIDS:
        run = records[name]
        failed = [k for k, passed in run["gates"].items() if not passed]
        if (run["method"] != "circuit" or not run["holdout"]["passed"]) and not failed:
            raise ValueError("Inconsistent per-grid decision")
        failures.extend(f"{name}.{reason}" for reason in failed)
        same_grid[name] = dict(
            cases=run["cases"],
            holdout=run["holdout"],
            gates=run["gates"],
            quality=run["quality"],
            circuit_order=run["circuit_order"],
            fullwave_order=run["fullwave_order"],
        )
    for x, y in combinations(GRIDS, 2):
        descriptor = x + "_" + y
        a, b = records[x], records[y]
        pair = contrast(a, b)
        for method, values in pair.items():
            u, v = [r["holdout"][method + "_db"] for r in (a, b)]
            # The holdout has no place in the ordering of the four design controls.
            values["holdout"] = dict(
                delta_db=v - u, same_verdict=(u <= LIMIT_DB) == (v <= LIMIT_DB)
            )
            if not values["same_order"]:
                failures.append(f"{descriptor}.{method}.order")
            for case, item in {**values["cases"], "holdout": values["holdout"]}.items():
                prefix = f"{descriptor}.{method}.{case}."
                if not item["same_verdict"]:
                    failures.append(prefix + "verdict")
                if abs(item["delta_db"]) > MAX_ERROR_DB:
                    failures.append(prefix + "spread")
        pairs[descriptor] = pair
    return dict(
        policy=plan(),
        runs=same_grid,
        comparisons=pairs,
        failed_checks=failures,
        max_reconstruction_error_db=max(
            item["error_db"]
            for r in records.values()
            for item in [*r["cases"].values(), r["holdout"]]
        ),
        max_cross_grid_change_db=max(
            abs(q["delta_db"])
            for pair in pairs.values()
            for item in pair.values()
            for q in [*item["cases"].values(), item["holdout"]]
        ),
        use=FALLBACK if failures else "circuit_screening",
        assignment={},
    )


def study(root, *, circuit_check=False, sealed=True):
    sources, grids, records, versions, jobs = {}, {}, {}, set(), []
    for name in GRIDS:
        folder = root / name
        sources[name] = {f: digest(folder / f) for f in ARCHIVE}
        data, record, detail, ids = check_archive(folder, name)
        records[name] = record
        versions.add(data["openems"])
        jobs.extend(ids.values())
        grids[name] = dict(
            **detail,
            mesh_sha256=data["mesh_sha256"],
            batch_sha256=data["batch_sha256"],
            holdout_sha256=data["holdout"]["batch_sha256"],
        )
    if (
        len(versions) != 1
        or len(set(jobs)) != plan()["cases"]
        or len({tuple(g["grid"]) for g in grids.values()}) != 3
    ):
        raise ValueError("Mixed solver versions or reused independent solve")
    result = compare_grids(records)
    result.update(openems=versions.pop(), grids=grids, sources=sources)
    if sealed:
        verify = read(root / "study.json")
        if verify.get("sources") != sources:
            raise ValueError("Four-port study input changed")
        check_numeric(verify, result)
    if circuit_check:
        result["live_cross_check"] = {k: replay_circuits(root / k) for k in GRIDS}
    if any(sources[g][f] != digest(root / g / f) for g in GRIDS for f in ARCHIVE):
        raise ValueError("Study files changed during replay")
    return result


def summary(root):
    """Read-only tool result. Publish numerical gates without issuing a part choice."""
    from pi_resolve import screen

    data = study(root)
    result, _ = screen(root, data, validate=False)
    confirmation = None
    if (
        data["use"] == "circuit_screening"
        and (root.parent / "confirmation").exists()
        and root.resolve()
        == (Path(__file__).resolve().parents[1] / "examples/v2.0/convergence")
    ):
        from pi_confirm import summary as confirm

        confirmation = confirm(root, root.parent / "confirmation")
    return dict(
        kind="simulation",
        board=data["policy"]["board"],
        source="terminal_refinement",
        port_order=list(PORTS),
        measured=False,
        assignment={},
        limit_db=LIMIT_DB,
        use=data["use"],
        failed_checks=data["failed_checks"],
        assembly_states=STATES,
        holdout=HOLDOUT,
        max_error_db=data["max_reconstruction_error_db"],
        max_change_db=data["max_cross_grid_change_db"],
        grid_counts={g: data["grids"][g]["grid"] for g in GRIDS},
        controls={
            g: {
                k: {"fullwave_db": v["fullwave_db"], "circuit_db": v["circuit_db"]}
                for k, v in (r["cases"] | {"holdout": r["holdout"]}).items()
            }
            for g, r in data["runs"].items()
        },
        screen_status=result["status"],
        confirmation=confirmation,
        ranking_sensitivity=result.get("ranking_sensitivity"),
        simulated_combinations=result["candidates"],
        eligible=result["eligible"],
    )


def export_grid(batch, held, folder):
    canonical_copy(folder / "review.json", folder / "review.json")
    for filename in ("mesh.json", "ports.json", "quadrature.json"):
        canonical_copy(batch / "J1" / filename, folder / filename)
    canonical_copy(batch / "batch.json", folder / "batch.json")
    canonical_copy(held / "batch.json", folder / "holdout-batch.json")


def archive(raw, out):
    from pi_review_em import review

    if set(raw) != set(GRIDS):
        raise ValueError("Provide all three run pairs")
    inputs = [p.resolve(strict=True) for pair in raw.values() for p in pair]
    if len(set(inputs)) != 6 or any(out.resolve().is_relative_to(p) for p in inputs):
        raise ValueError("Keep all six source batches separate from output")
    out.mkdir(parents=True)
    for name in GRIDS:
        batch, held = raw[name]
        folder = out / name
        review(batch, folder, independent=held)
        export_grid(batch, held, folder)
    result = study(out, sealed=False)
    save(out / "study.json", result)
    canonical_copy(out / "study.json", out / "study.json")
    return result


def main():
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("plan")
    launch = actions.add_parser("solve", help="Explicitly run the 27 openEMS jobs")
    launch.add_argument("output", type=Path)
    launch.add_argument("--jobs", type=int, choices=(1, 2), default=1)
    launch.add_argument("--resume-from", type=Path)
    status = actions.add_parser("status", help="Check saved manifests without solving")
    status.add_argument("fields", type=Path)
    raw = actions.add_parser("review")
    raw.add_argument("output", type=Path)
    raw.add_argument("--fields", type=Path, help="Completed solve directory")
    for name in GRIDS:
        raw.add_argument("--" + name, nargs=2, type=Path, metavar=("MAIN", "HOLDOUT"))
    run = actions.add_parser("replay")
    run.add_argument("study", type=Path)
    run.add_argument("output", type=Path)
    run.add_argument("--circuit-check", action="store_true")
    args = parser.parse_args()
    if args.action == "plan":
        print(json.dumps(plan(), indent=2))
        return
    if args.action == "status":
        try:
            print(json.dumps(progress(args.fields), indent=2))
        except (ValueError, KeyError, TypeError, OSError, IndexError) as exc:
            parser.error(str(exc))
        return
    with outcome(args.output):
        try:
            if args.action == "solve":
                print(json.dumps(solve(args.output, args.jobs, args.resume_from)))
                return
            from pi_resolve import write_results

            if args.action == "review":
                pairs = {k: getattr(args, k) for k in GRIDS}
                archive(inputs(args.fields, pairs, args.output), args.output)
                source, validate = args.output, True
            else:
                if args.output.resolve().is_relative_to(args.study.resolve()):
                    raise ValueError("Replay outside the source study")
                source, validate = args.study, args.circuit_check
                args.output.mkdir(parents=True)
            data = study(source, circuit_check=validate)
            result = write_results(source, args.output, data, validate)
            if result["status"] == FALLBACK:
                notice("Four-port gate failed. Use the independent assembly runs.")
            print(result["status"], result["candidates"])
        except (
            ValueError,
            KeyError,
            TypeError,
            OSError,
            ImportError,
            IndexError,
        ) as exc:
            parser.error(str(exc))


if __name__ == "__main__":
    main()
