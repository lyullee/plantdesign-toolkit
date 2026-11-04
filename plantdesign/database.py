import hashlib
import json
import sqlite3
from contextvars import ContextVar
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .errors import Conflict, DesignError, NotFound
from .registry import METHODS
from . import VERIFICATION_STATUS

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "plantdesign.sqlite3"
TABLES = {"source_document", "module_catalog", "calculation_method", "project", "design_case", "chemical",
          "property_value", "equipment", "stream", "connection", "reference_data", "workflow_run",
          "calculation_run", "document_revision", "audit_event", "design_plan", "plan_run", "scenario_batch", "design_package", "dwsim_study"}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(encode(value).encode("utf-8")).hexdigest()


def decode(row):
    if row is None:
        return None
    return {key[:-5] if key.endswith("_json") else key:
            (json.loads(value) if value is not None else None) if key.endswith("_json") else value
            for key, value in dict(row).items()}


class Database:
    def __init__(self, path=DEFAULT_DB):
        self.path = Path(path).expanduser().resolve()
        self._active_connection = ContextVar("plantdesign_transaction", default=None)
        self._session_connection = ContextVar("plantdesign_session", default=None)

    @contextmanager
    def session(self):
        """Reuse a connection in this execution context, with independent short transactions."""
        if self._session_connection.get() is not None or self._active_connection.get() is not None:
            yield
            return
        with self.connection() as con:
            token = self._session_connection.set(con)
            try:
                yield
            finally:
                self._session_connection.reset(token)

    @contextmanager
    def connection(self):
        active = self._active_connection.get()
        if active is not None:
            yield active
            return
        shared = self._session_connection.get()
        if shared is not None:
            try:
                with shared:
                    yield shared
            except sqlite3.IntegrityError as exc:
                raise Conflict(f"DB 참조 또는 고유값 제약을 위반했습니다: {exc}") from exc
            return
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            with connection:
                yield connection
        except sqlite3.IntegrityError as exc:
            raise Conflict(f"DB 참조 또는 고유값 제약을 위반했습니다: {exc}") from exc
        finally:
            connection.close()

    @contextmanager
    def transaction(self, *, readonly=False):
        if self._active_connection.get() is not None:
            yield self._active_connection.get()
            return
        with self.connection() as con:
            token = self._active_connection.set(con)
            try:
                con.execute("BEGIN" if readonly else "BEGIN IMMEDIATE")
                yield con
            finally:
                self._active_connection.reset(token)

    def initialize(self, catalog_path=None):
        if self._active_connection.get() is not None:
            raise DesignError("DB 초기화는 자료 변경 트랜잭션 밖에서 실행하세요.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        explicit_catalog = catalog_path is not None
        catalog_path = Path(catalog_path) if explicit_catalog else Path(__file__).with_name("module_catalog.json")
        if not catalog_path.is_file() and not explicit_catalog:
            catalog_path = ROOT / "analysis" / "module_catalog.json"
        if not catalog_path.is_file():
            raise DesignError(f"모듈 목록 JSON을 찾을 수 없습니다: {catalog_path}")
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        with self.connection() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
            con.execute("INSERT OR IGNORE INTO schema_version(version, applied_at) VALUES(1, ?)", (now(),))
            con.execute("INSERT OR IGNORE INTO schema_version(version, applied_at) VALUES(2, ?)", (now(),))
            con.execute("INSERT OR IGNORE INTO schema_version(version, applied_at) VALUES(3, ?)", (now(),))
            for document_id, item in catalog["documents"].items():
                con.execute("INSERT INTO source_document VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,metadata_json=excluded.metadata_json",
                            (document_id, item["title"], encode(item)))
            for item in catalog["modules"]:
                con.execute("INSERT INTO module_catalog VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,category=excluded.category,development_phase=excluded.development_phase,metadata_json=excluded.metadata_json",
                            (item["id"], item["name"], item["category"], item["development_phase"], encode(item)))
            for method in METHODS.values():
                con.execute("INSERT OR IGNORE INTO calculation_method VALUES(?,?,?,?)", (method.slug, method.version, encode(method.metadata()), now()))
        return {"database": str(self.path), "schema_version": 3, "catalog_modules": len(catalog["modules"]),
                "implemented_methods": len(METHODS), "verification_status": VERIFICATION_STATUS}

    @staticmethod
    def _table(table):
        if table not in TABLES:
            raise DesignError("허용되지 않는 DB 테이블입니다.")
        return table

    def get(self, table, record_id):
        table = self._table(table)
        with self.connection() as con:
            row = con.execute(f"SELECT * FROM {table} WHERE id=?", (record_id,)).fetchone()
        if row is None:
            raise NotFound(f"{table} 레코드가 없습니다: {record_id}")
        return decode(row)

    def list(self, table, filters=None, limit=100, offset=0):
        table = self._table(table)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise DesignError("limit은 1~1000의 정수여야 합니다.")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise DesignError("offset은 0 이상의 정수여야 합니다.")
        allowed = {"project_id", "case_id", "chemical_id", "property_name", "dataset_version", "kind", "workflow_id", "status", "method_slug", "entity_id", "entity_type", "plan_id", "plan_run_id", "run_kind"}
        filters = filters or {}
        if set(filters) - allowed:
            raise DesignError("지원하지 않는 조회 필터입니다.")
        conditions = " AND ".join(f"{key}=?" for key in filters)
        query = f"SELECT * FROM {table}" + (f" WHERE {conditions}" if conditions else "")
        order = "id" if table in {"module_catalog", "source_document"} else "created_at DESC, id"
        with self.connection() as con:
            rows = con.execute(f"{query} ORDER BY {order} LIMIT ? OFFSET ?", (*filters.values(), limit, offset)).fetchall()
        return [decode(row) for row in rows]

    def insert(self, table, values, *, audit=False):
        table = self._table(table)
        values = {"id": str(uuid4()), **values}
        columns = ",".join(values)
        placeholders = ",".join("?" for _ in values)
        with self.connection() as con:
            con.execute(f"INSERT INTO {table}({columns}) VALUES({placeholders})", tuple(values.values()))
            record = decode(con.execute(f"SELECT * FROM {table} WHERE id=?", (values["id"],)).fetchone())
            if audit:
                self._audit(con, table, record, "create")
        return record

    def revise(self, table, record_id, expected_revision, values):
        table = self._table(table)
        values = {**values, "updated_at": now()}
        assignments = ",".join(f"{key}=?" for key in values)
        with self.connection() as con:
            changed = con.execute(f"UPDATE {table} SET {assignments},revision=revision+1 WHERE id=? AND revision=?",
                                  (*values.values(), record_id, expected_revision))
            if changed.rowcount != 1:
                raise Conflict("리비전이 변경되었습니다. 최신 레코드를 읽고 다시 저장하세요.")
            record = decode(con.execute(f"SELECT * FROM {table} WHERE id=?", (record_id,)).fetchone())
            self._audit(con, table, record, "update")
        return record

    @staticmethod
    def _audit(con, table, record, action):
        con.execute("INSERT INTO audit_event(entity_type,entity_id,revision,action,snapshot_json,created_at) VALUES(?,?,?,?,?,?)",
                    (table, record["id"], record["revision"], action, encode(record), now()))

    def finish_run(self, record_id, status, *, result=None, error=None):
        with self.connection() as con:
            row = con.execute("SELECT provenance_json FROM calculation_run WHERE id=?", (record_id,)).fetchone()
            if row is None:
                raise NotFound(f"계산 실행이 없습니다: {record_id}")
            provenance = json.loads(row["provenance_json"])
            provenance["result_hash"] = digest(result) if result is not None else None
            con.execute("UPDATE calculation_run SET status=?,result_json=?,error_json=?,provenance_json=?,finished_at=? WHERE id=? AND status='running'",
                        (status, encode(result) if result is not None else None, encode(error) if error is not None else None, encode(provenance), now(), record_id))
        return self.get("calculation_run", record_id)

    def finish_workflow(self, record_id, status, error=None):
        with self.connection() as con:
            con.execute("UPDATE workflow_run SET status=?,error_json=?,finished_at=? WHERE id=? AND status='running'",
                        (status, encode(error) if error else None, now(), record_id))
        return self.get("workflow_run", record_id)
