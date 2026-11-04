import hashlib
import html
import json
import tempfile
from pathlib import Path
from uuid import UUID

from . import __version__
from .database import ROOT, encode, now
from .errors import Conflict, DesignError
from .reports import render


def _escape(value):
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    return html.escape(str(value))


def _table(values):
    return "<table>"+"".join(f"<tr><th>{_escape(key)}</th><td><pre>{_escape(value)}</pre></td></tr>" for key, value in values.items())+"</table>"


def overview(run, *, packaged=True):
    plan = run["frozen_definition"]["plan"]
    summary = run["summary"]
    rows = {row["step_id"]: row for row in run["workflow"]["runs"]}
    steps = []
    for key in run["frozen_definition"]["compiled"]["execution_order"]:
        row = rows.get(key)
        if row:
            reused = row["provenance"].get("reused_from_run_id")
            steps.append(dict(step=key, method=row["method_slug"], status=row["status"], execution="reused" if reused else "computed" if row["status"] != "blocked" else "blocked",
                              run_id=row["id"], reused_from=reused, error=row["error"]))
    info = dict(plan_id=run["plan_id"], plan_revision=run["plan_revision"], case_id=run["case_id"], case_revision=run["snapshot"]["case"]["revision"],
                run_id=run["id"], parent_run_id=run["parent_run_id"], status=run["status"], constraint_status=summary.get("constraint_status"),
                computed=summary.get("computed_count", 0), reused=summary.get("reused_count", 0), blocked=summary.get("blocked_count", 0), review_status=summary.get("review_status", "not_reviewed"))
    style = "body{font:15px/1.6 'Malgun Gothic',sans-serif;max-width:1100px;margin:32px auto;padding:0 24px;color:#172536}h1,h2{color:#143e68}table{border-collapse:collapse;width:100%;margin:18px 0}th,td{border:1px solid #cad4df;padding:10px;text-align:left;vertical-align:top}th{background:#edf2f7;width:25%}pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:0;font:13px/1.5 Consolas,'Malgun Gothic',monospace}button{padding:9px 16px;cursor:pointer}@media print{.print-toolbar{display:none}}"
    links = "<a href='calculations.html'>상세 계산서</a> · <a href='manifest.json'>파일 무결성 기록</a> · <a href='results.json'>결과 JSON</a>" if packaged else f"<a href='/api/workflows/{_escape(run['workflow_id'])}/report'>상세 계산서</a> · <a href='/api/plan-runs/{_escape(run['id'])}'>결과 JSON</a>"
    return f"<!doctype html><html lang='ko'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{_escape(plan['name'])}</title><style>{style}</style></head><body><div class='print-toolbar'><button type='button' onclick='window.print()'>인쇄 / PDF 저장</button></div><h1>{_escape(plan['name'])}</h1><h2>통합 실행</h2>{_table(info)}<h2>선택 결과</h2>{_table(summary.get('outputs', {}))}<h2>설계 파라미터</h2>{_table(run['parameters'])}<h2>변경 영향</h2>{_table(summary.get('impact', {}))}<h2>제약조건·경고</h2>{_table({key: summary.get(key, []) for key in ('constraint_failures','warnings','failed_steps','output_errors')})}<h2>실행 이력</h2><pre>{_escape(steps)}</pre><p>{links}</p></body></html>"


def _verify_package(files):
    manifest_path = Path(files["manifest"])
    if not manifest_path.is_file():
        raise Conflict("기존 설계 패키지의 manifest가 없습니다.")
    if hashlib.sha256(manifest_path.read_bytes()).hexdigest() != files["manifest_sha256"]:
        raise Conflict("기존 설계 패키지의 manifest가 변경되었습니다.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    directory = manifest_path.parent.resolve()
    for name, expected in manifest["sha256"].items():
        path = (directory/name).resolve()
        if path.parent != directory or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise Conflict("기존 설계 패키지의 파일이 변경되었거나 누락되었습니다.")


def export_package(integration, run_id, output_root=None):
    db = integration.db
    run = integration.get_run(run_id)
    if run["status"] == "running":
        raise Conflict("진행 중인 실행은 패키지로 내보낼 수 없습니다.")
    try:
        folder_name = str(UUID(run["id"]))
    except (ValueError, TypeError):
        raise DesignError("패키지 실행 ID의 형식이 잘못됐습니다.") from None
    existing = db.list("design_package", {"plan_run_id": run_id}, 1)
    root = Path(output_root).expanduser().resolve() if output_root is not None else (ROOT/"output"/"design_packages").resolve()
    destination = (root/folder_name).resolve()
    if destination.parent != root:
        raise DesignError("패키지 출력 경로가 지정 폴더를 벗어났습니다.")
    if existing:
        record = existing[0]
        if output_root is not None and Path(record["files"]["directory"]) != destination:
            raise Conflict("이 실행은 다른 위치에 이미 내보냈습니다.")
        _verify_package(record["files"])
        return record
    if destination.exists():
        raise Conflict("출력 폴더가 이미 존재합니다. 기존 파일은 덮어쓰지 않습니다.")
    root.mkdir(parents=True, exist_ok=True)
    rows = {row["step_id"]: row for row in run["workflow"]["runs"]}
    order = run["frozen_definition"]["compiled"]["execution_order"]
    run_ids = [rows[key]["id"] for key in order if key in rows]
    contents = {
        "index.html": overview(run),
        "calculations.html": render(integration.service, run_ids, run["frozen_definition"]["plan"]["name"], run["case_id"]) if run_ids else "<meta charset='utf-8'><p>저장된 계산 단계가 없습니다.</p>",
        "definition.json": json.dumps(run["frozen_definition"], ensure_ascii=False, indent=2, allow_nan=False),
        "inputs.json": json.dumps({"parameters": run["parameters"], "overrides": run["overrides"], "snapshot": run["snapshot"]}, ensure_ascii=False, indent=2, allow_nan=False),
        "results.json": json.dumps(run, ensure_ascii=False, indent=2, allow_nan=False),
    }
    manifest = dict(schema_version=1, software_version=__version__, plan_run_id=run_id, plan_id=run["plan_id"], plan_revision=run["plan_revision"],
                    case_id=run["case_id"], created_at=now(), sha256={name: hashlib.sha256(content.encode("utf-8")).hexdigest() for name, content in contents.items()})
    with tempfile.TemporaryDirectory(prefix=".design_package_", dir=root) as scratch:
        staging = Path(scratch).resolve()
        if staging.parent != root:
            raise DesignError("임시 출력 경로가 잘못됐습니다.")
        for name, content in contents.items():
            with (staging/name).open("x", encoding="utf-8", newline="") as file:
                file.write(content)
        with (staging/"manifest.json").open("x", encoding="utf-8", newline="") as file:
            json.dump(manifest, file, ensure_ascii=False, indent=2, allow_nan=False)
        staging.rename(destination)
    files = dict(directory=str(destination), overview=str(destination/"index.html"), calculations=str(destination/"calculations.html"),
                 definition=str(destination/"definition.json"), inputs=str(destination/"inputs.json"), results=str(destination/"results.json"), manifest=str(destination/"manifest.json"),
                 manifest_sha256=hashlib.sha256((destination/"manifest.json").read_bytes()).hexdigest())
    return db.insert("design_package", dict(plan_run_id=run_id, case_id=run["case_id"], files_json=encode(files), created_at=now()))
