import hashlib
import html
import json
from pathlib import Path

from .database import encode, now
from .errors import DesignError


def escape(value):
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    return html.escape(str(value))


def table(values, units=None):
    units = units or {}
    rows = "".join(f"<tr><th>{escape(key)}</th><td><pre>{escape(value)}</pre></td><td>{escape(units.get(key, ''))}</td></tr>" for key, value in values.items())
    return f"<table><thead><tr><th>항목</th><th>값</th><th>단위</th></tr></thead><tbody>{rows}</tbody></table>"


def render(service, run_ids, title="공장설계 계산서", case_id=None):
    if not isinstance(run_ids, list) or not run_ids or len(run_ids) > 1000 or any(not isinstance(item, str) for item in run_ids):
        raise DesignError("계산서에는 1~1000개의 run id 문자열이 필요합니다.")
    if not isinstance(title, str) or not title.strip():
        raise DesignError("계산서 제목이 필요합니다.")
    runs = [service.get_resource("runs", run_id) for run_id in run_ids]
    case_ids = {run["case_id"] for run in runs}
    if case_id is not None and case_ids != {case_id}:
        raise DesignError("계산서의 모든 실행은 지정한 case_id에 속해야 합니다.")
    if case_id is None and len(case_ids) == 1:
        case_id = next(iter(case_ids))
    parts = ["<div class='print-toolbar'><button type='button' onclick='window.print()'>인쇄 / PDF 저장</button></div>", f"<h1>{escape(title)}</h1><p>생성 시각(UTC): {escape(now())}</p>",
             "<p>상태: software_tested. 기본 계산식·입력·극단값·연결·전체 실행의 소프트웨어 시험을 수행한 버전입니다. 개별 설계 케이스의 승인 상태와는 별개입니다.</p>"]
    if case_id:
        snapshots = [run["provenance"].get("case") for run in runs]
        if all(snapshot and snapshot.get("id") == case_id and snapshot == snapshots[0] for snapshot in snapshots):
            case, label = snapshots[0], "설계 케이스 (실행 시점)"
        else:
            case, label = service.get_resource("cases", case_id), "설계 케이스 (현재 등록값; 실행 시점은 개별 근거 참조)"
        parts.append(f"<h2>{label}</h2>{table(case)}")
    for run in runs:
        parts.append(f"<section><h2>{escape(run['method_slug'])}</h2><p>실행 ID: {escape(run['id'])} / 상태: {escape(run['status'])} / 계산 방법 버전: {escape(run['method_version'])}</p>")
        result = run["result"]
        parts.append(f"<h3>원본 입력</h3>{table(run['inputs'])}")
        if result:
            parts.append(f"<h3>SI 정규화 입력</h3>{table(result['normalized_inputs'], result['input_units'])}")
            parts.append(f"<h3>계산 결과</h3>{table(result['values'], result['units'])}")
            parts.append(f"<h3>가정·경고·제약조건</h3>{table({key: result[key] for key in ('assumptions', 'warnings', 'checks')})}")
        if run["error"]:
            parts.append(f"<h3>오류</h3>{table(run['error'])}")
        parts.append(f"<details><summary>문헌 근거·데이터 버전·설계 케이스 스냅샷</summary><pre>{escape(run['provenance'])}</pre></details></section>")
    style = "body{font:15px/1.6 'Malgun Gothic',sans-serif;color:#172536;max-width:1120px;margin:36px auto;padding:0 24px}h1,h2{color:#143e68}table{border-collapse:collapse;width:100%;margin:14px 0 24px}th,td{border:1px solid #cbd5df;padding:9px;text-align:left;vertical-align:top}thead{background:#eaf0f7}pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:0;font:13px/1.5 Consolas,'Malgun Gothic',monospace}section{margin:32px 0;border-top:2px solid #a8b8c9;padding-top:16px}details{margin:20px 0}@media print{section{break-before:page}details>pre{display:block}body{margin:0;max-width:none}}"
    style += '.print-toolbar{margin:0 0 20px}.print-toolbar button{padding:9px 16px;cursor:pointer}@media print{.print-toolbar{display:none}}'
    return f"<!doctype html><html lang='ko'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{escape(title)}</title><style>{style}</style></head><body>{''.join(parts)}</body></html>"


def export(service, run_ids, output_path, title="공장설계 계산서", case_id=None):
    content = render(service, run_ids, title, case_id)
    path = Path(output_path).expanduser().resolve()
    if path.suffix.lower() != ".html":
        raise DesignError("계산서 출력 확장자는 .html이어야 합니다.")
    if path.exists():
        raise DesignError("출력 파일이 이미 있습니다. 새 파일명을 지정하세요.", code="output_exists", status=409)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as file:
        file.write(content)
    cases = {service.get_resource("runs", item)["case_id"] for item in run_ids}
    resolved_case = case_id if case_id is not None else next(iter(cases)) if len(cases) == 1 else None
    return service.db.insert("document_revision", {"case_id": resolved_case, "title": title,
                             "run_ids_json": encode(run_ids), "file_path": str(path),
                             "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest(), "created_at": now()})
