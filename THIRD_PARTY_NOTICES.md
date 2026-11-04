# Third-party notices and engineering bibliography

## Original project contribution

PlantDesign Toolkit original Python source, original explanatory documentation and fabricated verification inputs: Copyright (c) 2026 Ugwiyeon Lee. Public distribution license: GPL-3.0-only. See LICENSE. This notice is not a claim of ownership over engineering equations, third-party programs or reference books.

## DWSIM-derived model files

DWSIM is developed by Daniel Wagner Oliveira de Medeiros and contributors and is distributed under GNU GPL version 3. Official upstream: https://github.com/DanWBR/dwsim . License reference: https://github.com/DanWBR/dwsim/blob/windows/COPYING . Licensing information: https://dwsim.org/wiki/index.php?title=Licensing .

- `plantdesign/models/methanol_column.dwxml` derives from the DWSIM 9.0.5 example `tests/MethanolDistillation.dwxmz`. The project retained the feed, distillate, bottoms and column, removed auxiliary units/external energy connectors and preserved internal condenser/reboiler calculations.
- `plantdesign/models/integrated_process.dwxml` extends that column with pump, two-fluid preheater, pressure valves, hot-water boundary streams and a vapor/liquid separator. The build script and explicit modifications are supplied in `tools/build_dwsim_process.py`.
- `plantdesign/models/water_pump.dwxml` was generated with the DWSIM 9.0.5 Automation3 interface, using Water/IAPWS-IF97 and assumed operating values. Its generation script is supplied in `tools/build_dwsim_models.py`.
- `plantdesign/models/DWSIM-license.txt` contains GNU GPL v3 text. The previous private workspace mistakenly used a DockPanel-related MIT notice as the DWSIM license file. Public release preparation corrected that attribution; this distribution does not bundle the external DockPanel library or external DWSIM binaries.

Source changes to model files and the builders are available in this repository. Model XML can retain upstream object identifiers and property definitions needed for engine compatibility. Those are licensed software/model data, not textbook excerpts. No claim is made that these examples are original industrial designs or experimentally validated datasets.

The external DWSIM engine and its many third-party dependencies are **not** redistributed here. Install the engine from its official distribution and consult its own notices. The optional `pythonnet` dependency has its own license, obtained with that dependency; it is not vendored into this source repository.

## Engineering bibliography; books are not redistributed

- Gavin Towler and Ray Sinnott, *Chemical Engineering Design: Principles, Practice and Economics of Plant and Process Design*, 2nd edition, 2013.
- Max S. Peters, Klaus D. Timmerhaus and Ronald E. West, *Plant Design and Economics for Chemical Engineers*, 5th edition, 2003.

These entries identify background models and the historical scope review. The repository excludes the PDFs, extracted paragraphs, scans and textbook tables. Family IDs and software module boundaries are project organizing choices, not a reproduction of the books' own software architecture. A bibliography is not an endorsement or a license to redistribute a reference work.

Additional primary references for specific model/verification backgrounds include:

- US EPA emission-factor resource: https://www.epa.gov/climateleadership/ghg-emission-factors-hub
- Natural Resources Canada pinch-analysis resource: https://natural-resources.canada.ca/energy-efficiency/pinch-analysis
- IDAES heat-exchanger NTU documentation: https://idaes-pse.readthedocs.io/en/stable/reference_guides/model_libraries/generic/unit_models/heat_exchanger_ntu.html
- Cantera reactor documentation: https://www.cantera.org/stable/reference/reactors/pfr.html
- US DOE pump-system guidance: https://www.energy.gov/sites/prod/files/2014/05/f16/pump.pdf
- NASA compressor thermodynamics: https://www.grc.nasa.gov/www/k-12/airplane/compth.html

These are references, not assertions that this project imports those implementations or that assumed factors are current official values. Prices, coefficients and test distributions shipped here must be read with their explicit assumptions.
