# Native model provenance and interpretation

See THIRD_PARTY_NOTICES.md for license and upstream attribution. Bundled XML is usable source/model data; the external simulator binary is not bundled. The historical builder/execution environment was DWSIM 9.0.5 Automation3 on Windows with an explicit Python.NET interpreter.

## Pump example

`water_pump.dwxml` was generated with Water/IAPWS-IF97, an assumed 20 °C feed, 10 kg/s, a 300 kPa pressure rise and 75% efficiency. These are reproducibility inputs, not a manufacturer curve or guarantee. `tools/build_dwsim_models.py` records the construction.

## Column example

`methanol_column.dwxml` derives from the upstream methanol distillation example, retaining feed/distillate/bottoms/column objects and internal condenser/reboiler equations while simplifying auxiliary/external energy connections. `tools/build_dwsim_models.py` records the transformation. Preserve upstream GPL attribution and the full license.

## Integrated example

`integrated_process.dwxml` extends the column into pump → UA preheater → feed pressure valve → eight-stage column → product pressure valve → vapor/liquid separator, with hot-water inlet/return streams. The topology is explicitly checked at run time. The selected example uses an assumed 36 mol% methanol / 64 mol% water feed with a Raoult ideal-mixture package. This property model is a limitation for a real nonideal methanol/water assessment.

The builder is `tools/build_dwsim_process.py`. Flash configuration uses Inside-Out PH/PT with IO/NL fast modes disabled and 1e-9 internal/external tolerances in the recorded setup. Independent relative mass/component/per-unit energy checks use 1e-5 acceptance for this native example. These numeric thresholds do not establish empirical model accuracy.

The retained historical five-condition test covered baseline, +10% feed, 6 m² preheater, reflux ratio 3 and 50 kPa flash pressure, with 100 checks. The economic/risk checks compared derived costs/emissions/cash flows using explicitly assumed factors. To claim the same result on another version, rerun the native solves and record engine/model hashes and balance residuals.

Reference snapshots preserve model identity, tags, units and case association. Dedicated assessment routes verify the case/content hash and bind the immutable reference into a plan. Failed conditions are excluded with an explicit status. Correlated factor sampling does not run DWSIM again and does not validate a new physical operating range.

Public preparation cleared only nonphysical Settings/FilePath metadata containing local user paths from the two column-derived XML files, with an XML equivalence check outside that field. Five actual native conditions and 100 independent checks passed on the sanitized models.
