"""python tools/verify.py --label integration_final : 여섯 단계 시험과 증거 기록."""

import argparse
import hashlib
import html
import json
import os
import re
import sys
import time
import unittest
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PHASES = {"InputValidationTests": "입력 검사", "FormulaTests": "계산식 확인", "ExtremeValueTests": "극단적인 값 확인",
          "IntegrationTests": "모듈 연결 확인", "RegressionTests": "기존 기능 재확인", "EndToEndTests": "전체 계산 실행"}


def write_html(report, folder):
    esc = lambda value: html.escape(str(value))
    relative = lambda value: Path(value).resolve().relative_to(folder.resolve()).as_posix()
    rows = []
    for phase, counts in report["phases"].items():
        total = sum(counts.values())
        rows.append(f"<tr><th>{esc(phase)}</th><td>{total}</td><td>{counts.get('passed', 0)}</td><td>{total-counts.get('passed', 0)}</td></tr>")
    baseline_path = Path(report["baseline_path"])
    baseline_text = ""
    if baseline_path.is_file():
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        failures = sum(test["status"] != "passed" for test in baseline["tests"])
        baseline_text = f"<p>비교 기준 {esc(baseline.get('label', baseline_path.parent.name))}: {baseline['tests_run']}개 항목 중 {failures}개 실패·오류. 현재 {report['tests_run']}개 항목으로 회귀 시험을 수행했습니다.</p>"
    details, artifacts = [], []
    for test in report["tests"]:
        payload = json.dumps({"evidence": test["evidence"], "error": test["error"]}, ensure_ascii=False, indent=2)
        details.append(f"<details><summary>{esc(test['status'])} · {esc(test['test'])}</summary><pre>{esc(payload)}</pre></details>")
        if test["test"].endswith("test_persistent_acceptance_artifacts"):
            for item in test["evidence"]:
                if "report" in item:
                    artifacts.append(f"<li><a href='{esc(relative(item['report']))}'>{item.get('step_count', 10)}단계 전체 계산서</a> · DB: <a href='{esc(relative(item['database']))}'>{esc(Path(item['database']).name)}</a></li>")
                    if item.get("workflow_file"):
                        artifacts.append(f"<li><a href='{esc(relative(item['workflow_file']))}'>전체 입력·결과·이력 · {item.get('step_count', 10)}단계</a></li>")
    method_rows = "".join(f"<tr><td>{esc(item['slug'])}</td><td>{esc(item['name'])}</td><td>{esc(item['scope'])}</td></tr>" for item in report["methods"])
    status = "전체 통과" if report["successful"] else "실패 항목 있음"
    body = f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>공장설계 소프트웨어 검증</title><style>
