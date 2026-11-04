# Reproduce, diagnose and continue development

## 1. Establish the exact revision

Record `git rev-parse HEAD`, `python --version`, `python -m plantdesign --version`, OS, installed package location and the chosen DB path. Use a new virtual environment and explicit DB path. The first public commit is a snapshot of prior local development; do not invent old commits or infer a version's test result from the current suite.

```bash
python -m venv .venv
# Activate it using your shell, then:
python -m pip install -e .
python -m unittest discover -s tests -t .
python tools/verify.py --label acceptance_new_revision
```

Ordinary verification uses fixtures/mocks where native engine calls would otherwise be needed. It does not require the original PDFs, external installation or a production DB. Read verification reports for each test's actual evidence and tolerances.

## 2. Reproduce independent modules and contracts

```bash
python -m plantdesign describe thermal.exchanger_rating
python -m plantdesign example thermal.exchanger_rating
```

Use `sdk.example(slug)` to obtain an independent input copy, then `sdk.calculate`. The README contains all parameters and full input JSON. Full result examples under docs/module_examples include assumptions and units. Regenerate them only after understanding any numerical change:

```bash
python tools/build_public_docs.py
python tools/audit_source_coverage.py
```

Neither command needs the proprietary references. The source audit can preserve historical page identifiers without access to private extracted text. Original coefficient tables are not available in this distribution.

## 3. Reproduce integration, reuse and reports

Create a fresh DB, import `examples/integrated_project.json`, run its plan twice and verify the second run's reused count and lineage. Change one parameter and inspect the compiled execution order and affected steps. Do not alter stored result hashes to force reuse. For a suspected cache defect, compare a fresh DB, a forced computation and an ordinary reuse run at the same version and basis.

The 14-step closed-loop fixture checks a specific assumed liquid loop and its boundaries. The 67-method blueprint is software coverage, not a single physically solved plant. Package exports include report HTML, definitions, inputs, results and a DB-anchored manifest. Tampered artifacts should fail the integrity check before download.

## 4. Reproduce an installed distribution

```bash
python tools/verify_installed_package.py --label clean_installed_revision
```

Use a new label. This builds an offline wheel from a controlled source copy, creates a new venv, installs with no dependency downloads, launches Python with `-I`, verifies the imported package is inside that environment, executes 67 pure calculations and 67 HTTP calls/readbacks, checks 14-step reuse and bundled native model hashes/presets. Build tooling must already be installed: setuptools >=77, pip and venv support. Native DWSIM solves are not part of this installed-package check.

For public artifacts, build from the reviewed public staging repository, not the private project root. Inspect both wheel and sdist file lists. `MANIFEST.in` and the public source allowlist exclude PDFs, original text extracts, external engines, local DBs and raw history.

## 5. Reproduce the actual engine, separately

Obtain DWSIM from its official source, review its dependencies/licenses and select a Python.NET-compatible interpreter. Set `DWSIM_BIN`, `PLANTDESIGN_DWSIM_PYTHON` and runtime when needed. Record engine version and SHA-256 of every model. The historical native run used Windows/DWSIM 9.0.5; compatibility of a different version is an additional task.

```bash
python tools/verify_dwsim_process.py --label native_new_revision
```

Inspect the script's options before execution. Then inspect the native process report and independent balances. A study's `succeeded` flag alone does not establish physical validity. For assessment/risk continuation, first generate the native study/reference DB required by the relevant `verify_process_assessment.py` or `verify_refinement_live.py` options; do not silently replace it with mocks.

## 6. Physical and economic/environmental follow-up

Run `python tools/verify_physics.py --label physics_new_revision`. Inspect remaining findings and assumed boundary conditions, not just the number of passing comparisons. For a real project replace property/heat-transfer/kinetic/vendor data, prices and factors with source-qualified data. Keep original and revised cases separate.

When changing economics, check tax/discount/depreciation conventions and reproduce a hand-computed case. Carbon price must change the carbon cost without changing the underlying physical emission inventory. Unit conversion and annual operating hours should obey their documented invariants. Sampling comparisons need a fixed seed and common draws; Monte Carlo quantiles are not guaranteed empirical forecast intervals.

## 7. Preserve and recover data

Do not copy only a live `.sqlite3` file while ignoring WAL state. Stop the local server cleanly or use SQLite's backup API for a consistent backup, then verify integrity and keep the source file. Work on a copy for migrations or destructive diagnostics. Do not publish a real project DB.

After a calculation failure, inspect status/error and completed-step histories. Resume through the integration service so it can validate reusable completed work. After a native worker interruption, inspect the study recovery status and retain successful scenario snapshots. Never edit a failed scenario into a success merely to produce a comparison table.

## 8. What to attach to a future issue or handoff

Provide version/commit, method slug, minimal shareable input JSON, original units, expected result and its independent derivation, actual error/result JSON, relevant assumptions, DB schema version and whether the failure reproduces on a fresh DB. Include engine/model versions only for a native issue. Exclude tokens, private paths, actual customer process data and original reference PDFs. Preserve failed acceptance evidence locally, and publish only reviewed/sanitized summaries.
