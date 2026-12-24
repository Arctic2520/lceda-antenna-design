"""RF protection, import provenance and repeatable one-port workflows."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from antenna import read, save  # noqa:E402
from rf_example import example  # noqa:E402
from product import audit  # noqa:E402
from bench_ledger import demo_source, capture, verify  # noqa:E402
from sweep_check import inspect  # noqa:E402
from tune import run, touchstone  # noqa:E402


class Tests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.plan = demo_source(self.root / "samples")
        self.pr = ROOT / "assets/session-example.json"
        self.out = self.root / "out"

    def test_both_radios(self):
        for chip in ["ws63", "esp32-c3"]:
            for mode, ok in [
                ("clear", True),
                ("branch", False),
                ("collapsed", False),
                ("keepout", False),
                ("disconnected", False),
                ("gap", False),
                ("filter-gap", False),
                ("tie", True),
            ]:
                with self.subTest(chip=chip, mode=mode):
                    data = example(chip, self.root / (chip + mode), mode)
                    check = data["interface_check"]
                    self.assertEqual(check["ok"], ok)
                    self.assertEqual(
                        check["editable"], ["C3", "L2", "C4"] if ok else []
                    )
                    if ok:
                        self.assertEqual(check["protected"], ["C1", "L1", "C2"])
                        routes = check["signal_routes"]
                        self.assertEqual(routes[0]["pins"], ["U1.1", "C1.1", "L1.1"])
                        self.assertEqual(
                            routes[1]["pins"], ["L1.2", "C2.1", "C3.1", "L2.1"]
                        )
                        self.assertEqual(
                            routes[2]["pins"],
                            ["L2.2", "C4.1"]
                            + (["NT1.1"] if mode == "tie" else [])
                            + ["ANT1.1"],
                        )
                    else:
                        if mode in ("gap", "filter-gap"):
                            self.assertIn("signal_gap_or_loop", check["reason"])
                        if mode == "disconnected":
                            self.assertIn("signal_pad_mismatch ANT1", check["reason"])
                        self.assertTrue(
                            all(p["status"] == "blocked" for p in data["rf_paths"])
                        )

    def test_unreviewed_signal_geometry(self):
        import copy
        from product import load, analyze

        example("ws63", self.out)
        docs = load(self.out / "synthetic.epro2")
        lib = {
            d["uuid"]: (
                next(v["title"] for k, _, v in rows if k == "META"),
                [v for k, _, v in rows if k == "PAD"],
            )
            for d, rows in docs
            if d["docType"] == "FOOTPRINT"
        }
        cfg = read(self.out / "profile.json")
        rows = docs[-1][1]

        def reason(items):
            data = analyze(items, lib, 8, cfg["source"], cfg)
            self.assertEqual(data["interface_check"]["editable"], [])
            self.assertTrue(
                all(path["status"] == "blocked" for path in data["rf_paths"])
            )
            return data["interface_check"]["reason"].split()[0]

        for key, change, expected in [
            ("filter_1", {"layerId": 2}, "review_signal_layer"),
            ("chip_1", {"width": 0}, "invalid_signal_line"),
            ("C4", {"y": -407}, "signal_pad_mismatch"),
            ("U1", {"angle": 0}, "signal_pad_mismatch"),
            ("out_2", {"endX": 702.95}, "signal_gap_or_loop"),
            ("filter_2", {"width": 21}, "unexpected_pad_contact"),
        ]:
            with self.subTest(key=key):
                case = copy.deepcopy(rows)
                next(v for k, i, v in case if i == key).update(change)
                self.assertEqual(reason(case), expected)
        for net, x, y, expected in [
            ("GND", 590, 390, "signal_trace_contact"),
            ("GND", 590, 395, "signal_trace_contact"),
            ("ANT_FEED", 620, 400, "unreviewed_signal_branch"),
        ]:
            extra = (
                "LINE",
                "extra",
                dict(
                    netName=net,
                    layerId=1,
                    startX=x,
                    startY=-y,
                    endX=x,
                    endY=-420,
                    width=6,
                ),
            )
            self.assertEqual(reason(rows + [extra]), expected)
        self.assertEqual(
            reason(
                rows
                + [
                    (
                        "VIA",
                        "via",
                        dict(
                            netName="ANT_FEED",
                            layerId=12,
                            centerX=620,
                            centerY=-400,
                            viaDiameter=10,
                        ),
                    )
                ]
            ),
            "review_signal_layer",
        )

    def test_profile_mismatch(self):
        example("ws63", self.out)
        for i, changes in enumerate(
            [
                dict(source="U1.40"),
                dict(package="QFN32"),
                dict(protected=["C1", "L2", "C2"]),
                dict(terminal="ANT1.2"),
                dict(keepout_mm=[0, 0, 100, 100]),
                dict(schematic_revision=""),
                dict(positions=["shunt:C1", "series:L2", "shunt:C4"]),
            ]
        ):
            cfg = read(self.out / "profile.json") | changes
            dest = self.root / f"out{i}"
            audit(self.out / "synthetic.epro2", dest, feed=cfg["source"], profile=cfg)
            self.assertFalse(read(dest / "board1.json")["interface_check"]["ok"])

    def test_tune_excludes_protected_sites(self):
        example("ws63", self.out)
        board = self.out / "review/board1.json"
        src = self.root / "samples/trial-1.s1p"
        r = run(
            src,
            self.root / "tuning",
            2402,
            2480,
            "load",
            kind="synthetic",
            board=board,
            confirm_load="U1.1",
        )
        self.assertEqual([x[1] for x in r["search"]["slots"]], ["C3", "L2", "C4"])
        data = read(board)
        data["rf_paths"][0]["steps"][0]["shunt"] = ["C1"]
        save(self.root / "bad.json", data)
        with self.assertRaisesRegex(ValueError, "chip-side"):
            run(
                src,
                self.root / "t2",
                2402,
                2480,
                "load",
                kind="synthetic",
                board=self.root / "bad.json",
                confirm_load="U1.1",
            )

    def test_absent_profile_blocks_chip(self):
        example("esp32-c3", self.out)
        audit(self.out / "synthetic.epro2", self.root / "raw", feed="U1.1")
        self.assertFalse(read(self.root / "raw/board1.json")["interface_check"]["ok"])

    def test_import_and_verify(self):
        r = capture(self.plan, self.pr, self.out, demo=True)
        self.assertEqual(r["kind"], "synthetic")
        self.assertEqual(r["passes_all"], {"A": False, "B": True, "A2": False})
        self.assertEqual(verify(self.out, self.pr)["state"], "improved")
        self.assertIn(
            "合成演示", (self.out / "comparison/report.html").read_text("utf8")
        )
        with self.assertRaises(ValueError):
            verify(self.out, self.plan)
        with self.assertRaises(FileExistsError):
            capture(self.plan, self.pr, self.out, demo=True)
        (self.out / "sweeps/02-A.s1p").write_text("! edited")
        with self.assertRaises(ValueError):
            verify(self.out, self.pr)

    def test_equivalent_replacement_is_not_a_change(self):
        plan = read(self.plan)
        for site, value in (
            ("S1", "0R"),
            ("S1", "0 Ω"),
            ("S1", "0.00 ohms"),
            ("S1", "Link"),
            ("P1", "dnp"),
            ("P2", " D N P "),
        ):
            with self.subTest(site=site, value=value):
                plan["replacement"].update(site=site, value=value)
                save(self.plan, plan)
                with self.assertRaisesRegex(ValueError, "change one matching"):
                    capture(self.plan, self.pr, self.out, demo=True)
                self.assertFalse(self.out.exists())

    def test_no_demo_as_measurement(self):
        with self.assertRaises(ValueError):
            capture(self.plan, self.pr, self.out)
        p = read(self.plan)
        p["kind"] = "measurement"
        save(self.plan, p)
        with self.assertRaisesRegex(ValueError, "Synthetic"):
            capture(self.plan, self.pr, self.out)
        self.assertFalse(self.out.exists())

    def test_repeated_samples_with_new_comments(self):
        one = self.plan.parent / "trial-1.s1p"
        (self.plan.parent / "trial-2.s1p").write_bytes(
            one.read_bytes() + b"! new header\n"
        )
        with self.assertRaisesRegex(ValueError, "Repeated"):
            capture(self.plan, self.pr, self.out, demo=True)
        self.assertFalse(self.out.exists())

    def test_missing_data_and_mixed_state(self):
        p = read(self.plan)
        for mutation in [
            dict(sweeps=p["sweeps"][:-1]),
            dict(plane="unknown"),
            dict(posture=""),
            dict(ufl_mating_count=-1),
            dict(replacement=p["replacement"] | dict(lot="RECORD_LOT")),
        ]:
            save(self.plan, p | mutation)
            with self.assertRaises(ValueError):
                capture(self.plan, self.pr, self.out, demo=True)
            self.assertFalse(self.out.exists())

    def test_librevna_layouts(self):
        for scale, unit in [(1e6, "HZ"), (1e3, "KHZ"), (1, "MHZ"), (1e-3, "GHZ")]:
            for fmt, x, y in [
                ("RI", 0, 0.5),
                ("MA", 0.5, 90),
                ("DB", -6.02059991328, 90),
            ]:
                f = self.root / "input.s1p"
                f.write_text(
                    f"# {unit} S {fmt} R 50.000000000000\n"
                    + "".join(
                        f"{mhz * scale:.12f} {x:.12f} {y:.12f}\n"
                        for mhz in [2402, 2441, 2480]
                    )
                )
                self.assertTrue(inspect(f)["eligible_for_review"])
                self.assertAlmostEqual(touchstone(f)[1][0][1], 0.5j, places=10)

    def test_no_clipping_at_unity(self):
        f = self.root / "short.s1p"
        f.write_text(
            "# Hz S RI R 50\n2402000000 1.001 0\n2441000000 -1 0\n2480000000 .5 0\n"
        )
        self.assertEqual(inspect(f)["nonpassive_count"], 2)
        with self.assertRaises(ValueError):
            touchstone(f)

    def test_invalid_position_swaps_and_unreviewed_geometry(self):
        example("ws63", self.out)
        profile = read(self.out / "profile.json")
        for i, changes in enumerate(
            [
                dict(
                    protected=["C1", "L1", "C3"],
                    positions=["shunt:C2", "series:L2", "shunt:C4"],
                ),
                dict(keepout_mm=[1, 1, 5, 3]),
                dict(allowed_trace_ids=[]),
                dict(ground="AGND"),
                dict(antenna_model="resistor"),
            ]
        ):
            cfg = profile | changes
            folder = self.root / f"bad{i}"
            audit(self.out / "synthetic.epro2", folder, profile=cfg, feed=cfg["source"])
            self.assertFalse(read(folder / "board1.json")["interface_check"]["ok"])

    def test_net_tie_requires_independent_radiator(self):
        example("ws63", self.out, "tie")
        cfg = read(self.out / "profile.json")
        cfg.update(terminal="NT1.1", tie_ref="NT1", tie_review="?")
        audit(self.out / "synthetic.epro2", self.root / "bad", profile=cfg, feed="U1.1")
        self.assertFalse(read(self.root / "bad/board1.json")["interface_check"]["ok"])

    def test_path_mutations_do_not_override_chip_guard(self):
        from rf_guard import check_slots
        from tune import footprints

        data = example("ws63", self.out)
        path = data["rf_paths"][0]
        with self.assertRaises(ValueError):
            check_slots(data, path, footprints(path), {"project_sha256": "a" * 64})
        path["model"] = ""
        with self.assertRaisesRegex(ValueError, "path changed"):
            check_slots(data, path, footprints(path), None)

    def test_read_only_tools(self):
        from toolkit import execute
        import shutil

        example("ws63", self.out)
        result = execute(
            self.out, "rf_review", "synthetic.epro2", profile="profile.json"
        )
        self.assertTrue(result["ok"])
        shutil.copyfile(ROOT / "examples/v1.7/pi/direct.s1p", self.out / "j1.s1p")
        self.assertEqual(len(execute(self.out, "pi_sites", "j1.s1p")["candidates"]), 3)
        self.assertTrue(
            execute(self.out, "sweep_quality", "j1.s1p")["eligible_for_review"]
        )
        with self.assertRaises(ValueError):
            execute(self.root, "pi_sites", "samples/trial-1.s1p")
        with self.assertRaises(ValueError):
            execute(
                self.out,
                "rf_review",
                "synthetic.epro2",
                profile="../samples/session.json",
            )

    def test_missing_fields_and_duplicate_in_band(self):
        p = read(self.plan)
        p["sweeps"][0]["board_id"] = "other"
        save(self.plan, p)
        with self.assertRaisesRegex(ValueError, "only accepts"):
            capture(self.plan, self.pr, self.out, demo=True)
        del p["sweeps"][0]["board_id"]
        save(self.plan, p)
        rows = (self.plan.parent / "trial-1.s1p").read_text().splitlines()
        rows[2] = "2300 0.123 -0.225"
        (self.plan.parent / "trial-2.s1p").write_text("\n".join(rows))
        with self.assertRaisesRegex(ValueError, "Repeated"):
            capture(self.plan, self.pr, self.out, demo=True)

    def test_manifest_evidence(self):
        from bench_session import validate

        capture(self.plan, self.pr, self.out, demo=True)
        f = self.out / "sweeps/01-A.json"
        s = f.with_suffix(".s1p")
        original = read(f)
        save(f, original | dict(kind="measurement"))
        with self.assertRaisesRegex(ValueError, "Synthetic"):
            validate(f, s)
        for record in [True, " ", " REPLACE_WITH_RECORD"]:
            save(f, original | dict(plane="bare_load", deembedding_record=record))
            with self.assertRaisesRegex(ValueError, "load plane"):
                validate(f, s)

    def test_project_documents_and_demo_provenance(self):
        project = self.root / "project/Board.eprj3"
        project.parent.mkdir()
        save(project, {"profile": {"pcbs": {"sample": {"uuid": "sample"}}}})
        with self.assertRaisesRegex(ValueError, "PCB documents"):
            capture(self.plan, project, self.out, demo=True)
        pcb = project.parent / "pcb/PCB1.epcb2"
        pcb.parent.mkdir()
        text = '{"type":"DOCHEAD"}||{"docType":"PCB","uuid":"sample"}|\n{"type":"META"}||{"title":"test"}|'
        pcb.write_text(text)
        capture(self.plan, project, self.out, demo=True)
        self.assertEqual(verify(self.out, project)["kind"], "synthetic")
        pcb.write_text(text.replace("test", "edit"))
        with self.assertRaisesRegex(ValueError, "Wrong project"):
            verify(self.out, project)
        pcb.write_text(text.replace("sample", "other"))
        with self.assertRaisesRegex(ValueError, "mismatched PCB"):
            verify(self.out, project)

    def test_bundled_data_not_local_sweeps(self):
        from bench_session import compare, digest
        import shutil

        capture(self.plan, self.pr, self.out, demo=True)
        entries = sorted((self.out / "sweeps").glob("*.json"))
        f = entries[0]
        for file in (
            ROOT / "examples/v1.7/pi/direct.s1p",
            next((ROOT / "examples/v1.5").glob("Dart*.s1p")),
            ROOT / "examples/v1.8/dn007-checks/air/antenna.s1p",
        ):
            with self.subTest(file=file.name):
                raw = f.with_suffix(".s1p")
                shutil.copyfile(file, raw)
                with raw.open("ab") as dest:
                    dest.write(b"\n! changed comment\n")
                save(f, read(f) | dict(kind="measurement", sha256=digest(raw)))
                with self.assertRaisesRegex(ValueError, "Bundled example"):
                    compare(entries, self.root / "comparison")

    def test_failed_input_keeps_digest(self):
        from sweep_check import scan
        from bench_session import digest

        f = self.root / "broken.s1p"
        f.write_text("# MHz S RI R 50\n2402 0.1 0.1")
        r = scan([f], self.out)[0]
        self.assertFalse(r["eligible_for_review"])
        self.assertEqual(r["sha256"], digest(f))

    def test_archive_extra_file(self):
        capture(self.plan, self.pr, self.out, demo=True)
        (self.out / "sweeps/extra.s1p").write_text("ignored?")
        with self.assertRaisesRegex(ValueError, "file set"):
            verify(self.out, self.pr)

    def test_recompute_dn007_sweeps(self):
        import importlib.util
        import shutil
        from port_review import audit as port_audit

        if importlib.util.find_spec("numpy") is None:
            self.skipTest("Port replay requires numpy")
        for case in ("dn007-ablation/ear", "dn007-checks/mesh", "dn007-checks/air"):
            folder = ROOT / "examples/v1.8" / case
            r = port_audit(folder)
            self.assertEqual((r["samples"], r["band_points"]), (481, 95))
            self.assertLess(r["max_difference"]["db"], 1e-6)
        shutil.copytree(folder, self.out)
        f = self.out / "antenna.s1p"
        original = f.read_bytes()
        f.write_bytes(original.replace(b"MHz", b"GHz", 1))
        with self.assertRaisesRegex(ValueError, "MHz"):
            port_audit(self.out)
        f.write_bytes(original)
        f = self.out / "result.json"
        save(f, read(f) | {"score": -99})
        with self.assertRaisesRegex(ValueError, "Summary"):
            port_audit(self.out)

    def test_native_components(self):
        from native_probe import verify as prove, EXPECTED

        doc = dict(
            readback=[
                dict(
                    ref=ref,
                    footprint=dict(name=foot),
                    x=x / 0.0254,
                    y=-y / 0.0254,
                    angle=angle,
                    layer=2,
                    bom=bom,
                )
                for ref, (foot, x, y, angle, bom) in EXPECTED.items()
            ]
        )
        doc["pass"] = True
        self.assertFalse(prove(doc)["connected"])
        doc["readback"][0]["bom"] = False
        with self.assertRaises(ValueError):
            prove(doc)
