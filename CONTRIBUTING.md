# Contributing

Use Python 3.11 or later and a fresh virtual environment. Install the source with `python -m pip install -e .`. Run `python -m unittest discover -s tests -t .` and the relevant verification tools before proposing a change.

For a new calculation, define an independently written model with an explicit operating regime, units, coefficient source, invalid-input conditions and numerical limits. Register the slug in `plantdesign/registry.py`. Include a fabricated, source-qualified example in `api_examples.json` and the all-method blueprint. Update the method count assertions intentionally. Regenerate public documentation with `python tools/build_public_docs.py` and coverage with `python tools/audit_source_coverage.py`.

Tests should establish an independent expected result or a useful invariant, not duplicate the implementation line for line. Distinguish analytic reference, fixture contract, mocked native worker, installed-package run, actual native solve and site measurement. A successful mock is not evidence of native-engine physics. Use a new verification output label and retain failed acceptance evidence when a defect is found.

Do not commit reference PDFs, extracted source prose, proprietary tables, engine installations, DB files, credentials, private project data or raw local logs. Retain GPL and third-party attribution. Before public release, run the public-release allowlist review and inspect both the source distribution and wheel. Report issues with minimal shareable inputs and explicit expected units. See docs/REPRODUCIBILITY.md for recovery and continuation procedures.
