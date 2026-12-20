# Two public bench traces

The original [79AF-01](https://github.com/FusedStamen/antenna-database/blob/e63d363a7f250c26ad1778afbf1d5788fe8ed11d/vnadata/79AF-01-2.4ghz.s1p) and [Dart-01](https://github.com/FusedStamen/antenna-database/blob/e63d363a7f250c26ad1778afbf1d5788fe8ed11d/vnadata/Dart-01-2.4ghz.s1p) files come from FusedStamen's antenna database under the [MIT license](LICENSE-data.txt). Each contains 401 points from 2.3 to 2.6 GHz. Both are independent of the 23 mm PCB example.

Run these commands from the repository root.

```powershell
python scripts/tune.py examples/v1.5/79AF-01-2.4ghz.s1p runs/a --kind measurement --band 2402 2480 --plane "Published 79AF-01 input"
python scripts/tune.py examples/v1.5/Dart-01-2.4ghz.s1p runs/b --kind measurement --band 2402 2480 --plane "Published Dart-01 input"
python -m unittest discover -s tests -p test_v15.py -v
```

| Antenna | Measured worst | Nominal prediction | Worst with ±5% | Decision |
|---|---:|---:|---:|---|
| 79AF-01 | −12.98 dB | −15.10 dB | −14.78 dB | Already passes. Optional 4.7 pF series and 9.1 nH shunt from source to load |
| Dart-01 | −4.50 dB | −4.50 dB | −4.50 dB | No improvement on this grid. Goal missed |

The original inputs were checked against scikit-rf 2.3.0. The maximum absolute impedance difference across 802 samples was below 9 × 10⁻¹⁴ Ω. The proposed parts have not been fitted to these antennas.
