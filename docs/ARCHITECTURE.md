# Architecture and data contracts

## Execution layers

1. `calculations/*.py`: scoped numerical functions. They accept plain dictionaries and return values/units, normalized inputs, assumptions, warnings and checks. They do not own a project DB or network server.
2. `registry.py`: maps 67 method slugs to handlers, source-family IDs, required/optional keys, equations, scope and method version. A method's return data must be JSON-safe and finite where numerical values are defined.
3. `sdk.py`: public pure calculation/discovery API plus explicit `open_service`. Bundled documentation contracts are cached as read-only metadata and copied for callers; this cache is separate from calculation-result reuse.
4. `service.py` / `database.py`: validate resources, resolve versioned reference bindings, persist calculation runs, revisions, audits and results in SQLite.
5. `workflow.py` / `integration.py`: validate dependencies and bounds, compile parameters/references, execute a DAG, maintain immutable plan/run snapshots, compare scenarios and reuse verified results.
6. `api.py` / `api_resources.py` / `cli.py`: JSON HTTP and command-line transports over the same services. Generated report/ZIP endpoints validate the stored package manifest before serving files.
7. `dwsim.py` / `dwsim_worker.py` / `dwsim_workbench.py` / `dwsim_process.py`: optional process-isolated native engine, durable study/scenario state, typed native snapshot validation, topology and independent balance audits.
8. `process_assessment.py`: native-reference-linked economic/environmental and correlated-risk plans.

## Pure result vs persisted run

`sdk.calculate(slug, inputs)` returns the calculator result and raises a domain error for invalid input. `service.calculate(slug, inputs, case_id=None)` returns a persisted run record with ID, status, original input, result or error, timestamps, source/provenance and method version. A failed run can therefore be inspected later. Always distinguish the outer run from its inner `result`.

## SQLite boundaries

The SQLite path is explicit and independent of the Python package. Foreign keys are enabled, WAL is initialized, writes use short transactions, and schema versions 1–3 are recorded. Existing local DBs are not uploaded. The default source-checkout DB is under `data/`; an installed/read-only package should use an explicit writable user-selected DB path.

ContextVar separates connection/transaction state by execution context. A session reuses its connection without making the whole plan one transaction. Completed step commits remain available after a later failure. Optimistic revision updates perform a revision-checked update; a stale request fails rather than winning by arrival order. Test concurrency here is bounded local concurrency, not a throughput SLA.

## Bindings and reuse

- `$param`: named plan parameter, optionally with a JSON Pointer into its value.
- `$ref`: preceding step result, such as `step#/values/heat_duty`.
- `$reference`: a stored reference-data record and pointer. Revision/content context is included in provenance.

Compilation checks graph references and cycles, preserves units in bound values, and freezes the case/reference context used by the run. Reuse compares the calculation fingerprint, method version, case, data/revision context, result hash and eligible completion status. A reused run points to its source run and preserves lineage. Parameter changes affect downstream steps; unrelated valid work can be reused. Model/version changes invalidate reuse rather than treating different implementations as equivalent.

## Native process and assessment boundary

A study stores the submitted definition, engine/model identity, scenario statuses and native snapshots. Background completion is distinct from HTTP submission (202). Failed native scenarios are retained and are not converted into economic successes. A process assessment verifies that the stored native reference belongs to the same case and that the stored content/snapshot hashes agree.

Physical quantities enter utility/feed/product inventory; explicit prices, quotes, factors and dispositions enter the economic/environmental basis. Capital, annual operating costs, revenue, cash flows and environmental inventories remain separate outputs. Changing a price does not change the physical emissions inventory. Correlated-risk sampling changes allowed prices/factors at fixed physical quantities; it cannot substitute unverified process states.

## HTTP envelope

JSON requests require Content-Type and Content-Length, reject duplicate keys/nonfinite values, and are bounded at 1 MiB. Exact byte count is checked on EOF. A malformed request returns a JSON error; a completed but failed calculation returns its recorded failed run. The local server does not implement accounts, remote authorization, TLS termination, request rate limiting or a production reverse proxy. Those are deployment concerns beyond this localhost research API.

## Contracts and examples

`method_contracts.json` contains the generated top-level input/output contract used by SDK/API discovery. `api_examples.json` supplies independent assumed inputs and a small integration blueprint. README tables, machine-readable documentation and example JSON files are generated from registered methods and actual calculated outputs. Conditional nested structures can differ by mode; the example is a reproducible specimen, not proof that every branch shares one schema.
