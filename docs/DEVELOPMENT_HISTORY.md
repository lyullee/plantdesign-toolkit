# Development history and continuation record

This is a reconstructed engineering/software history, based on retained versioned verification artifacts and the implemented source. The first public Git commit is a reviewed snapshot; it is not a fabricated sequence of historical Git commits. Earlier versions were developed in a local workspace. Test counts below are reported per retained acceptance run and must not be added together as unique tests.

## Initial objective and source boundary

The project started with a local review of two chemical-engineering design references, to identify smaller reusable calculation units before building a connected design workflow. Forty-four organizing families were recorded across foundations, process calculations, equipment, economics and supporting design reviews. The source review was selective: chapter/section structure, selected text and representative pages. It was not a complete transcription of every formula or table.

Public code is an independently written implementation of explicitly scoped models. The original PDFs and review extracts remain private and are excluded by the publication allowlist. Bibliographic metadata and source section/page identifiers can identify background without distributing the books. The public project does not require either PDF to install or run. A remaining-scope entry is not removed just because one preliminary formula exists for its family.

## Retained acceptance milestones

| Local milestone | Software version | Tests | Recorded outcome |
|---|---|---:|---|
| First calculation package | 0.1.1 | 107 | Passed |
| Second-stage equipment/economics | 0.2.0 | 200 | Passed |
| Integrated design graph | 0.3.0 | 244 | Passed |
| Closed-loop cooling correction | 0.3.1 | 248 | Passed |
| DB/result-reuse improvement | 0.3.2 | 254 | Passed |
| Initial application UI | 0.4.0 | 266 | Passed; UI later removed |
| Precise native integrated process | 0.7.0 | 308 | Passed |
| Source-gap/economic/environmental expansion | 0.8.0 | 331 | Passed |
| Higher-resolution calculations | 0.9.0 | 348 | Passed |
| API-only refactor | 0.10.0 | 354 | Passed |
| Additional API/package verification | 0.10.1 | 362 | Passed |
| First public-source preparation | 0.11.0 | See VERIFICATION.md | Fresh verification required after documentation/licensing changes |

0.5 and 0.6 introduced the external engine bridge and native equipment/scenario workbench between the UI and integrated-native milestones. Their exact intermediate test counts are not inferred from later totals. All historical counts identify bounded software acceptance, not external certification or validation against a working factory.

## 0.1–0.2: independent unit calculations

The first package implemented unit conversion, mixing/splitting/reaction balances, sensible/latent heat, hydraulic pressure loss, pump duties, tank sizing, LMTD heat exchange, utility demands and basic equipment/CAPEX/OPEX cost aggregation. Each calculator used a shared input reader for quantities, explicit SI normalization and domain errors, and returned result units, assumptions and checks.

The second stage added bounded phase flash, batch capacity, ideal-gas compressors/blowers, nonchoked liquid control valves, isothermal phase-change equipment, mixing power, ideal binary distillation, tower hydraulics, equilibrium stages/packed height, solids handling/separation/drying, cash-flow economics and supporting materials/control reviews. A declared scope was kept for each method; examples used assumed coefficients rather than reproducing proprietary tables.

SQLite held projects, cases, equipment, streams, references, revisions and calculation histories. The calculation layer could run independently of persistence. CLI and HTTP interfaces reused the service rather than reimplementing the formulas.

## 0.3: integration, physical boundary correction and performance

The integration service added plans, parameters, references, outputs, change previews, executable dependency graphs, scenarios and comparison histories. A connected example became the main end-to-end acceptance fixture. It is distinct from the later all-method software-coverage blueprint.

Physical review found that a heated circulation example lacked the cooling step needed to return to its assumed inlet state. The correction added a cooler and consistent hot/cold utility boundaries. Pump shaft power was treated as heat dissipated into the liquid, while motor loss was assigned to ambient. Consequently the cooler removes process heating plus shaft work, rather than heating alone. The example reports whole-loop energy residuals, utility flow/return temperatures and cooling duty/area.

The physical acceptance retained assumed property/heat-transfer/NPSH inputs. It did not establish vendor pump suitability, measured pressure/temperature-dependent properties, detailed exchanger internals or all plant-wide thermodynamic regimes.

