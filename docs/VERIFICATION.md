# Verification evidence and limits

## Evidence classes

| Class | What it establishes | What it does not establish |
|---|---|---|
| Input/protocol checks | Units/ranges/shape/JSON/HTTP boundaries rejected or handled as specified | That every possible invalid request has been enumerated |
| Analytic/independent formula checks | A result agrees with a separately derived reference and stated tolerance | Experimental accuracy outside the tested model |
| Invariants | Unit conversion, scaling, seeded repetition, conservation or price/inventory separation | Validity of an assumed coefficient |
| Fixture/mocked native-worker checks | Schema, topology/provenance, timeout, recovery and connection contracts | That DWSIM actually solved that fixture during the test |
| Local concurrent HTTP checks | Request/result/DB context separation in the tested bounded load | Sustained remote-service capacity or a throughput SLA |
| Clean installed-package checks | Distribution includes resources and can run without source-path imports | Native-engine availability or every operating system |
| Actual native solves | The recorded engine/model/scenarios completed with independent balance checks | Site measurement or another engine/model version |
| Physical boundary checks | Specified balances and inequalities hold under stated assumptions | Vendor certification or the complete plant's physical validity |

## Six phases

The acceptance runner records input checks, hand-checkable formulas, extremes/boundaries, module connections, regression and end-to-end execution separately. It writes each test name, status, independent values/tolerances when supplied, errors, version, duration and source hashes. Each count is a test-method count; a method can contain several assertions. Separate numerical checks and HTTP readbacks are not relabeled as additional unit tests.

Use `python tools/verify.py --label NEW_LABEL`. Existing private report labels remain historical. This public snapshot includes sanitized selected evidence under docs/verification when generated; raw local DBs, engine installations and host-specific output directories are excluded.

## Historical recorded results

- 0.10.1: 362 tests passed: input 100, formula 86, extreme 72, connections 50, regression 35, end-to-end 19.
- 0.10.1 distribution: 67 pure calculations, 67 local HTTP calculations and 67 readbacks in a new venv with `-I`, plus 14-step integration/reuse and model hash/preset checks.
- 0.10.1 live service: restart preserved an older run exactly; a raw half-closed short body was rejected with HTTP 400 and the next health request succeeded.
- 0.9 native example: five actual DWSIM conditions, 100 checks passed. A separate five-condition/40-common-draw economic/environmental run passed 600 independent CO2e/OPEX/NPV comparisons. Existing physical checks: 177 passed with unresolved assumed-data requirements retained.

These are historical observations, not claims of rerunning the native engine for each documentation release. Version-specific current public evidence is appended below only after actual execution.

## Initial public-release gate

At version 0.11.0 the corrected fresh suite passed **364 tests**: input 101, formula 86, extreme 72, connections 50, regression 36, end-to-end 19. The earlier 363-test candidate is retained separately. Public CI exposed interpreter-dependent JSON recursion behavior on Ubuntu/Python 3.12; an explicit string-aware 128-container preparse limit and boundary/escape test corrected it. New contract checks cover all 67 input/output definitions and HTTP discovery. A clean installed wheel passed 67 pure calculations, 67 HTTP calculations/readbacks and 14-step integration/reuse. Five actual DWSIM solves passed 100 checks on the path-sanitized native models; the corresponding five-condition/common-draw economic/environmental comparison passed 600 independent checks. The physical runner passed 177 checks and retained its open assumed-data requirements.

The initial source audit detected two local XML paths and corrected them by clearing only Settings/FilePath; it also exposed a scanner self-match that was corrected. A reviewed source candidate passed the file/path/credential boundary audit. A normalized 12-word English overlap screen against both locally held PDFs reported zero nonbibliographic matches on that candidate (1436 + 1006 PDF pages); mandatory license text and GPL model data were excluded. This does not prove legal clearance or visual/table originality.

Sanitized selected acceptance results are supplied under docs/verification. They preserve numerical test evidence and source hashes while replacing private workspace paths. Use exact commit and artifact manifests when repeating the work. Revision-specific public CI is an additional fresh execution, not a substitute for the recorded native solve evidence.

## Additional boundaries retained

No original reference book or proprietary coefficient table is needed for tests. Assumed examples are not field data. The local 24-request concurrency test is not a long-duration load test. Existing native examples use a limited ideal-mixture model. Site-qualified thermodynamics, vendor performance, detailed mechanical/code design, full environmental inventories and investment approval remain outside the documented software test status.
