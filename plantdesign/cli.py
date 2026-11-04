import argparse
import json
import logging
import sqlite3
import sys
from pathlib import Path

from . import VERIFICATION_STATUS, __version__
from .api import serve
from .database import DEFAULT_DB, Database
from .errors import DesignError
from .jsonio import loads
from .registry import METHODS
from .reports import export
from .service import RESOURCES, DesignService
from .workflow import execute
from .integration import IntegrationService
from .inputs import Inputs


def read_json(path):
    return loads(sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8-sig"))


def output(value, stream=None):
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), file=stream or sys.stdout)


def parser():
    p = argparse.ArgumentParser(prog="plantdesign", description="공장설계 모듈·SQLite·로컬 API")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--db", default=str(DEFAULT_DB), help="SQLite 경로. 하위 명령 앞에 지정")
    sub = p.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="DB 스키마·문헌·모듈 메타데이터 생성")
    init.add_argument("--catalog", help="모듈 목록 JSON 경로")
    modules = sub.add_parser("modules", help="44개 모듈 후보와 구현 상태 조회")
    modules.add_argument("--implemented-only", action="store_true")
    sub.add_parser("methods", help="구현된 계산 방법과 입력 필드 조회")
    sub.add_parser('catalog', help='모듈별 계산 계약·가정 예제 조회 (DB 불필요)')
    for command in ('example', 'describe'):
        action = sub.add_parser(command, help='계산 입력 예제 또는 계약 조회 (DB 불필요)')
        action.add_argument('method', choices=sorted(METHODS))
    calc = sub.add_parser("calculate", help="개별 계산 및 실행 이력 저장")
    calc.add_argument("method", choices=sorted(METHODS))
    calc.add_argument("--input", required=True, help="JSON 입력 경로 또는 -")
    calc.add_argument("--case-id")
    workflow = sub.add_parser("workflow", help="계산 모듈 DAG 실행")
    workflow.add_argument("--input", required=True)
    for command in ("create", "update", "get", "list"):
        action = sub.add_parser(command, help=f"DB 리소스 {command}")
        action.add_argument("resource", choices=sorted(RESOURCES))
        if command in {"update", "get"}:
            action.add_argument("id")
        if command in {"create", "update"}:
            action.add_argument("--input", required=True)
        if command == "list":
            action.add_argument("--filter", action="append", default=[], metavar="KEY=VALUE")
            action.add_argument("--limit", type=int, default=100)
            action.add_argument("--offset", type=int, default=0)
    report = sub.add_parser("report", help="저장된 실행 결과의 HTML 계산서 작성")
    report.add_argument("--run", action="append", required=True, help="반복 지정 가능")
    report.add_argument("--output", required=True)
    report.add_argument("--title", default="공장설계 계산서")
    report.add_argument("--case-id")
    design = sub.add_parser("design", help="통합 설계 계획·증분 실행·시나리오·패키지")
    actions = design.add_subparsers(dest="design_action", required=True)
    for name in ("import", "preview", "run", "scenarios", "compare", "export", "status"):
        action = actions.add_parser(name)
        if name != "import":
            action.add_argument("id", help="계획 ID; export는 실행 ID, status는 프로젝트 ID")
        if name in {"import", "scenarios", "compare"}:
            action.add_argument("--input", required=True)
        elif name in {"preview", "run"}:
            action.add_argument("--input", help="실행 옵션 JSON; 생략하면 기본값")
        elif name == "export":
            action.add_argument("--output-root")
    server = sub.add_parser("serve", help="로컬 HTTP API 시작")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8765)
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    try:
        if args.command in {'catalog', 'example', 'describe'}:
            from . import sdk
            output(sdk.catalog() if args.command == 'catalog' else getattr(sdk, args.command)(args.method))
            return 0
        db = Database(args.db)
        initialized = db.initialize(getattr(args, "catalog", None))
        service = DesignService(db)
        if args.command == "init":
            result = initialized
        elif args.command == "modules":
            result = service.modules()
            if args.implemented_only:
                result = [item for item in result if item["implementation_status"] != "planned"]
        elif args.command == "methods":
            result = [method.metadata() for method in METHODS.values()]
        elif args.command == "calculate":
            result = service.calculate(args.method, read_json(args.input), args.case_id)
        elif args.command == "workflow":
            result = execute(service, read_json(args.input))
        elif args.command == "create":
            result = service.create_resource(args.resource, read_json(args.input))
        elif args.command == "update":
            result = service.update_resource(args.resource, args.id, read_json(args.input))
        elif args.command == "get":
            result = service.get_resource(args.resource, args.id)
        elif args.command == "list":
            filters = {}
            for entry in args.filter:
                if "=" not in entry:
                    raise DesignError("--filter는 KEY=VALUE 형식으로 지정하세요.")
                key, value = entry.split("=", 1)
                if key in filters:
                    raise DesignError("조회 필터는 중복될 수 없습니다.")
                filters[key] = value
            result = service.list_resource(args.resource, filters, args.limit, args.offset)
        elif args.command == "report":
            result = export(service, args.run, args.output, args.title, args.case_id)
        elif args.command == "design":
            integration = IntegrationService(service)
            if args.design_action == "import":
                result = integration.import_blueprint(read_json(args.input))
            elif args.design_action == "preview":
                result = integration.preview(args.id, read_json(args.input) if args.input else {})
            elif args.design_action == "run":
                result = integration.run(args.id, read_json(args.input) if args.input else {})
            elif args.design_action == "scenarios":
                result = integration.scenarios(args.id, read_json(args.input))
            elif args.design_action == "compare":
                r = Inputs(read_json(args.input))
                ids = r.array("run_ids")
                metrics = r.array("metrics") if r.has("metrics") else None
                r.finish()
                result = integration.compare(args.id, ids, metrics)
            elif args.design_action == "export":
                result = integration.export_package(args.id, args.output_root)
            else:
                result = integration.project_status(args.id)
        else:
            output({"listening": f"http://{args.host}:{args.port}", "database": str(db.path),
                    "verification_status": VERIFICATION_STATUS})
            sys.stdout.flush()
            serve(service, args.host, args.port)
            return 0
        output(result)
        execution = args.command in {"calculate", "workflow"} or (args.command == "design" and args.design_action in {"run", "scenarios"})
        return 2 if execution and result["status"] != "succeeded" else 0
    except DesignError as exc:
        output({"error": exc.as_dict()}, sys.stderr)
        return 2
    except (OSError, sqlite3.Error, ValueError) as exc:
        output({"error": {"code": "storage_or_input_error", "message": str(exc)}}, sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