Performance work addressed repeated DB connection setup, per-stage writes and duplicate calculations. ContextVar-separated execution sessions reuse a connection while retaining short transactions. Graph/result fingerprints, case/method/version checks, reference revisions, result hashes and upstream lineage protect reuse. Reused stages are stored as new traceable run records. Completed stages survive a later failure; interruption recovery can reuse valid completed work. Concurrency tests check that one request's DB context does not leak into another.

## 0.4: UI experiment and removal decision

A browser application once supported project setup, individual calculators, integrated execution, scenario comparisons, histories and report downloads. Browser-driven checks identified input/workflow usability defects and exercised success, errors and recovery. Historical UI evidence is preserved locally, but the app was later intentionally removed at the user's request.

The public 0.11 package contains no UI assets. Generated HTML reports are retained as calculation artifacts. The JSON root endpoint advertises the API. Old `/ui/*` and `/api/ui/*` routes return not found. Project/workspace creation, examples and downloads were moved into API-oriented routes rather than deleted along with the presentation layer.

## 0.5–0.7: DWSIM equipment and one connected native process

The bridge first located/configured an external DWSIM installation and a compatible Python.NET interpreter. The engine itself was not represented as a small ordinary Python wheel. Native execution was isolated in a worker process with explicit timeouts and snapshot validation.

Equipment execution expanded to pumps, heat exchangers, distillation and phase separation. A durable study service then stored queued/running/completed studies, independent scenario statuses, native snapshots, model hashes and references for downstream calculations. Failed conditions remained visible. Restart recovery marked interrupted work without discarding completed snapshots.

The native integrated example joined a liquid pump, UA preheater, feed pressure valve, eight-stage methanol/water distillation, product flash valve and vapor/liquid separator, with explicit hot-water streams. The delivered topology has 18 objects and 17 connections. It is derived in part from a GPLv3 DWSIM methanol example; this provenance must accompany distribution.

An ideal Raoult mixture at an assumed 36 mol% methanol feed was used. Native convergence alone was insufficient: separate mass, component and per-equipment energy audits were added. Flash settings used Inside-Out PH/PT with fast modes disabled and 1e-9 internal/external tolerances in the recorded engine configuration. The independent native balance limit was 1e-5 relative for this example.

The retained final five-condition run solved baseline, feed +10%, preheater area 6 m², reflux 3 and product flash pressure 50 kPa. Its 100 checks passed, including an invalid-flow rejection. These counts describe that engine/model/version and its assumed operating range.

## 0.8: economics/environment and original-scope gap review

The gap review added 25 calculation methods, taking the method total from 37 to 62. The expansion included heat-integration targets, route/Pareto scoring, preliminary pressure vessels, reactors, gravity/adsorptive/membrane/ion-exchange/crystallization separation, optimization, economic uncertainty, hazard records/relief screening, environmental inventories/receiving-water/noise/characterization, layout, interpolation, pump curves, utility aggregation, economic pipe alternatives and recycle balance.

The central `assessment.process` method connects process quantities to user-supplied equipment quotes/scaling, installed CAPEX, utility/feed/waste/fixed operating costs, product sales/quality, taxes/cash flows/NPV/IRR and disposition-based environmental inventory. Products, recovery, air, wastewater and solids are explicitly distinguished. Circulating cooling water is not equated to net withdrawal. Costs/factors carry dates, units and sources; additional emissions require explicit boundary/activity entries.

DWSIM assessment plans bind immutable stored native references with case/hash checks. A client cannot substitute unverified process quantities into this dedicated link. Selected plan outputs are limited while the full calculation result remains stored. This avoided a 50-output graph limit for baseline plus six variants.

## 0.9: five higher-resolution methods

1. `thermal.pinch_segmented`: continuous sensible segments and isothermal latent events, shifted-temperature cascade, latent jumps, utility targets and composite curves. It still does not synthesize a detailed heat-exchanger network.
2. `thermal.exchanger_rating`: fouling-adjusted U and stable epsilon–NTU formulas, countercurrent/cocurrent outlets, terminal approach, energy and entropy checks. It is a single-phase constant-CP model.
3. `reactor.nonisothermal`: single irreversible power-law/Arrhenius kinetics with coupled concentration/temperature/heat integration in PFR residence time or batch time. Adaptive RK4 step-doubling checks error, temperature validity and a finite step budget. It is not a stiff multireaction solver or runaway safety certification.
4. `design.multivariable`: explicit safe paths, one to four variables, at most 2500 Cartesian combinations, constraint/failure records and best feasible grid point. No continuous global-optimum guarantee is claimed.
5. `assessment.risk`: Gaussian-copula sampling of uniform/triangular price and emission-factor marginals, including positive-semidefinite singular correlations, fixed seeds, common draws across native scenarios and NPV/CO2e quantiles. These are fixed-process-quantity scenarios, not random native re-solves or empirical market forecasts.