body{{font:15px/1.65 'Malgun Gothic',sans-serif;max-width:1100px;margin:36px auto;padding:0 24px;color:#172536}}
h1,h2{{color:#143e68}}table{{border-collapse:collapse;width:100%;margin:20px 0}}th,td{{padding:10px;border:1px solid #cad4df;text-align:left}}
thead{{background:#eaf0f7}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.5 Consolas,'Malgun Gothic',monospace}}
details{{border-bottom:1px solid #dae1e9;padding:9px 0}}summary{{cursor:pointer}}.status{{font-size:24px;font-weight:bold;color:#17623c}}
</style></head><body><h1>공장설계 소프트웨어 검증</h1><p class="status">{status} · {report['tests_run']}개 시험</p>
<p>버전 {esc(report['software_version'])} · 기록 시각(UTC) {esc(report['generated_at_utc'])} · 실행 {report['seconds']:.3f}초</p>
{baseline_text}<table><thead><tr><th>시험 종류</th><th>항목</th><th>통과</th><th>실패·오류</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<h2>검증한 계산 방법 · {len(report['methods'])}개</h2><table><thead><tr><th>방법</th><th>이름</th><th>적용범위</th></tr></thead><tbody>{method_rows}</tbody></table>
<h2>전체 계산 증거</h2><ul>{''.join(artifacts)}<li><a href="acceptance_workflow.json">전체 실행 입력·결과·이력 JSON</a></li>
<li><a href="results.json">개별 시험 결과·기준값·허용오차·소스 해시</a></li><li><a href="test_log.txt">전체 실행 로그</a></li></ul>
<p>기본 비교 오차: 상대 1e-9, 절대 1e-12. 극소값은 절대오차 0과 시험별 상대오차를 사용합니다. 수치 허용오차는 각 증거에 기록합니다.</p>
<p>{esc(report['scope'])}</p><h2>개별 시험</h2>{''.join(details)}</body></html>"""
    (folder / "verification_report.html").write_text(body, encoding="utf-8")


class RecordedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records = []

    def startTest(self, test):
        self.started = time.perf_counter()
        super().startTest(test)

    def record(self, test, status, error=None):
        self.records.append({"test": test.id(), "phase": getattr(test, "verification_phase", PHASES.get(type(test).__name__, "기타")), "status": status,
                             "seconds": time.perf_counter()-self.started, "evidence": getattr(test, "evidence", []), "error": error})

    def addSuccess(self, test):
        self.record(test, "passed")
        super().addSuccess(test)

    def addFailure(self, test, err):
        self.record(test, "failed", self._exc_info_to_string(err, test))
        super().addFailure(test, err)

    def addError(self, test, err):
        self.record(test, "error", self._exc_info_to_string(err, test))
        super().addError(test, err)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="integration_final")
    parser.add_argument("--baseline", help="비교 기준 results.json 경로")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.label):
        parser.error("label은 영문·숫자·밑줄·하이픈만 사용할 수 있습니다.")
    folder = ROOT / "output" / "verification" / args.label
    baseline_path = Path(args.baseline).expanduser().resolve() if args.baseline else ROOT/"output"/"verification"/"stage2_final"/"results.json"
    if args.baseline and not baseline_path.is_file():
        parser.error("비교 기준 results.json을 찾을 수 없습니다.")
    folder.mkdir(parents=True, exist_ok=True)
    os.environ["PLANTDESIGN_VERIFICATION_OUTPUT"] = str(folder)
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
    started = time.perf_counter()
    with (folder / "test_log.txt").open("w", encoding="utf-8") as log:
        result = unittest.TextTestRunner(stream=log, verbosity=2, resultclass=RecordedResult).run(suite)
    summary = {phase: dict(Counter(record["status"] for record in result.records if record["phase"] == phase)) for phase in PHASES.values()}
    from plantdesign import __version__
    from plantdesign.registry import METHODS
    paths = [path for directory in ("plantdesign", "tests", "tools") for path in (ROOT/directory).rglob("*.py")]
    paths += list((ROOT/"examples").rglob("*.json"))
    paths += [ROOT/"plantdesign"/"schema.sql", ROOT/"plantdesign"/"module_catalog.json", ROOT/"pyproject.toml", ROOT/"README.md"]
    paths += [ROOT/'plantdesign/api_examples.json',ROOT/'plantdesign/dwsim_example.json',ROOT/'plantdesign/dwsim_presets.json',ROOT/'plantdesign/dwsim_process.json',*sorted((ROOT/'plantdesign/models').glob('*')),*sorted((ROOT/'tests/fixtures').glob('*.json')),ROOT/'start-api.ps1',ROOT/'run.ps1']
    paths += [ROOT/'plantdesign/assessment_basis.json',ROOT/'plantdesign/source_coverage.json',ROOT/'plantdesign/source_coverage.html']
    paths += [ROOT/'plantdesign/assessment_risk.json']
    paths += [ROOT/'plantdesign/method_contracts.json',ROOT/'LICENSE',ROOT/'THIRD_PARTY_NOTICES.md',ROOT/'MANIFEST.in',ROOT/'CITATION.cff']
    report = {"generated_at_utc": datetime.now(timezone.utc).isoformat(), "label": args.label, "tests_run": result.testsRun,
              "successful": result.wasSuccessful(), "seconds": time.perf_counter()-started, "phases": summary,
              "software_version": __version__, "python_version": sys.version,
              "baseline_path": str(baseline_path), "methods": [method.metadata() for method in METHODS.values()],
              "source_sha256": {str(path.relative_to(ROOT)).replace('\\', '/'): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(paths)},
              "scope": f"{len(METHODS)}개 계산 방법의 1·2차 예비설계 범위·SQLite·CLI·로컬 HTTP·DAG·통합 설계 계획·증분 실행·시나리오·자료 스냅샷·설계 패키지. 예제 데이터는 가정값이며 현장 설계 승인·최신 규격 검증은 포함하지 않음.",
              "tests": result.records}
    (folder / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    write_html(report, folder)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("label", "tests_run", "successful", "seconds", "phases")}, ensure_ascii=False, indent=2))
    for record in result.records:
        if record["status"] != "passed":
            print(record["test"]+"\n"+record["error"])
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
