import json
import logging
from http import HTTPStatus
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs
from wsgiref.simple_server import WSGIServer, make_server

from . import VERIFICATION_STATUS, __version__
from .errors import DesignError, NotFound
from .inputs import Inputs
from .jsonio import loads
from .registry import METHODS, get_method
from .reports import render
from .service import DesignService
from .workflow import execute
from .integration import IntegrationService
from .api_resources import route as resources_route
from .dwsim import route as dwsim_route
from .dwsim_workbench import DwsimWorkbench

LOG = logging.getLogger(__name__)
MAX_REQUEST_BYTES = 1024 * 1024


class Application:
    def __init__(self, service):
        self.service = service
        self.integration = IntegrationService(service)
        self.dwsim = DwsimWorkbench(service, self.integration)

    def __call__(self, environ, start_response):
        try:
            status, payload, content_type = self.route(environ)
        except DesignError as exc:
            status, payload, content_type = exc.status, {"error": exc.as_dict()}, "application/json"
        except (ValueError, TypeError) as exc:
            status, payload, content_type = 400, {"error": {"code": "bad_request", "message": str(exc)}}, "application/json"
        except Exception:
            LOG.exception("API request failed")
            status, payload, content_type = 500, {"error": {"code": "internal_error", "message": "요청 처리 중 내부 오류가 발생했습니다."}}, "application/json"
        body = payload if isinstance(payload, bytes) else (json.dumps(payload, ensure_ascii=False, allow_nan=False) if content_type == "application/json" else payload).encode("utf-8")
        extra_headers = [("Content-Disposition", 'attachment; filename="plantdesign-package.zip"')] if content_type == 'application/zip' else []
        start_response(f"{status} {HTTPStatus(status).phrase}", [("Content-Type", content_type + ("; charset=utf-8" if content_type != 'application/zip' else '')),
                        ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), *extra_headers])
        return [body]

    @staticmethod
    def body(environ):
        if environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower() != "application/json":
            raise DesignError("Content-Type: application/json이 필요합니다.", status=415)
        try:
            length = int(environ.get("CONTENT_LENGTH", "0"))
        except ValueError:
            raise DesignError("Content-Length 형식을 확인하세요.", status=400) from None
        if not 0 < length <= MAX_REQUEST_BYTES:
            raise DesignError("요청 본문은 1바이트~1MiB여야 합니다.", status=413 if length > MAX_REQUEST_BYTES else 400)
        raw = environ["wsgi.input"].read(length)
        if len(raw) != length:
            raise DesignError("요청 본문이 Content-Length보다 짧습니다. 전체 본문을 다시 전송하세요.", status=400)
        return loads(raw.decode("utf-8-sig"))

    def route(self, environ):
        verb = environ["REQUEST_METHOD"]
        parts = [part for part in environ.get("PATH_INFO", "/").split("/") if part]
        if verb == 'GET' and not parts:
            return 200, {'service': 'plantdesign', 'version': __version__, 'interface': 'api',
                         'health': '/health', 'catalog': '/api/catalog',
                         'methods': '/api/methods', 'modules': '/api/modules',
                         'samples': '/api/samples/{method}', 'calculate': '/api/calculations',
                         'source_coverage': '/api/source-coverage'}, 'application/json'
        if verb == 'GET' and parts == ['api', 'catalog']:
            from .sdk import catalog
            return 200, catalog(), 'application/json'
        from .process_assessment import route as assessment_route
        assessment = assessment_route(self, verb, parts, environ)
        if assessment is not None:
            return assessment
        external = dwsim_route(self, verb, parts, environ)
        if external is not None:
            return external
        resources = resources_route(self, verb, parts, environ)
        if resources is not None:
            return resources
        if verb == "GET" and parts == ["health"]:
            return 200, {"service": "plantdesign", "version": __version__, "verification_status": VERIFICATION_STATUS,
                         "methods": "/api/methods", "modules": "/api/modules"}, "application/json"
        if not parts or parts[0] != "api" or len(parts) < 2:
            raise NotFound("API 경로를 찾을 수 없습니다.")
        resource = parts[1]
        if verb == "POST" and parts == ["api", "design", "import"]:
            return 201, self.integration.import_blueprint(self.body(environ)), "application/json"
        if verb == "GET" and len(parts) == 4 and resource == "projects" and parts[3] == "design-status":
            return 200, self.integration.project_status(parts[2]), "application/json"
        if len(parts) == 4 and resource == "plans" and verb == "POST":
            action, data = parts[3], self.body(environ)
            if action == "preview":
                return 200, self.integration.preview(parts[2], data), "application/json"
            if action == "run":
                run = self.integration.run(parts[2], data)
                return (201 if run["status"] == "succeeded" else 422), run, "application/json"
            if action == "scenarios":
                batch = self.integration.scenarios(parts[2], data)
                return (201 if batch["status"] == "succeeded" else 422), batch, "application/json"
            if action == "compare":
                r = Inputs(data)
                ids = r.array("run_ids")
                metrics = r.array("metrics") if r.has("metrics") else None
                r.finish()
                return 200, self.integration.compare(parts[2], ids, metrics), "application/json"
        if len(parts) == 4 and resource == "plan-runs":
            if verb == "GET" and parts[3] == "report":
                return 200, self.integration.render_report(parts[2]), "text/html"
            if verb == "POST" and parts[3] == "package":
                r = Inputs(self.body(environ))
                root = r.text("output_root") if r.has("output_root") else None
                r.finish()
                return 201, self.integration.export_package(parts[2], root), "application/json"
        if verb == "GET" and resource == "methods":
            if len(parts) == 2:
                return 200, {"items": [method.metadata() for method in METHODS.values()]}, "application/json"
            if len(parts) == 3:
                from .sdk import describe
                return 200, describe(parts[2]), "application/json"
        if verb == "GET" and resource == "modules" and len(parts) == 2:
            return 200, {"items": self.service.modules()}, "application/json"
        if verb == "POST" and resource == "calculations" and len(parts) == 2:
            r = Inputs(self.body(environ))
            slug = r.text("method")
            inputs = r.mapping("inputs")
            case_id = r.raw("case_id", None)
            r.finish()
            run = self.service.calculate(slug, inputs, case_id)
            return (201 if run["status"] == "succeeded" else 422), run, "application/json"
        if verb == "POST" and resource == "workflows" and len(parts) == 2:
            workflow = execute(self.service, self.body(environ))
            return (201 if workflow["status"] == "succeeded" else 422), workflow, "application/json"
        if verb == "GET" and len(parts) == 4 and parts[3] == "report" and resource in {"runs", "workflows"}:
            if resource == "runs":
                run_ids = [parts[2]]
            else:
                workflow = self.service.get_resource("workflows", parts[2])
                run_ids = [run["id"] for run in workflow["runs"]]
            return 200, render(self.service, run_ids), "text/html"
        self.service.resource(resource)
        if len(parts) == 2 and verb == "GET":
            raw_query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
            if any(len(values) != 1 for values in raw_query.values()):
                raise DesignError("조회 인자는 중복될 수 없습니다.", status=400)
            query = {key: values[0] for key, values in raw_query.items()}
            limit, offset = int(query.pop("limit", "100")), int(query.pop("offset", "0"))
            return 200, {"items": self.service.list_resource(resource, query, limit, offset), "limit": limit, "offset": offset}, "application/json"
        if len(parts) == 2 and verb == "POST":
            return 201, self.service.create_resource(resource, self.body(environ)), "application/json"
        if len(parts) == 3 and verb == "GET":
            return 200, self.service.get_resource(resource, parts[2]), "application/json"
        if len(parts) == 3 and verb == "PATCH":
            return 200, self.service.update_resource(resource, parts[2], self.body(environ)), "application/json"
        raise DesignError("이 경로에서 지원하지 않는 요청 방식입니다.", code="method_not_allowed", status=405)


class ThreadedServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


def serve(service: DesignService, host="127.0.0.1", port=8765):
    if not 1 <= port <= 65535:
        raise DesignError("port는 1~65535여야 합니다.")
    with make_server(host, port, Application(service), server_class=ThreadedServer) as server:
        server.serve_forever()
