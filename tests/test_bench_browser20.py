"""Run the actual standalone HTML code in Node, with byte-for-byte file entries."""

import base64
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from test_bench_report20 import ABR, ROOT, context, prepare, write
import bench_input
import bench_parts
import bench_report
import bench_session


# Compile from the current viewer. Do not ship another copy of its policy in the tests.
NODE = r"""
const fs=require('node:fs')
if (!globalThis.crypto) globalThis.crypto=require('node:crypto').webcrypto
const jobs=JSON.parse(fs.readFileSync(0,'utf8'))
;(async()=>{
  const out=[]
  for(const job of jobs){
    try {
      const unpack=([name,b64])=>{
        const b=Buffer.from(b64,'base64')
        return {name,size:b.length,arrayBuffer:async()=>b.buffer.slice(b.byteOffset,b.byteOffset+b.length)}
      }
      let entries=job.files.map(unpack)
      if(job.archive) entries=await RawBundle.restore(entries[0])
      let run=job.demo?Bench.example(job.scenario):await Bench.collect(entries,job.plane,job.mode)
      if(job.export){
        const file=await RawBundle.build(run,entries)
        out.push({zip:Buffer.from(await file.arrayBuffer()).toString("base64")})
        continue
      }
      if(job.additional){
        if(job.replace) entries[entries.findIndex(f=>f.name===job.replace[0])]=unpack(job.replace)
        run=(await Bench.advance(run,entries,job.additional.map(unpack))).data
      }
      if(job.checkDemo) await Bench.checkExamples([run.load,run.board])
      if(job.prior){
        if(job.mutate) entries[entries.findIndex(f=>f.name===job.mutate[0])]=unpack(job.mutate)
        out.push({check:await Bench.verify(run,unpack(job.prior),entries)})
        continue
      }
      const sidecar=run.board&&!job.demo?Bench.record(run):null
      if(job.full){
        const payload=Bench.report(run,job.local)
        const input=fs.readFileSync(process.argv[2],'utf8')
        const words=JSON.parse(input.match(/<script id="bench-labels"[^>]*>([\s\S]+?)<\/script>/)[1])
        const layout=input.match(/<template id="report-page">([\s\S]+?)<\/template>/)[1]
        const html=Bench.page(payload,words,layout)
        const copy=JSON.parse(html.match(/<script id="report-data"[^>]*>([\s\S]+?)<\/script>/)[1])
        if(JSON.stringify(payload)!==JSON.stringify(copy.payload)) throw Error("embedding")
        out.push({sidecar,payload,scripts:(html.match(/<script/g)||[]).length,html:job.saveHtml?html:undefined})
      }else out.push({sidecar,decision:run.decision})
    }catch(e){out.push({error:String(e.message)})}
  }
  process.stdout.write(JSON.stringify(out))
})().catch(e=>{console.error(e);process.exitCode=1})
"""


def web(home, jobs):
    file = home / "test-viewer.cjs"
    source = "\n".join(
        bench_report.section("script", k)
        for k in ("sweep-core", "decision-core", "archive-core")
    )
    file.write_text(source + NODE, encoding="utf8")
    proc = subprocess.run(
        ["node", str(file), str(bench_report.VIEWER)],
        input=json.dumps(jobs),
        text=True,
        encoding="utf8",
        timeout=60,
        capture_output=True,
        check=True,
    )
    return json.loads(proc.stdout)


def case(folder, **options):
    files = [
        [f.name, base64.b64encode(f.read_bytes()).decode("ascii")]
        for f in sorted(folder.iterdir(), reverse=True)
    ]
    return {"plane": "SMA", "files": files, **options}


class RuleParity(unittest.TestCase):
    def test_offline_screen_embeds_the_complete_reviewed_table(self):
        source = bench_report.section("script", "decision-core")
        table = re.search(
            r"const reviewedParts=(\[[\s\S]+?\])\s+const intervalStudy=", source
        )
        self.assertEqual(json.loads(table[1]), bench_parts.table())
        self.assertIn('const intervalStudy="' + bench_parts.ARCHIVE_ID + '"', source)

    def test_browser_identifies_every_bundled_curve_and_demo_trace(self):
        source = bench_report.section("script", "decision-core")
        self.assertEqual(
            set(re.findall(r"'([a-f0-9]{64})'", source)),
            bench_session._example_traces(2402, 2480),
        )
        lang = bench_report.language()
        self.assertEqual(set(lang["action"]), set(lang["hint"]))
        self.assertEqual(
            set(lang["issue"]),
            set(
                re.findall(
                    r'issue\(\s*"([a-z_0-9]+)"',
                    (ROOT / "scripts/bench_decision.py").read_text("utf8"),
                )
            )
            | {"changed", "unconfirmed"},
        )


