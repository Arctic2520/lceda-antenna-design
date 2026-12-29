"""Optional J1 comparison. Keep model agreement separate from bench decisions."""

from hashlib import sha256
import json
from pathlib import Path
import tempfile

from bench_decision import METADATA, SLOTS
from bench_input import capture, record


def _session(data, folder, project, directory):
    """Build a temporary P1 ledger from checked original bytes, without touching the source."""
    from bench_ledger import capture as import_ledger

    raw = directory / "input"
    raw.mkdir()
    session = {
        k: data.facts[k]
        for k in (*METADATA, "kind", "plane", "ufl_mating_count", "replacement")
    }
    session["sweeps"] = []
    proof = {"plane": "J1", "records": []}
    for slot, item in zip(SLOTS, data.board.summary["sweeps"], strict=True):
        name = slot + ".s1p"
        if item["file"].lower() != name.lower():
            raise ValueError("Unexpected acquisition name")
        path = folder / item["file"]
        if path.is_symlink() or not path.is_file():
            raise ValueError("Use the original board acquisition")
        buf = path.read_bytes()
        if sha256(buf).hexdigest() != item["sha256"]:
            raise ValueError("Board original changed before J1 comparison")
        (raw / name).write_bytes(buf)
        row = {"file": name, "state": item["state"]}
        session["sweeps"].append(row)
        proof["records"].append(row | {"sha256": item["sha256"]})
    plan = raw / "session.json"
    plan.write_text(
        json.dumps(session | {"preflight": proof}, ensure_ascii=False), encoding="utf8"
    )
    ledger = directory / "ledger"
    import_ledger(plan, project, ledger)
    return ledger


def compare(data, folder=None, project=None, ledger=None):
    """Caller explicitly requested this operation after reviewing J1 calibration evidence."""
    d = data.decision
    if d["source"] != "declared_measurement":
        return {"status": "undeclared"}
    if data.board.summary["plane"] != "J1":
        return {"status": "adapter_included"}
    if d["stage"] != "A2":
        return {"status": "restore_required"}
    if d["confidence"] != "consistent":
        return {"status": "record_review"}
    if "calibration" not in data.facts.get("support", {}):
        return {"status": "calibration_required"}
    if not project or not data.project_verified:
        return {"status": "project_required"}

    from pi_bench import evaluate
    from pi_catalog import match
    from bench_ledger import snapshot

    change = data.facts["replacement"]
    part = match(change | {"after": change["value"]})
    if not part:
        return {"status": "other_component"}
    original = snapshot(project, demo=False)
    with tempfile.TemporaryDirectory() as tmp:
        source = ledger or _session(data, folder, project, Path(tmp))
        outcome = evaluate(source, project, terminal=True)
        if (
            outcome["status"] != "board_comparison"
            or outcome.get("component_model") != part
        ):
            raise ValueError("Model identity or ledger changed during J1 review")
        if original != outcome["project_sha256"] or original != snapshot(
            project, demo=False
        ):
            raise ValueError("RevB project changed during J1 review")
    replay = capture(folder, project=project, ledger=ledger)
    if record(data) != record(replay) or d != replay.decision:
        raise ValueError("Acquisition changed during J1 review")
    if any(
        abs(g["median_db"] - outcome["original_worst_db"][g["state"]]) > 1e-8
        for g in d["groups"]
    ):
        raise ValueError("Independent ledger and original peaks differ")

    # Never include free-form operator, board or lot fields in this projection.
    sampling = outcome["sampling"]
    flags = []
    changed = [
        dict(slot=slot, raw_peak_mhz=item["worst_mhz"], raw_worst_db=item["worst_db"])
        for i, (slot, item) in enumerate(
            zip(SLOTS, data.board.summary["sweeps"], strict=True), 1
        )
        if f"{i:02d}-{item['state']}" in sampling["changed_verdicts"]
    ]
    if len(changed) != len(sampling["changed_verdicts"]):
        raise ValueError("Unknown acquisition in resampling review")
    if sampling["changed_verdicts"]:
        flags.append("grid_changed")
    if outcome["component_sensitivity"]["status"] != "screened":
        flags.append("sensitivity")
    return dict(
        status="compared",
        method="J1_terminal_81",
        component=part + "D",
        origin="provided_ledger" if ledger else "replayed_originals",
        nominal_pf=outcome["component_sensitivity"]["nominal_pf"],
        automatic_validation=False,
        calibration_verified=False,
        flags=flags,
        maximum_peak_change_db=sampling["maximum_peak_change_db"],
        changed_verdict_count=len(sampling["changed_verdicts"]),
        changed_verdicts=changed,
        raw_medians_db=outcome["original_worst_db"],
        common_grid_db=outcome["common_grid_db"],
        differences=outcome["differences"],
    )
