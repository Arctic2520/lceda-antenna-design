"""Build a local bench folder from a reviewed RevB project and its Gerber export."""

import argparse
from pathlib import Path
import shutil
import tempfile

from antenna import save
from bench_ledger import snapshot
from bench_report import build as build_report
from bench_session import digest
from fixture_view import generate
from pi_bench import manual_project
import pi_catalog
import pi_sensitivity

ROOT = Path(__file__).resolve().parents[1]
ZIP = "MIFA-PI-0603-1mm-RevB-Gerber.zip"
EVIDENCE = ("geometry.json", "fabrication.json", "readback.json")


def build(archive, project, output):
    if output.is_symlink() or output.exists():
        raise FileExistsError(output)
    if any(
        output.resolve().is_relative_to(p.resolve())
        for p in (project.parent, archive.parent)
    ):
        raise ValueError("Keep the output separate from fabrication and project inputs")
    if archive.suffix.lower() != ".zip" or project.suffix.lower() != ".eprj3":
        raise ValueError(
            "Provide the Gerber archive and the manual RevB folder project"
        )
    if manual_project(project) != "RevB":
        raise ValueError("Use a RevB project with corrected bottom legend")
    stamp = snapshot(project, demo=False)
    pcb = next((project.parent / "pcb").glob("*.epcb2"))
    target = Path("project") / project.name
    source = {ZIP: archive, target: project, target.parent / "pcb" / pcb.name: pcb}
    for name in EVIDENCE:
        source[name] = archive.parent / name
    if any(
        not p.is_file() or p.is_symlink() or p.stat().st_size > 4_000_000
        for p in source.values()
    ):
        raise ValueError(
            "Expected the original RevB files and three fabrication records"
        )
    signature = {dest: digest(src) for dest, src in source.items()}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp)
        for dest, src in source.items():
            to = stage / dest
            to.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(src, to)
        if (
            snapshot(stage / target, demo=False) != stamp
            or manual_project(stage / target) != "RevB"
        ):
            raise ValueError("Engineering inputs do not match the RevB release")
        report = generate(stage / ZIP, stage / "assembly.html", require_evidence=True)
        pi_catalog.run(stage / "nominal")
        pi_sensitivity.run(stage / "sensitivity")
        for name in ("bench.html", "sweep.html"):
            shutil.copyfile(ROOT / "assets" / name, stage / name)
        build_report(stage / "demo", demo=True)
        index = (ROOT / "assets/revb.html").read_text(encoding="utf8")
        (stage / "index.html").write_text(
            index.replace("@CHECKSUM@", signature[ZIP]).replace("@BOARD@", ZIP),
            encoding="utf8",
            newline="\n",
        )
        (stage / "LICENSES").mkdir()
        for license_id in ("GPL-3.0-or-later", "CERN-OHL-P-2.0", "CC-BY-4.0"):
            path = Path("LICENSES") / (license_id + ".txt")
            shutil.copyfile(ROOT / path, stage / path)
        if any(
            digest(stage / dest) != signature[dest] or digest(src) != signature[dest]
            for dest, src in source.items()
        ):
            raise ValueError("A fabrication input changed while copying")
        manifest = dict(
            kind="RevB_bench_kit",
            project_sha256=stamp,
            archive=ZIP,
            gerber_sha256=signature[ZIP],
            plated_vias=report["plated_vias"],
            pads=report["pads"],
            gap_mm=report["local_gap_mm"],
            measured=False,
            assignment={},
            files={
                p.relative_to(stage).as_posix(): digest(p)
                for p in sorted(stage.rglob("*"))
                if p.is_file()
            },
        )
        save(stage / "kit.json", manifest)
        stage.rename(output)
    return manifest


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("archive", type=Path)
    ap.add_argument("project", type=Path)
    ap.add_argument("output", type=Path)
    a = ap.parse_args()
    try:
        kit = build(a.archive, a.project, a.output)
    except (KeyError, OSError, ValueError) as exc:
        ap.error(str(exc))
    print("RevB", kit["gerber_sha256"], kit["plated_vias"], "vias", kit["pads"], "pads")
