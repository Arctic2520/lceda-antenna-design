# RF path and bench workflow

## Find the antenna port

Run `python scripts/product.py board.epro2 runs/inspection` from the repository root. Open the relevant board HTML and inspect the RF path below the edge map. The matching JSON records each source pin, series link, grounded branch and terminal.

The tracer follows active PCB pad assignments. It recognizes labeled single-ended nets such as RF_OUT, ANT and LNA_IN, two-pad R/L/C positions and antenna or connector references. A chip name helps identify a candidate. The name alone cannot specify a pad. For an unfamiliar chip or net name, check the package pinout and schematic and supply `--feed U1.2` with the actual reference and pin. Local projects need component and pad-net records for tracing.

Confirm the fitted parts, ground continuity and the antenna-side measurement plane. Keep a radio's mandatory output network or balun intact. Open routes, cycles, branches and unlabeled differential feeds require schematic review.

## Import a sweep

Export complex S11 as a single-port Touchstone file. Use an explicit header such as `# Hz S RI R 50`. Supported units are Hz, kHz, MHz and GHz. RI uses Cartesian coordinates. MA and DB use degrees. Include one frequency and two values per line, in ascending order. For Touchstone 2.0 use the explicit single-port subset with Version, option line, Number of Ports, Number of Frequencies, Network Data and End. The reader checks for finite passive samples, complete coverage and at least three in-band samples.

```powershell
python scripts/tune.py load.s1p runs/bench --kind measurement --band 2402 2480 --plane SMA --manifest load.json
```

For a connector-plane sweep, review one trace per manifest. Use [session comparison](session.md) for repeated measurements. Only overlay unmanifested traces at a common, verified load plane. Use the same antenna, enclosure, calibration plane and reference direction for all traces. Omit optional files until available. The input impedance uses each file's reference resistance. The comparison uses 50 ohms by default. Set `--z0`, `--target` and `--tol` to change the common reference, S11 goal in dB and fractional part tolerance.

The report uses complex reflection interpolation at band edges. It evaluates each trace on its own grid, displays the overlays on the baseline grid and reports the minimum frequency shift in MHz. An edge minimum can indicate a sweep that misses the actual resonance. Span is the continuous passing interval around the sampled minimum inside the requested band. Inspect sampling density before drawing bandwidth conclusions.

## Tune an existing footprint

For an isolated antenna measured **after removing or de-embedding the existing network**, use `--plane bare_load --manifest load.json --board runs/inspection/board1.json --confirm-load U1.2` with the reviewed radio source. This explicitly confirms the source and load plane. Check that the identified sites belong to the adjustable section. The search follows the actual series and shunt order and reports assignments by reference. A link bypasses an unused series position. DNP leaves a shunt unpopulated. Verify package compatibility and DC behavior before assembly.

The standalone search compares direct, single-part and both L orientations. Board mode also evaluates three-site pi and T networks. It evaluates every physical subset with early rejection, including all 46³ populated combinations for three sites. For equivalent ideal assignments, inspect assignment_options. An ideal_tie leaves assignment empty. The score is the highest in-band S11 across nominal values and all tolerance corners. A tie favors fewer parts. The predictions use ideal lumped elements. Retest the assembled solution before accepting it.

The output directory contains a printable `report.html`, source fingerprints and metrics in `tuning.json`, and aligned traces in `curves.csv`. Keep board exports and private sweeps local.

## Matching benefit and component tolerances

The CLI defaults to `--absolute 0.05 0.1 0.1`. The first two limits apply to capacitors up to 1 pF and above 1 through 10 pF respectively. The third applies to inductors below 3 nH. Other values use --tol. Use --relative-only for the earlier uniform percentage model. Compare the worst mismatch loss before and after matching. If the baseline passes and the predicted saving is below 0.2 dB, reserve the footprints and keep the direct connection.

Use `--reference continuous` with SciPy installed to search ideal L and pi networks over continuous values. This numerical reference has no guarantee of global optimality. The sweep minimum and its offset are separate from the in-band minimum. Check the operating mode and repeat the simulation before trimming copper.

Run product.py with --profile pointing to a JSON file reviewed against the schematic. See assets/interface-example.json for a synthetic example. The source, terminal, model, package, ordered nets and ordered positions must agree. Use an explicit single-ended interface and a schematic revision. A protected stage blocks the assignment. A profile checks the supplied facts and does not parse an electrical schematic.
