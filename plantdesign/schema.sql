CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS source_document (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    metadata_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS module_catalog (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    development_phase INTEGER NOT NULL,
    metadata_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS calculation_method (
    slug TEXT NOT NULL,
    version TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (slug, version)
);
CREATE TABLE IF NOT EXISTS project (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS design_case (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES project(id),
    name TEXT NOT NULL,
    basis_json TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_case_project ON design_case(project_id);
CREATE TABLE IF NOT EXISTS chemical (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    cas_number TEXT UNIQUE,
    molecular_weight REAL,
    metadata_json TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS property_value (
    id TEXT PRIMARY KEY,
    chemical_id TEXT NOT NULL REFERENCES chemical(id),
    property_name TEXT NOT NULL,
    value REAL NOT NULL,
    unit TEXT NOT NULL,
    temperature REAL,
    pressure REAL,
    phase TEXT NOT NULL,
    dataset_version TEXT NOT NULL,
    provenance_json TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_property_lookup ON property_value(chemical_id, property_name, dataset_version);
CREATE TABLE IF NOT EXISTS equipment (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL REFERENCES design_case(id),
    tag TEXT NOT NULL,
    kind TEXT NOT NULL,
    specification_json TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(case_id, tag)
);
CREATE TABLE IF NOT EXISTS stream (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL REFERENCES design_case(id),
    tag TEXT NOT NULL,
    phase TEXT NOT NULL,
    mass_flow REAL NOT NULL,
    temperature REAL,
    pressure REAL,
    composition_json TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(case_id, tag)
);
CREATE TABLE IF NOT EXISTS connection (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL REFERENCES design_case(id),
    stream_id TEXT NOT NULL UNIQUE REFERENCES stream(id),
    from_equipment_id TEXT REFERENCES equipment(id),
    to_equipment_id TEXT REFERENCES equipment(id),
    metadata_json TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK(from_equipment_id IS NOT NULL OR to_equipment_id IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS reference_data (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    data_json TEXT NOT NULL,
    provenance_json TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reference_kind ON reference_data(kind);
CREATE TABLE IF NOT EXISTS workflow_run (
    id TEXT PRIMARY KEY,
    case_id TEXT REFERENCES design_case(id),
    name TEXT NOT NULL,
    definition_json TEXT NOT NULL,
    status TEXT NOT NULL,
    error_json TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS calculation_run (
    id TEXT PRIMARY KEY,
    case_id TEXT REFERENCES design_case(id),
    workflow_id TEXT REFERENCES workflow_run(id),
    step_id TEXT,
    method_slug TEXT NOT NULL,
    method_version TEXT NOT NULL,
    status TEXT NOT NULL,
    inputs_json TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    result_json TEXT,
    error_json TEXT,
    provenance_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    FOREIGN KEY(method_slug, method_version) REFERENCES calculation_method(slug, version)
);
CREATE INDEX IF NOT EXISTS idx_run_case ON calculation_run(case_id, created_at);
CREATE INDEX IF NOT EXISTS idx_run_workflow ON calculation_run(workflow_id, step_id);
CREATE TABLE IF NOT EXISTS document_revision (
    id TEXT PRIMARY KEY,
    case_id TEXT REFERENCES design_case(id),
    title TEXT NOT NULL,
    run_ids_json TEXT NOT NULL,
    file_path TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_event (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    action TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS design_plan (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL REFERENCES design_case(id),
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    definition_json TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_plan_case ON design_plan(case_id);
CREATE TABLE IF NOT EXISTS plan_run (
    id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL REFERENCES design_plan(id),
    case_id TEXT NOT NULL REFERENCES design_case(id),
    plan_revision INTEGER NOT NULL,
    parent_run_id TEXT REFERENCES plan_run(id),
    workflow_id TEXT NOT NULL UNIQUE REFERENCES workflow_run(id),
    run_kind TEXT NOT NULL,
    status TEXT NOT NULL,
    parameters_json TEXT NOT NULL,
    overrides_json TEXT NOT NULL,
    frozen_definition_json TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    signatures_json TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    error_json TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_plan_run_history ON plan_run(plan_id, created_at);
CREATE TABLE IF NOT EXISTS scenario_batch (
    id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL REFERENCES design_plan(id),
    case_id TEXT NOT NULL REFERENCES design_case(id),
    baseline_run_id TEXT NOT NULL REFERENCES plan_run(id),
    definition_json TEXT NOT NULL,
    results_json TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS design_package (
    id TEXT PRIMARY KEY,
    plan_run_id TEXT NOT NULL UNIQUE REFERENCES plan_run(id),
    case_id TEXT NOT NULL REFERENCES design_case(id),
    files_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dwsim_study (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL REFERENCES design_case(id),
    name TEXT NOT NULL,
    status TEXT NOT NULL,
    definition_json TEXT NOT NULL,
    results_json TEXT NOT NULL,
    error_json TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_dwsim_study_case ON dwsim_study(case_id,created_at);
