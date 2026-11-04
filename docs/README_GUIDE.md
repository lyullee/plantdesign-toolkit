# PlantDesign Toolkit

**공장설계·공정 계산을 위한 Python / HTTP API — version {{VERSION}}**

PlantDesign Toolkit is a research-alpha collection of **67 explicit calculation methods** for process plant design, equipment screening, techno-economic assessment and environmental accounting. Calculators can run independently, or exchange versioned values through a persisted calculation graph. The package includes Python APIs, a CLI, a local JSON HTTP server, SQLite persistence and an optional DWSIM bridge. There is no application web UI.

**모듈의 목적·필수/선택 입력·단위·입력 예제·출력 파라미터를 이 README 아래에 모두 공개합니다.** The tables are visible in the README, rather than confined to another document or a collapsed section. Nested example structures are shown as complete JSON inputs; complete structured output examples are linked beside each method.

| Distribution | Location |
|---|---|
| Source / issues | https://github.com/lyullee/plantdesign-toolkit |
| PyPI package | [plantdesign-toolkit 0.11.0](https://pypi.org/project/plantdesign-toolkit/0.11.0/) |
| Zenodo version archive | [DOI: 10.5281/zenodo.23954849](https://doi.org/10.5281/zenodo.23954849) |
| Reviewed release | [v0.11.0](https://github.com/lyullee/plantdesign-toolkit/releases/tag/v0.11.0) |
| Python import | `plantdesign` |
| Command | `plantdesign` |
| License | GPL-3.0-only; retain upstream notices for bundled DWSIM-derived models |
| Status | Research alpha / preliminary design, with bounded software and balance verification |

## Start with a single calculation

Requires Python 3.11 or later. The ordinary calculators have no third-party runtime dependency. DWSIM execution is optional and requires a separately installed engine and compatible Python.NET environment.

```bash
python -m pip install plantdesign-toolkit
```

```python
from plantdesign import sdk

spec = sdk.describe("pump.size")
print(spec["required_inputs"])
print(spec["input_contract"], spec["output_contract"])

inputs = sdk.example("pump.size")  # independent, explicitly assumed example
inputs["volume_flow"] = {"value": 36, "unit": "m3/h"}
result = sdk.calculate("pump.size", inputs)
print(result["values"]["electric_power"], result["units"]["electric_power"])
print(result["assumptions"], result["warnings"], result["checks"])
```

`sdk.calculate()` is a pure calculation interface: it does not open a database or start a server. Invalid inputs raise `plantdesign.errors.DesignError`. Catch `DesignError` when integrating with another application. Unknown methods raise `NotFound`, a domain error. Do not interpret a nonempty result as approval of a plant design.

```python
from plantdesign.errors import DesignError
try:
    result = sdk.calculate("pump.size", inputs)
except DesignError as error:
    print(error.as_dict())
```

## What is an input or output?

- **Method slug:** the stable identifier, for example `thermal.exchanger_rating`.
- **Quantity:** either `{ "value": 3, "unit": "bar" }` or a number in the method's documented SI convention. Supplying units explicitly is recommended at application boundaries. Absolute pressure and pressure difference are distinct dimensions; gauge conversions need an atmospheric reference.
- **Fractions:** decimal 0–1, or an accepted quantity such as `{ "value": 72, "unit": "%" }`. Each method may impose a stricter bound, such as positive efficiency.
- **Money:** currency is explicit in the input context. A money object must use the exact declared unit, such as `USD`, `USD/kg` or `USD/year`. No implicit exchange rate or current price lookup is performed.
- **Nested inputs:** arrays and dictionaries represent streams, equipment, cost items, scenarios, distributions and coefficients. The complete assumed example below each method shows the field names and structure. Required conditional inputs still apply even when a registry entry labels the top-level key optional.
- **Result:** `values` contains numbers, nested records, flags or `null`; `units` contains their reported units. `normalized_inputs` and `input_units` describe the SI interpretation. `assumptions`, `warnings`, `checks`, `method` and `verification_status` carry interpretation and provenance.
- **Conditional outputs:** a quantity that is undefined, indeterminate or inapplicable can be `null`. For example, a product-normalized intensity is undefined when production is zero; a unique IRR is not selected for an ambiguous cash flow. Full examples are representative outputs, not an exhaustive schema for every branch.

The bundled prices, heat-transfer coefficients, kinetics, property tables, emission factors, correlations and distributions are **assumed examples**, not vendor guarantees, current market data or official regional factors. Replace both the value and its source/date/boundary before assessing a real case. No textbook lookup tables are distributed.

## Discover the modules

```python
from plantdesign import sdk
all_methods = sdk.methods()
pump_methods = sdk.methods("E02")
catalog = sdk.catalog()  # 44 organizing families; 67 actual calculation methods
spec = sdk.describe("assessment.process")
```

The 44 family IDs organize the design domain; they are not 44 additional calculators. Some families are implemented through DB, provenance, connections or reporting services. A family being mapped to code does not mean every equation, operating regime or regulatory requirement in a reference work is implemented. See [source coverage](analysis/source_coverage.html) and [remaining work](docs/ROADMAP.md).

## Store calculations in SQLite

```python
from plantdesign import sdk
service = sdk.open_service("data/example.sqlite3")
run = service.calculate("pump.size", sdk.example("pump.size"))
saved = service.get_resource("runs", run["id"])
print(saved["status"], saved["result"])
```

The DB is a separate SQLite file, not data embedded in Python code. `open_service()` explicitly creates/initializes it. The schema version is 3. A separate DBMS server is not required. Persisted calculations store failed runs as well as successful ones; inspect `status` and `error`. Project and case IDs are optional for standalone calculations and required by project-specific integration workflows.

DB resources include projects, cases, chemicals, properties, equipment, streams, connections, reference-data, runs, workflows, plans, plan-runs, plan-batches, design-packages, documents and audit records. Updates use a revision number. A stale competing update returns a conflict rather than silently replacing a newer record. See [architecture and data contracts](docs/ARCHITECTURE.md).

## Connect calculations and compare scenarios

```python
import json
from pathlib import Path
from plantdesign import sdk
from plantdesign.integration import IntegrationService

service = sdk.open_service("data/example.sqlite3")
integration = IntegrationService(service)
blueprint = json.loads(Path("examples/integrated_project.json").read_text(encoding="utf-8"))
created = integration.import_blueprint(blueprint)
baseline = integration.run(created["plan_id"], {})
reused = integration.run(created["plan_id"], {})
batch = integration.scenarios(created["plan_id"], {
    "scenarios": [
        {"name": "baseline", "parameters": {}},
        {"name": "head margin 20%", "parameters": {"head_margin": 0.2}}
    ]
})
print(baseline["status"], reused["summary"], batch["status"])
```

This example uses the repository's `examples/` directory. An installed package also exposes the bundled blueprint in `api_examples.json` or through `GET /api/examples/integrated`. The integration graph supports up to 128 steps and 50 selected outputs. `$ref` connects a preceding result, `$param` binds a plan parameter, and `$reference` binds versioned reference data. The all-method example exercises 67 methods; it is a software coverage fixture, not a claim that all 67 form one physically solved process.

Reuse checks case, method/version, normalized inputs, data revisions, fingerprints and stored result hashes. A reused computation still produces an identifiable run record and lineage. A parameter change recomputes affected downstream steps. Different software versions are not silently treated as the same calculation. See [reproduction and recovery](docs/REPRODUCIBILITY.md).

## CLI

```bash
plantdesign --version
plantdesign methods
plantdesign describe pump.size
plantdesign example pump.size
plantdesign catalog
plantdesign --db data/example.sqlite3 calculate pump.size --input examples/pump.json
plantdesign --db data/example.sqlite3 design import --input examples/integrated_project.json
```

`describe`, `example` and `catalog` do not initialize a DB. Other commands use the selected DB. `python -m plantdesign` is equivalent to the installed entry point. Windows source checkouts can also use `run.ps1` and `start-api.ps1`; `PLANTDESIGN_PYTHON` can select the interpreter. The CLI returns 0 for success, 2 for calculation/input/partial-run failure, and 1 for storage or file-input errors.

## Local HTTP API

```bash
plantdesign --db data/example.sqlite3 serve --host 127.0.0.1 --port 8765
```

| Request | Purpose / input |
|---|---|
| `GET /`, `/health` | JSON discovery and version |
| `GET /api/catalog` | Module families, method contracts and examples |
| `GET /api/methods`, `/api/methods/{slug}` | Method metadata; individual method also includes input/output contracts |
| `GET /api/modules`, `/api/source-coverage` | Organizing families and implemented/remaining scope |
| `GET /api/samples/{slug}` | Assumed input for a method |
| `GET /api/examples/integrated`, `/api/examples/scenarios` | Integration request examples |
| `POST /api/calculations` | `{method, inputs, case_id?}` |
| `POST /api/workflows` | Connected calculation graph |
| `POST /api/workspaces` | `{name, case_name}` atomic project/case creation |
| `POST /api/workspaces/quick` | `{}` create/reuse a standalone calculation workspace |
| `POST /api/design/import` | Import project, references and plan blueprint |
| `POST /api/plans/{id}/preview` | Preview parameter changes |
| `POST /api/plans/{id}/run` | `{parameters?, force?, previous_run_id?, expected_revision?}` |
| `POST /api/plans/{id}/scenarios` | `{parameters?, scenarios:[{name,parameters}]}` |
| `POST /api/plans/{id}/compare` | `{run_ids, metrics?}` |
| `GET /api/{resource}`, `/api/{resource}/{id}` | Filtered/paged list or stored record |
| `POST /api/{resource}` | Create a supported resource |
| `PATCH /api/{resource}/{id}` | Revision-checked update |
| `GET /api/runs/{id}/report`, `/api/workflows/{id}/report`, `/api/plan-runs/{id}/report` | HTML calculation artifact |
| `POST /api/plan-runs/{id}/package` | `{output_root?}` create a report package |
| `GET /api/plan-runs/{id}/package-download` | Download a previously created, hash-checked ZIP |

POST/PATCH require `Content-Type: application/json`. The body limit is 1 MiB and JSON container nesting is limited to 128 levels. Truncated bodies, duplicate keys, nonfinite JSON numbers and malformed JSON are rejected. Successful calculations return 201; failed or partially completed executions return 422 with their recorded status. Other request errors return a JSON `error`. The local server has no user authentication or authorization layer and is intended for the documented localhost use case. HTML reports are generated outputs, not an application UI.

## Optional DWSIM connection

The pure calculators do not import DWSIM. The bridge runs a separately installed engine in a worker process. Configure `DWSIM_BIN`, `PLANTDESIGN_DWSIM_PYTHON` and, if needed, `PLANTDESIGN_DWSIM_RUNTIME`. Installing the `dwsim` extra installs Python.NET, **not the DWSIM engine**. The recorded native-engine tests used DWSIM 9.0.5 on Windows; other engine versions/platforms need their own compatibility verification.

| Request | Purpose |
|---|---|
| `GET /api/dwsim/status`, `POST /api/dwsim/probe` with `{}` | Installation / actual worker probe |
| `GET /api/dwsim/presets` | Pump, heat exchanger, distillation/separation and integrated-process definitions |
| `POST /api/dwsim/studies` | `{case_id,preset_id,scenarios?}`; 202 background submission |
| `GET /api/dwsim/studies/{id}` | Status, scenario results, snapshots and topology |
| `GET /api/dwsim/studies?case_id={id}` | Study history |
| `POST /api/dwsim/studies/{id}/plan` | `{index}` bind a successful scenario to a downstream plan |
| `GET /api/dwsim/assessment-basis` | Assumed economic/environmental basis |
| `POST /api/dwsim/studies/{id}/assessment` | `{basis}` compare successful native scenarios |
| `GET /api/dwsim/assessment-risk` | Assumed uncertainty settings |
| `POST /api/dwsim/studies/{id}/risk` | `{basis,uncertainty_options}` correlated uncertainty comparison |

The integrated native example connects a pump, two-fluid preheater, pressure valves, an eight-stage methanol/water column and a vapor/liquid separator. Its 18 objects and 17 connections are explicit; hot-water utility boundaries are included. It uses a Raoult ideal-mixture basis at an assumed 36 mol% methanol feed. It is not a validated real plant. Native solver completion is checked independently against mass, component and equipment energy balances, with a 1e-5 relative balance threshold for the recorded example.

`assessment.process` uses immutable successful native snapshots for equipment-cost scaling, CAPEX/OPEX, sales, taxes/cash flows, NPV/IRR and disposition-based environmental inventory. `assessment.risk` changes prices and emission factors at fixed process quantities using common seeded draws. It does not re-solve the physical plant per random draw. A heat-recovery target is never automatically subtracted from a solved native duty. See [DWSIM model provenance](docs/DWSIM_MODELS.md).

## Verification, history and resuming work

```bash
python -m unittest discover -s tests -t .
python tools/verify.py --label public_release
python tools/verify_installed_package.py --label installed_public_release
python tools/verify_physics.py --label public_physics
```

Use a new output label for each acceptance run. The six verification phases are input validation, hand-checkable formulas, extreme/boundary values, module connections, regression and end-to-end execution. Historical 0.10.1 verification passed 362 tests; that count is historical, not an automatic guarantee for a later revision. Current release evidence and exact counts are recorded in [verification](docs/VERIFICATION.md).

- [Development history](docs/DEVELOPMENT_HISTORY.md): stages, architectural decisions, detected failures, corrections and evidence locations.
- [Architecture](docs/ARCHITECTURE.md): calculator/SDK/API/DB/DAG/native-worker boundaries and data flow.
- [Reproduction and continuation](docs/REPRODUCIBILITY.md): clean installation, rerun order, caches, DB copies and failure recovery.
- [Verification evidence and limits](docs/VERIFICATION.md): distinguish fixtures, independent formulas, installed-package checks, native solves and physical balance checks.
- [Roadmap](docs/ROADMAP.md): missing detail and data needed for economic/environmental improvements.
- [Third-party notices](THIRD_PARTY_NOTICES.md): DWSIM-derived models and source bibliography.
- [Publication review](docs/PUBLICATION_REVIEW.md): excluded source material and release audit procedure.

## Copyright, attribution and scope

Original prose, PDF pages, extracted textbook text, scanned diagrams, proprietary lookup tables, the external DWSIM installation, local databases and session logs are not part of the public source allowlist. Bibliographic references identify the engineering background without redistributing the books. Code comments explain the model and equations in independently written language. Required open-source license text and attribution remain intact; those notices must not be removed as "duplicate sentences".

Project code is distributed under GPL-3.0-only for a conservative, compatible public distribution with the GPLv3 DWSIM-derived examples. This is not an official DWSIM or textbook-author product. Software checks do not establish code certification, design approval, environmental permitting, investment approval or site validation. The remaining limitations are recorded per method rather than hidden behind a single global status label.

## Contributing and citation

Report a reproducible issue with method slug, version, minimal input, explicit units, expected result and the calculation's assumptions. Use fabricated or shareable data in public issues. A method change should update equations, input/output contracts, assumed examples and the appropriate independent verification. See [CONTRIBUTING](CONTRIBUTING.md) and [CITATION.cff](CITATION.cff). The confirmed 0.11.0 version DOI is https://doi.org/10.5281/zenodo.23954849. See [publication and next-release procedure](docs/PUBLICATION.md) for artifact checksums, the reviewed commit and the difference between automated PyPI publishing and manual Zenodo versioning.

The parameter reference below is generated by `python tools/build_public_docs.py` from registry contracts and executed assumed examples. The generator template is `docs/README_GUIDE.md`. Do not edit generated tables without updating the generator or model metadata.
