# PCB antenna design for JLCEDA Pro

[![Tests](https://github.com/Arctic2520/lceda-antenna-design/actions/workflows/test.yml/badge.svg)](https://github.com/Arctic2520/lceda-antenna-design/actions/workflows/test.yml)
[中文首页](README.md) · [Chinese guide](README.zh-CN.md) · [Examples](examples/README.md) · [Command index](scripts/README.md) · [Setup](references/runtime.md) · [Roadmap](ROADMAP.md) · [Arctic2520](https://github.com/Arctic2520)

Trace an RF path on a populated board, compare antenna designs with openEMS, draw the winner on a JLCEDA Pro project copy, and tune the matching network from a calibrated sweep. Run the Python tools directly or install the Codex skill.

[V2.1 P0 release notes](https://github.com/Arctic2520/lceda-antenna-design/releases/tag/v2.1.0-p0) · [14 offline examples](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.1.0-p0/lceda-antenna-design-v2.1.0-p0-offline.zip) · [Source and Skill](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.1.0-p0/lceda-antenna-design-v2.1.0-p0.zip) · [SHA-256 checksums](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.1.0-p0/SHA256SUMS.txt)

Extract the offline bundle and open `V2.1-P0/index.html` to explore the reports. The RevB measurement kit remains available below.

[V2.0 RC1 release notes](https://github.com/Arctic2520/lceda-antenna-design/releases/tag/v2.0.0-rc.1) · [Checksums](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/SHA256SUMS.txt) · [RevB bench kit](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1-RevB.zip) · [Source and Skill](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1.zip) · [Design review](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1-review.zh-CN.zip) · [Offline verification](https://github.com/Arctic2520/lceda-antenna-design/releases/download/v2.0.0-rc.1/lceda-antenna-design-v2.0.0-rc.1-verification.zip)

Extract each archive before opening it. The RevB board files are unchanged. Open `RevB/index.html` for the assembly drawing or `RevB/sweep.html` to check VNA sweeps and export a report. Open `review/index.html` to compare antenna layouts and simulations. Both tools run locally in a browser without Python. Their interfaces are in Chinese. To reproduce the numerical checks, use `RevB-RC/README.md` with the matching source archive.

## Cross-probe a board in V2.1 P0

With the source tree containing `scripts/board_review.py`, use Python 3.13 to try a paired schematic and PCB. The examples are synthetic and run offline.

```sh
python -m pip install "numpy>=2.1,<3" "shapely>=2.0,<3"
python scripts/doctor.py --profile board
python scripts/board_review.py --demo ws63e runs/dual
python scripts/board_review.py --demo esp32-c3 --case split runs/split
python scripts/board_review.py --demo bmh63 runs/module
```

Open `index.html` in each new output directory. The WS63EV100 example matches 18 connected pins and separates the communication port on pin 1 from the radar receiver on pin 40. It exits with code 0. The ESP32-C3 example flags a gap under RF-3. The BMH63 example requests evidence of an external port. Both produce reports and exit with code 3. Code 2 means no new report was created.

For your own board, run `python scripts/board_review.py device.eprj3 runs/device`. Keep the adjacent `pcb` and `sch` folders together. A local `.epro2` archive also works. Use `--board 2` to inspect the second PCB. The [report](references/board-review.md) links schematic pins to pads, checks straight-edge clearances on irregular outlines and follows the return path across layers. It never edits the design. Match candidates require a separate review.

## Check the first sweeps in V2.0 RC

Use [assets/sweep.html](assets/sweep.html) from this source tree or the matching RC bench kit. You can inspect a partial set of files before acquiring more data. The checklist shows the sweep role, units, reference plane, band edges, printed precision and worst in-band point. It identifies records you can keep, re-export or repeat.

On Windows, open [rc_check.cmd](scripts/rc_check.cmd) or drop the source ZIP onto it with the matching `SHA256SUMS.txt` next to the ZIP. The following commands run independently from the source directory.

```sh
python scripts/rc_check.py runs/check
python scripts/bench_preflight.py runs/first --demo motion
python scripts/bench_batches.py runs/separate --demo
```

Open `index.html` in each new directory. The first command installs a private copy. Add `--archive PATH_TO_ZIP` to verify a source package and `--full` to require NumPy, Node.js, jsdom and the Python MCP SDK. The [reproduction guide](references/rc.md) explains each check.

For the first acquisition, replace `--demo motion` with `--folder raw/day1 --plane SMA` if calibration ends at the SMA connector. Keep the actual plane and preserve the complex samples. For a later calibration of the same board, use a separate folder with its own `revb-evidence.json`. Run `python scripts/bench_batches.py runs/days raw/day1 raw/day2` to review each batch independently. You can also select 2–8 private RevB ZIPs in the browser. The summary flags reused calibrations and traces. It never combines a baseline from one batch with a replacement from another.

## Decide whether to replace the RevB link

Keep the original number of digits in each S1P file. A linear magnitude printed as `0.316` can fall on either side of −10 dB before rounding. If rounding alone could change a decision, first export more digits from the original acquisition. Repeat the sweep if the instrument no longer has that data or uncertainty remains. Appending zeros hides the ambiguity.

In the sweep viewer, select “看合成示例” to try ten synthetic cases. The phase-shift example shows why similar magnitude traces can still require a repeat measurement. The source archive includes the [same viewer](assets/sweep.html).

1. Leave P1 and P2 open and fit a 0 Ω link at S1. For a 201-point VNA, set 2390–2490 MHz before calibrating. Choose the actual reference plane. An SMA calibration includes the adapter in the measurement.
2. Import two fresh sweeps of a separate 50 Ω check load (`L1.s1p`, `L2.s1p`) and two sweeps of the board (`A1.s1p`, `A2.s1p`). Confirm the setup and hardware identity. If both direct runs meet the −10 dB target across 2402–2480 MHz and the checks pass, keep the link.
3. When the baseline consistently misses the target, the tool ranks trial parts from the [archived RevB study](references/sensitivity.md). If you try one, add B1/B2 for the new part, then restore the link and add R1/R2. The report checks both the absolute target and the change relative to repeat scatter and recovery drift.

The default report omits identifiers, lot numbers, raw phase and photos. It can export an SVG summary and magnitude tables. Keep the unencrypted archive of original files private. See the [bench guide](references/decision.md) for file naming, screening rules and optional J1 comparison.

```sh
python scripts/bench_report.py runs/demo --demo
python scripts/bench_report.py runs/motion --demo --scenario motion
python scripts/bench_report.py runs/review --folder raw --plane SMA
```

Each command writes a new directory. Open `index.html`. The first two commands use synthetic fixtures. The third checks files from your own `raw` directory. An operator record is required for a trial recommendation. No measurement or paid model service is needed to run the examples.

To check a saved report, run `python scripts/bench_verify.py runs/review/index.html --folder raw --plane SMA` with the same inputs. The checker compares the embedded data without running the old page. A public report supports a comparison of the visible results. A local report also retains the acquisition metadata and file digests.

## Replay the 23 mm board

Run `python scripts/review_examples.py runs/review` with Python 3.13 and NumPy. Open `runs/review/index.html` to inspect the routed demo and `runs/review/terminal/index.html` to compare the fixture traces.

The [bottom-fed π fixture](references/convergence.md) has a separate J1 reference plane. Its 27 field solves cover three terminal meshes. Of 84 single-capacitor configurations, 19 meet the screening criteria. A series 1.2 pF capacitor leads by just 0.014 dB over 1.1 pF on the worst-case score. The order reverses on the finest mesh. The report keeps the ideal-load comparison separate from the choice of a physical part.

Nine [independent full-wave sweeps](examples/v2.0/confirmation/loaded.csv) cover 1.1, 1.2 and 1.3 pF on all three meshes. The worst simulated S11 was −15.489 dB at 2480 MHz with 1.3 pF. The maximum spread across meshes was 0.943 dB. This check uses ideal capacitors and leaves the bill of materials unchanged.

The local report also includes 34 solver cases for the routed board, two synthetic RF faults and the historical four-port controls. No network, EDA session or model account is needed. The saved DRC result belongs to the routed demo copy.

[Six designs](examples/v2.0/README.md) fit the 23 × 45 mm board. Only the top-edge meandered inverted F with a 1 mm tail at the 6.75 mm feed parameter passed both the −10 dB target and the numerical checks. The pad center is at 7.25 mm. Across 2402–2480 MHz the worst simulated S11 was −13.039 dB. The second passing response varied by 2.366 dB under refinement, above the 1 dB limit.

To repeat the search with openEMS and JLCEDA Pro, inspect the proposed copper before entering the approval digest from this run in place of HASH.

```sh
python scripts/demo_project.py runs/demo
python scripts/joint.py runs/demo/project/Antenna.eprj3 assets/joint_auto_23mm.json runs/check --plan-only
python scripts/joint.py runs/demo/project/Antenna.eprj3 assets/joint_auto_23mm.json runs/auto
```

Open `runs/auto/index.html`. If you approve the changes, run the following command in a fresh destination.

```sh
python scripts/joint.py runs/demo/project/Antenna.eprj3 assets/joint_auto_23mm.json runs/approved --replay runs/auto --draw --confirm-preview HASH
```

Use `runs/approved/placement/project` only after `decision.json` reports `copy_verified: true`. An interrupted solve can resume into a new directory with `--resume runs/auto`. The MCP host asks separately before solving and before writing the PCB copy.

For an independent read-only review, download the [public WS63E board](references/ws63-reference.md), install Shapely 2 and run `python scripts/ws63_board.py ws63e.zip runs/ws63e`. The RFIO and RFI paths use separate filters on U1 pins 1 and 40. Keep both networks intact. Review the stackup discrepancy before any impedance analysis. BMH63 modules require explicit evidence of an external feed.

## First run with the Python standard library

From the repository root, use a fresh output directory. This synthetic WS63 example needs only the Python standard library.

```sh
python scripts/rf_example.py ws63 runs/ws
```

Open `runs/ws/review/board1.html`. The example protects C1, L1 and C2 on the chip side and identifies C3, L2 and C4 on the antenna side. Check the schematic before applying any component change to a real board.

## Install the Skill offline

From the extracted repository, copy the Skill into a new directory. The following PowerShell commands use only the Python standard library. They leave existing installations intact.

```powershell
$skill = Join-Path $HOME '.codex/skills/lceda-antenna-design'
python scripts/setup_windows.py --skill-only $skill
python "$skill/scripts/doctor.py" --profile skill
```

The check covers the entry points, example data and licenses. Install NumPy for saved four-port studies. For new field solves or drawing a project copy, follow the [runtime guide](references/runtime.md).

## Compare four assemblies on one board

Rebuild the J1 reflection of the [23 mm hand-soldering fixture](references/pi.md) from its four-port network. Compare each result with a separate openEMS run over 2402–2480 MHz. NumPy is sufficient to [replay the saved cases](examples/v1.9/README.md).

```sh
python scripts/pi_dashboard.py examples/v1.9 runs/compare
python scripts/pi_screen.py examples/v1.9 runs/screen
```

Open `runs/compare/index.html`. Select the 1.5 pF series capacitor at S1 and compare the three meshes. The first refinement changes the worst in-band S11 from −19.74 to −15.29 dB, exceeding the 1 dB budget. At P1, the 0.8 pF shunt passes on the second mesh (−10.21 dB) and misses the target on the third (−9.76 dB). V1.9 keeps the individual simulations and reports `per_assembly_fullwave` in `runs/screen/screen.json`. The [four-port guide](references/four-port.md) covers the separate holdout assembly, terminal widths and the optional Murata S2P file.

Run `python scripts/pi_workflow.py plan` to inspect all 64 field solves. `solve runs/fields` runs the plan locally. `review runs/fields runs/rebuilt-study` checks the recorded waves with NumPy and scikit-rf. The review also shows how dropping the last few samples affects the result.

The [native component project](examples/v1.9/native/verified.json) checks schematic import, bottom-side footprint orientation, the return bridge, copper pours and manufacturing layers. The footprint gaps differ from the hand-soldering board. Use the manual board for bench work.

## Review the radio before tuning

Use [the RF review guide](references/rf-protection.md) to check a board against a WS63 or ESP32-C3 schematic profile. Keep the chip-side filter separate from the three antenna matching sites. Open the [offline form](assets/bench.html) locally to record the actual fixture, calibration and file names. Run `python scripts/bench_ledger.py runs/bench --demo` to generate a synthetic six-sweep session with a Smith chart, component records and a comparison of the restored baseline.

For a 201-point VNA, set 2390–2490 MHz before calibration. Use the [offline sweep viewer](assets/sweep.html) to check a load by itself or together with two, four or six board sweeps. With P1 and P2 open, fit a 0 Ω link at S1. The [series capacitor study](references/sensitivity.md) compares 26 nominal models and a ±0.1 pF perturbation with fixed residual impedance. The 1.1 pF part is a candidate for a same-board trial. Retain the raw complex data and the actual calibration plane.

V1.8.1 corrects the bottom silkscreen on the [23 mm hand-soldering board](references/pi.md). Earlier boards use the same copper, mask and drills. Use the underside assembly drawing if the lettering reads backwards.

## Check the physical matching site

Run `python scripts/tune.py examples/v1.7/pi/direct.s1p runs/line --kind simulation --plane J1 --band 2402 2480 --layout-line` for the 23 mm fixture. Open runs/line/report.html to inspect the Smith chart and nine line assumptions. Equivalent ideal shunt positions remain tied until there is independent evidence. For bench data, record each sweep and compare the baseline, a single change and the restored baseline. See the [session guide](references/session.md) and [DN007 comparison](examples/v1.8/dn007-ablation/report.md).

## V1.7 — Compare positions and test a matching network

A routed 23 × 45 mm example checks four edges, two offsets and two antenna structures. Four combinations fit. None passed all checks. A separate short-tail MIFA run reached −13.02 dB worst-case S11 over 2402–2480 MHz, including four material and width combinations. The project copy passed DRC and preserved 155 source records.

The [π fixture](examples/v1.7/pi/assembly.svg) retains the V1.6 radiator with a separate bottom feed. Start with a 0 Ω link at S1 and leave P1 and P2 open. For a RevB comparison, try 1.1 pF at S1, then restore the link. Record two independent sweeps per state at the same calibration plane. The 1.5 pF value belongs to the [earlier simulation](examples/v1.7/pi/curves.csv), which uses simplified connector models.

```sh
python scripts/demo_project.py runs/source
python scripts/joint.py runs/source/project/Antenna.eprj3 assets/joint_23mm.json runs/plan --plan-only
python scripts/joint.py runs/source/project/Antenna.eprj3 assets/joint_short.json runs/short
python scripts/pi_board.py runs/pi
python scripts/pi_solve.py runs/series --s1 C1.5
```

Use a fresh output folder for each command. Project generation and drawing require JLCEDA Pro. Full-wave runs require openEMS.

## From a VNA sweep to a matching decision

V1.6 reads complex S11 from a vector network analyzer. Try the [two public measurements](examples/v1.5/) with Python 3.13. This example needs no solver or EDA installation.

```powershell
python scripts/tune.py examples/v1.5/79AF-01-2.4ghz.s1p runs/bench --kind measurement --band 2402 2480 --plane "Published 79AF-01 input"
```

Open `runs/bench/report.html`. The original antenna already meets the −10 dB goal. Its worst measured S11 is **−12.98 dB**. A 4.7 pF series capacitor followed by a 9.1 nH shunt inductor predicts **−14.93 dB** at the least favorable sampled tolerance corner. The saving in mismatch loss is only 0.083 dB. Keep the direct connection and reserve the footprints. The report separates measurements, predictions and any follow-up sweep.

The [bench guide](references/tuning.md) covers calibration planes, reference impedance, simulation overlays, retests and part assignments for existing L, pi and T networks.

## Which antenna fits a 23 mm board?

Three antennas shared the same 23 × 45 mm routed test board, 8 mm of edge clearance, 50 Ω port and search budget. Only the **meandered inverted F** stayed below −10 dB across 2402–2480 MHz in all three simulation checks.

![NearLink antenna comparison on the routed test board](examples/v1.4/selection.svg)

| Antenna | Standard mesh | Fine mesh | Larger air box | Worst S11 |
|---|---:|---:|---:|---:|
| Meandered inverted F | −18.39 | −17.91 | −16.56 | **−16.56 dB** |
| Meandered monopole | −8.33 | −8.44 | −7.96 | −7.96 dB |
| Inverted F | −4.98 | −5.05 | −5.14 | −4.98 dB |

Each cell shows the least favorable in-band S11 in dB before component matching. The search and verification runs produced [1,520 samples](examples/v1.4/ports.csv) across [16 simulations](examples/v1.4/runs.json). The worst simulated S11 of −16.56 dB leaves 6.56 dB of headroom and corresponds to about 0.097 dB of mismatch loss. The three checks differ by 1.83 dB, so [mesh and boundary convergence](ROADMAP.md) still needs review. The default ranking compares the smaller of the two frequency margins and then simulated total efficiency. The archived layout used the older ranking rule. See the [comparison method](references/optimization.md) for historical reproduction. Default placement stops when the dip shift reaches 0.5% or the S11 spread reaches 1 dB. See the [PML and sheet results](examples/v1.6/solver-check/report.md), [TI reference models](examples/v1.6/golden/report.md) and [U.FL board procedure](references/measurement.md).

The winning layout passed JLCEDA design rule checks. [Readback](examples/v1.4/readback.json) and the [project diff](examples/v1.4/diff.json) confirmed that all 155 original records were preserved.

## Inspect a populated board

From the repository root, run this command with Python 3.13 and a local project path. Choose a fresh output folder for each run.

```powershell
py -3.13 scripts/product.py .\device.epro2 runs/edges --depth 8
```

Open `runs/edges/board1.html`. Choose a board edge, switch copper layers and click a conflict to locate it. The depth sets the width of the inspection strip in millimeters. Review the highlighted bounds against the actual outline and footprints.

Review the RF path under the map. The inspector follows labeled pad nets through series and shunt parts to an antenna or connector. For a custom net name, supply the schematic-verified source with `--feed REF.PIN`. The same workflow works across radio families without guessing a package pin from the model name.

The inspector reads `.epro2` and legacy `.epro` archives locally and can also check geometry in a local `.eprj3` project. Two populated NearLink projects served as checks for BMH63 identification. Confirm the external RF connection against the schematic before routing.

## Compare antennas on a project copy

Use Windows x64, Python 3.13 and JLCEDA Pro with its command line interface. The setup script installs openEMS in a dedicated environment. If you skipped offline installation, you can install the Skill alongside the solver. Append `--skill "$env:USERPROFILE/.codex/skills/lceda-antenna-design"` to the first command with a new destination.

```powershell
py -3.13 scripts/setup_windows.py
$py = Join-Path $env:LOCALAPPDATA 'CodexAntenna/py/Scripts/python.exe'
& $py scripts/doctor.py --profile eda
& $py scripts/demo_project.py runs/source
$src = 'runs/source/project/Antenna.eprj3'
& $py scripts/select_antenna.py $src runs/compared
```

Open `runs/compared/design.html` to review the ranking. This comparison leaves the board unchanged. When placement is requested with `--draw`, the current stability check stops the historical case with code 4 because its S11 spread is 1.83 dB. Use `runs/compared/curves.html` to compare the traces and `report.md` to see the ranking. Edit a copy of the [candidate settings](assets/nearlink_candidates.json) and pass it with `--candidates` to include a straight monopole or an inverted L.

For the [short-tail example](examples/v1.7/README.md), run `& $py scripts/joint.py $src assets/joint_short.json runs/short`. Inspect `runs/short/index.html` and the proposed copper. If the design passes and you approve the change, replace HASH with the complete approval digest and run `& $py scripts/joint.py $src assets/joint_short.json runs/checked --replay runs/short --draw --confirm-preview HASH`. Check the readback and DRC before opening the copy. The [joint selection guide](references/optimization.md) also covers the matched four-edge search.

With `--draw`, a passing inverted F or meandered inverted F can be placed on a copy of an eligible rectangular two-layer project with a defined ground plane. Inspect `runs/short/placement/changes.svg` and open `runs/short/placement/project` in JLCEDA Pro. Designs that need an isolated feed stop at the ranking for a network review.

## More design tools

- [Optimize a single antenna](scripts/optimize.py) with a bounded search and independent mesh and air-box checks.
- [Compare matching networks](scripts/matching.py) using simulated port impedance, ideal components and tolerance sweeps.
- [Browse model inputs](assets/) for planar antennas, dipoles, patches and NFC coils. Use FastHenry for coil analysis.
- [Replay the checks](tests/) with `python -m unittest discover -s tests -v`. Install NumPy before running the suite. Additional circuit, copper and MCP tests require their optional packages. These tests use saved data and run without an EM solver. Check the skipped count.

## Licensing

The software and skill instructions are licensed under [GPL-3.0-or-later](LICENSE). Original antenna geometry and assembly designs use [CERN-OHL-P-2.0](LICENSES/CERN-OHL-P-2.0.txt). Original documentation, plots and simulation records use [CC-BY-4.0](LICENSES/CC-BY-4.0.txt). The [two measurement files by FusedStamen](examples/v1.5/README.md) retain their [MIT notice](examples/v1.5/LICENSE-data.txt). See [REUSE.toml](REUSE.toml) for the file mapping. External tools, vendor material and user-supplied projects retain their own terms.