@unittest.skipUnless(shutil.which("node"), "Node.js for browser policy replay")
class Viewer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)

    def equal_values(self, a, b, path="root"):
        if isinstance(a, dict):
            self.assertEqual(a.keys(), b.keys(), path)
            for k, v in a.items():
                self.equal_values(v, b[k], path + "." + k)
        elif isinstance(a, (tuple, list)):
            self.assertEqual(len(a), len(b), path)
            for i, (v, w) in enumerate(zip(a, b)):
                self.equal_values(v, w, path + f"[{i}]")
        elif isinstance(a, float):
            self.assertAlmostEqual(a, b, delta=1.01e-7, msg=path)
        else:
            self.assertEqual(a, b, path)

    def test_python_and_browser_agree_on_measurement_actions(self):
        cases = [
            (ABR, {}),
            (ABR[:4], {}),
            (ABR[:2], {}),
            ((-12.5, -12.4), {}),
            ((-10, -10.1), {}),
            ((-10.1, -9.9), {}),
            ((-10.1, -10.3, -10.3, -10.5, -10.3, -10.5), {}),
            ((-12.1, -12.3, -12.3, -12.5, -12.3, -12.5), {}),
            ((-8, -8.2, -9.4, -9.6, -8.1, -8.3), {}),
            ((-8, -8.1, -6, -6.1, -8.1, -8.2), {}),
            ((-8, -8.1, -8.1, -8.2, -8.2, -8.3), {}),
            ((-8, -8.1, -12, -12.1, -12.2, -12.1), {}),
            (ABR, dict(phase=[0, 1, 4, 5, 91, 92, 0, 1])),
            (ABR[:2], dict(phase=[0, 75, 1, 2])),
            (ABR, dict(load=(-25,))),
            (ABR, dict(load=())),
            (ABR[:2], dict(load=(-20.2, -30))),
            (ABR, dict(load=(-20, -25))),
            (ABR, dict(load=(-19, -18))),
            (ABR, dict(n=101, bounds=(2300, 2600))),
            (ABR, dict(n=201, bounds=(2390.1, 2490.1))),
        ]
        for change in [
            dict(kind="file_check"),
            dict(manual_revb=False),
            dict(ufl_mating_count=23),
            dict(load_calibration_id="OTHER"),
            dict(load_role="calibration"),
            dict(load_plane="J1"),
            dict(load_plane=""),
            dict(load_role="unknown"),
            dict(setup_unchanged=False),
            dict(replacement={}),
            dict(
                replacement=context()["replacement"]
                | {"part_number": "GRM1885C1H1R2BA01D"}
            ),
            dict(
                replacement=context()["replacement"]
                | {"part_number": "GRM1885C1H1R2BA01D", "value": "1.2 pF"}
            ),
            dict(replacement=context()["replacement"] | dict(value="0R")),
            dict(replacement=context()["replacement"] | dict(value="1.2 pF")),
            dict(replacement=context()["replacement"] | dict(tolerance="2%")),
        ]:
            cases.append((ABR, dict(meta=context() | change)))
        jobs, expected = [], []
        for idx, (values, kw) in enumerate(cases):
            raw = self.home / str(idx)
            prepare(raw, values, **kw)
            jobs.append(case(raw))
            expected.append(bench_input.capture(raw).decision)
        results = web(self.home, jobs)
        self.assertEqual(len(results), len(jobs))
        for i, (result, decision) in enumerate(zip(results, expected, strict=True)):
            with self.subTest(case=i):
                self.assertNotIn("error", result)
                self.equal_values(decision, result["decision"])

    def test_equal_peaks_and_deep_nulls_keep_native_s11(self):
        jobs = []
        levels = (
            -7,
            -10,
            -15,
            -20.05,
            -41,
            -70,
            -100,
            -130,
            -160,
            -190,
            -214,
            -230,
            -240,
        )
        for index, db in enumerate(levels):
            raw = self.home / str(index)
            raw.mkdir()
            for slot, value in [("A1", db), ("A2", -8.1)]:
                # Vary phase so RI conversion cannot force exact amplitude ties.
                body = "\n".join(
                    f"{2402 + 0.5 * k} {value} {k * 1.83 + index * 137.4}"
                    for k in range(157)
                )
                (raw / (slot + ".s1p")).write_text(
                    "# MHz S DB R 50\n" + body + "\n", encoding="ascii"
                )
            scan = bench_input.capture(raw, plane="SMA").board.summary["sweeps"][0]
            self.assertEqual(scan["worst_mhz"], 2402)
            self.assertAlmostEqual(scan["worst_db"], db, delta=1e-10)
            jobs.append(case(raw, full=True))
        for db, result in zip(levels, web(self.home, jobs), strict=True):
            with self.subTest(level=db):
                self.assertNotIn("error", result)
                row = result["payload"]["board"]["series"][0]
                self.assertEqual(row["worst_mhz"], 2402)
                self.assertAlmostEqual(row["worst_db"], db, delta=1e-10)

    def test_synthetic_scenarios_have_the_same_curves_and_no_assignment(self):
        expected = {
            "complete": "confirm_trial",
            "keep": "keep_link",
            "candidate": "try_series",
            "calibration": "complete_record",
            "motion": "retest",
            "restore": "restore_link",
            "partial": "review_match",
            "small": "inconclusive",
            "worse": "reject_trial",
            "drift": "retest",
        }
        self.assertEqual(set(bench_session.SCENARIOS), expected.keys())
        body = (
            bench_report.VIEWER.read_text(encoding="utf8")
            .split('id="demo-case">')[1]
            .split("</select>")[0]
        )
        self.assertEqual(set(re.findall('value="([a-z]+)"', body)), expected.keys())
        jobs = [
            dict(files=[], demo=True, scenario=s, full=True, local=True)
            for s in expected
        ]
        for case_id, record in zip(expected, web(self.home, jobs), strict=True):
            with self.subTest(case=case_id):
                raw = bench_input.example(case_id)
                payload = record["payload"]
                self.equal_values(bench_report.report(raw), payload)
                d = payload["decision"]
                self.assertEqual(d["source"], "synthetic")
                self.assertEqual(d["action"], expected[case_id])
                self.assertFalse(d["assignment"])
                self.assertIsNone(d["candidate"])
                self.assertTrue(payload["redacted"])
                self.assertIsNone(record["sidecar"])
        with self.assertRaises(ValueError):
            bench_report.build(self.home / "bad", scenario="keep")
        with self.assertRaises(ValueError):
            bench_input.example("unknown")

    def test_local_export_roundtrip_redaction_and_demo(self):
        raw = self.home / "fixture"
        info = prepare(
            raw,
            meta=context() | dict(board_id='x</script><script>alert(7)</script> "$&"'),
            photos=True,
        )
        data = bench_input.capture(raw)
        share = case(raw, full=True)
        private = case(raw, full=True, local=True)
        demo = dict(files=[], demo=True, full=True, local=True)
        (raw / bench_input.EVIDENCE).unlink()
        preflight = case(raw)
        results = web(self.home, [share, private, demo, preflight])
        for i, expected in enumerate(
            [
                bench_report.report(data),
                bench_report.report(data, local=True),
                bench_report.report(bench_input.example()),
            ]
        ):
            self.assertNotIn("error", results[i])
            self.equal_values(expected, results[i]["payload"])
            self.assertEqual(results[i]["scripts"], 2)
        self.assertEqual(info, results[1]["sidecar"])
        self.assertIsNone(results[2]["sidecar"])
        self.assertEqual(results[3]["decision"]["source"], "file_check")
        for result in [results[1], results[3]]:
            write(raw / bench_input.EVIDENCE, result["sidecar"])
            self.equal_values(
                bench_input.capture(raw).decision, result.get("decision", data.decision)
            )

    def test_advance_requires_the_originals_and_renewed_declarations(self):
        raw = self.home / "capture"
        prepare(raw, ABR[:2], photos=True)
        other = self.home / "more"
        prepare(other, ABR)
        trial = [r for r in case(other)["files"] if r[0].startswith("B")]
        restore = [r for r in case(other)["files"] if r[0].startswith("R")]
        first = case(raw, additional=trial)
        changed = case(
            raw,
            additional=trial,
            replace=[
                "A2.s1p",
                base64.b64encode((raw / "A2.s1p").read_bytes() + b"! change").decode(
                    "ascii"
                ),
            ],
        )
        wrong = case(raw, additional=restore)
        for name in ["B1.s1p", "B2.s1p"]:
            (raw / name).write_bytes((other / name).read_bytes())
        data = prepare(raw, ABR[:4], photos=True)
        done = case(raw, additional=restore)
        a, b, c, d = web(self.home, [first, changed, wrong, done])
        self.assertIn("变化", b["error"])
        self.assertIn("B1", c["error"])
        self.assertEqual(a["decision"]["stage"], "B")
        self.assertNotIn("replacement", a["sidecar"]["facts"])
        self.assertEqual(d["decision"]["stage"], "A2")
        self.assertEqual(
            d["sidecar"]["facts"]["replacement"], data["facts"]["replacement"]
        )
        for item in (a, d):
            f = item["sidecar"]["facts"]
            self.assertEqual(f["kind"], "file_check")
            self.assertNotIn("setup_unchanged", f)
            self.assertEqual(f["board_id"], data["facts"]["board_id"])
            self.assertEqual(item["decision"]["confidence"], "incomplete")
            self.assertIsNone(item["decision"]["candidate"])

    def test_metadata_rejects_broken_unicode_but_preserves_non_bmp_labels(self):
        raw = self.home / "unicode"
        doc = prepare(raw, ABR[:2])
        side = raw / bench_input.EVIDENCE
        wanted = '夹具 "A:B" 🔧'
        doc["facts"]["fixture"] = wanted
        side.write_text(json.dumps(doc), encoding="ascii")
        valid = case(raw)
        self.assertEqual(bench_input.capture(raw).facts["fixture"], wanted)
        doc["facts"]["fixture"] = "\ud800"
        side.write_text(json.dumps(doc), encoding="ascii")
        with self.assertRaises(ValueError):
            bench_input.capture(raw)
        ok, rejected = web(self.home, [valid, case(raw)])
        self.assertNotIn("error", ok)
        self.assertEqual(ok["sidecar"]["facts"]["fixture"], wanted)
        self.assertIn("error", rejected)

    def test_mismatch_duplicate_or_repurposed_files(self):
        raw = self.home / "fixture"
        record = prepare(raw, ABR[:2], photos=True)
        jobs = [case(raw, plane="J1")]
        side = raw / bench_input.EVIDENCE
        side.write_text('{"schema":0,' + json.dumps(record)[1:], encoding="utf8")
        jobs.append(case(raw))
        write(side, record)
        image = raw / "assembly.jpg"
        image.write_bytes(image.read_bytes() + b"x")
        jobs.append(case(raw))
        image.unlink()
        jobs.append(case(raw))
        side.unlink()
        board = raw / "A2.s1p"
        load = raw / "L1.s1p"
        other = load.read_bytes()
        load.write_bytes(board.read_bytes() + b"! copied\n")
        jobs.append(case(raw))
        load.write_bytes(other)
        for f in (ROOT / "examples/v1.5").glob("*.s1p"):
            board.write_bytes(f.read_bytes())
            jobs.append(case(raw))
        jobs.append(dict(demo=True, checkDemo=True, files=[]))
        results = web(self.home, jobs)
        for i, r in enumerate(results):
            with self.subTest(i=i):
                self.assertIn("error", r)
        self.assertIn("重复字段", results[1]["error"])
        self.assertIn("照片", results[2]["error"])
        self.assertIn("复用", results[4]["error"])
        self.assertIn("内置", results[-1]["error"])

    def test_browser_and_cli_archives_interoperate_and_detect_mutated_bytes(self):
        source = self.home / "fixture"
        prepare(source, photos=True)
        target = self.home / "cli"
        bench_report.build(target, folder=source, local=True, archive_raw=True)
        raw = (target / bench_report.BUNDLE).read_bytes()
        broken = raw.replace(b"UNIT-TEST-PRIVATE-BYTES", b"unit-test-PRIVATE-BYTES", 1)
        self.assertNotEqual(raw, broken)
        self.assertEqual(len(raw), len(broken))

        def run(data):
            return dict(
                archive=True,
                files=[["local.zip", base64.b64encode(data).decode()]],
                plane="SMA",
            )

        result, imported, bad, cut = web(
            self.home,
            [case(source, export=True), run(raw), run(broken), run(raw[:123])],
        )
        self.assertIn("error", bad)
        self.assertIn("error", cut)
        self.assertEqual(imported["decision"]["action"], "confirm_trial")
        zipfile = self.home / "browser.zip"
        zipfile.write_bytes(base64.b64decode(result["zip"]))
        new = bench_report.build(self.home / "new", folder=zipfile)
        self.assertEqual(new, bench_report.report(bench_input.capture(source)))
        self.assertTrue(new["redacted"])


if __name__ == "__main__":
    unittest.main()