The all-method blueprint exceeded the previous 64-step integration limit. The fix raised the finite limit to 128, tested acceptance at 128 and rejection at 129, rather than removing the bound. The method total became 67 and the six-phase suite reached 348 tests.

The recorded refinement run additionally passed 177 existing physical checks, five native solves/100 checks, and 600 independent CO2e/OPEX/NPV comparisons for five native conditions with 40 common draws each. Browser checks exercised all five new methods, validity failure/recovery, bad-correlation rejection, stale-result removal and seed repeatability. These were separate evidence classes, not interchangeable proof.

## 0.10: API-only and distribution checks

`plantdesign.sdk` exposed discovery, independent examples, pure calculation and explicit DB opening. CLI `describe`, `example` and `catalog` were made DB-independent. API examples/workspaces/package downloads were separated from the removed UI module. The six-phase suite grew to 354 tests and all 67 methods were exercised over real local HTTP and queried back.

Additional checks found that a request body reaching EOF before its declared Content-Length could still be accepted if the received bytes formed valid JSON. Version 0.10.1 added an exact byte-count check and rejected this case with HTTP 400. A raw TCP half-close test confirmed the behavior on the actual server, followed by a healthy normal request.

Eight additional tests covered malformed/duplicate/nonfinite/UTF-8 input, content type and body/depth limits, 8-worker/24-request input and result separation, DB integrity, one-winner revision races, fresh-process preservation/reuse, carbon-cost/NPV invariants, hours scaling and unit invariance. All 362 tests passed. An offline-built wheel installed in a new venv ran 67 pure calculations, 67 HTTP calculations/readbacks and 14-step integration/reuse with source-path isolation. Model hashes matched. Native DWSIM solves were not rerun during that API-specific verification.

## 0.11: first public distribution

The project name was selected as PlantDesign Toolkit (`plantdesign-toolkit` on PyPI, `plantdesign` import). Public preparation adds this history, a continuation guide, architecture/data contracts, honest remaining-scope and evidence documents, and complete visible README I/O tables for every calculator.

Method comments explain the operating model and numerical/equation basis. Bundled input/output contracts become discoverable in `sdk.describe()` and `GET /api/methods/{slug}`. They describe actual executable assumed examples and conditional limitations rather than claiming a universal validated schema.

The public license is GPL-3.0-only to conservatively accommodate GPLv3 DWSIM-derived examples. The incorrectly attributed private MIT DWSIM notice is replaced with the proper GPL text and explicit upstream/change attribution. Mandatory open-source notices remain unchanged in substance. Public source is produced from an explicit allowlist; PDFs, extracted reference text, installed engines, DBs, raw local history and credentials are excluded. Raw local reports are not silently republished.

Public test results must be freshly generated after these metadata/docs/contract changes. Historical test counts remain identified as historical. GitHub/PyPI/Zenodo publication states are recorded only after observed completion; a planned workflow or a reserved DOI is not reported as a completed publication.

## Resume checklist

Start with docs/REPRODUCIBILITY.md, inspect the current version/commit and last public verification report, run the pure/HTTP suite on a fresh DB, then reproduce the affected analytic/native checks before changing models. Keep the earlier failed evidence when fixing a regression. Do not use the presence of a source-family mapping or a passing software suite to erase a remaining physical/data requirement.

### First public CI: platform-independent JSON depth correction

The initial public CI passed Windows/Python 3.11 and 3.12, Ubuntu/Python 3.11 and the distribution job, but Ubuntu/Python 3.12 accepted a 5000-level JSON specimen instead of raising the expected recursion error. The defect was reliance on interpreter recursion behavior. A preparse, string/escape-aware 128-container limit was added, with acceptance/rejection at the exact boundary and quoted-bracket/UTF-8-byte coverage. The failed run remains visible as GitHub Actions run 41856856300. A new full CI run is required before issuing the release; no numerical engineering equation was changed by this protocol correction.
