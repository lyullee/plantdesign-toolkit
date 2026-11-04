import json
import math
import os
import subprocess
import sys
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4
from wsgiref.simple_server import WSGIRequestHandler, make_server
from contextlib import contextmanager

from plantdesign.api import Application, ThreadedServer
from plantdesign.database import Database
from plantdesign.reports import export
from plantdesign.service import DesignService
from plantdesign.workflow import execute
from .support import PIPE, ROOT, DatabaseCase


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


@contextmanager
def running_server(service):
    with make_server("127.0.0.1", 0, Application(service), server_class=ThreadedServer, handler_class=QuietHandler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(5)
            if thread.is_alive():
                raise RuntimeError("HTTP 검증 서버가 정상 종료되지 않았습니다.")


class EndToEndTests(DatabaseCase):
    def test_full_workflow_database_and_report(self):
        definition = json.loads((ROOT / "examples" / "workflow.json").read_text(encoding="utf-8"))
        definition["case_id"] = self.case["id"]
        workflow = execute(self.service, definition)
        self.assertEqual(workflow["status"], "succeeded")
        runs = {run["step_id"]: run for run in workflow["runs"]}
        self.assertEqual(len(runs), 10)
        self.close(runs["duty"]["result"]["values"]["heating_duty"], 420000)
        self.close(runs["tank"]["result"]["values"]["total_gross_volume"], 90)
        self.close(runs["exchanger"]["result"]["values"]["lmtd"], 10/math.log(1.25))
        self.close(runs["utility"]["result"]["values"]["annual_steam_mass"], 5760000)
        self.assertTrue(all(run["case_id"] == self.case["id"] and run["finished_at"] for run in runs.values()))
        self.assertGreater(runs["capex"]["result"]["values"]["total_capital"], 0)
        self.assertGreater(runs["opex"]["result"]["values"]["annual_operating_cost"], 0)
        record = export(self.service, [runs[key]["id"] for key in workflow["definition"]["execution_order"]], self.directory / "package.html")
        self.assertEqual(len(record["run_ids"]), 10)
        self.assertIn("cost.opex", (self.directory / "package.html").read_text(encoding="utf-8"))

    def test_real_http_api_roundtrip(self):
        with running_server(self.service) as server:
            base = f"http://127.0.0.1:{server.server_port}"
            def request(path, data=None):
                body = json.dumps(data).encode() if data is not None else None
                req = Request(base+path, body, headers={"Content-Type": "application/json"})
                with urlopen(req, timeout=10) as response:
                    return response.status, response.read(), response.headers
            status, body, _ = request("/api/calculations", {"method": "hydraulics.pipe", "inputs": PIPE, "case_id": self.case["id"]})
            self.assertEqual(status, 201)
            run = json.loads(body)
            self.close(run["result"]["values"]["total_pressure_drop"], 32000)
            status, body, _ = request("/api/runs/"+run["id"])
            self.assertEqual(json.loads(body)["id"], run["id"])
            status, body, headers = request("/api/runs/"+run["id"]+"/report")
            self.assertEqual(status, 200)
            self.assertTrue(headers["Content-Type"].startswith("text/html"))
            self.assertIn(b"hydraulics.pipe", body)
            try:
                request("/api/calculations", {"method": "hydraulics.pipe", "inputs": {**PIPE, "density": -1}})
            except HTTPError as exc:
                self.assertEqual(exc.code, 422)
                failed = json.loads(exc.read())
                self.assertEqual(failed["status"], "failed")
            else:
                self.fail("잘못된 입력이 HTTP에서 거부되지 않았습니다.")

    def test_cli_full_workflow_and_readback(self):
        command = [sys.executable, "-m", "plantdesign", "--db", str(self.directory / "cli.sqlite3")]
        completed = subprocess.run(command+["workflow", "--input", "examples/workflow.json"], cwd=ROOT,
                                   capture_output=True, text=True, encoding="utf-8", timeout=45)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        workflow = json.loads(completed.stdout)
        self.assertEqual(workflow["status"], "succeeded")
        self.assertEqual(len(workflow["runs"]), 10)
        fetched = subprocess.run(command+["get", "workflows", workflow["id"]], cwd=ROOT,
                                 capture_output=True, text=True, encoding="utf-8", timeout=45)
        self.assertEqual(fetched.returncode, 0, fetched.stderr)
        self.assertEqual(json.loads(fetched.stdout)["id"], workflow["id"])

    def test_persistent_acceptance_artifacts(self):
        artifact_root = Path(os.environ.get("PLANTDESIGN_VERIFICATION_OUTPUT", str(self.directory)))
        artifact_root.mkdir(parents=True, exist_ok=True)
        db = Database(artifact_root / ("acceptance_"+uuid4().hex[:8]+".sqlite3"))
        db.initialize()
        service = DesignService(db)
        project = service.create_resource("projects", {"name": "전체 계산 검증"})
        case = service.create_resource("cases", {"project_id": project["id"], "name": "인수 계산", "basis": {"purpose": "software_verification", "input_data": "illustrative_assumptions"}})
        definition = json.loads((ROOT / "examples" / "workflow.json").read_text(encoding="utf-8"))
        definition["case_id"] = case["id"]
        workflow = execute(service, definition)
        self.assertEqual(workflow["status"], "succeeded")
        self.assertEqual(len(workflow["runs"]), 10)
        by_step = {run["step_id"]: run for run in workflow["runs"]}
        run_ids = [by_step[key]["id"] for key in workflow["definition"]["execution_order"]]
        record = export(service, run_ids, artifact_root / ("calculation_"+workflow["id"][:8]+".html"))
        (artifact_root / "acceptance_workflow.json").write_text(json.dumps(workflow, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        self.evidence.append({"workflow_id": workflow["id"], "database": str(db.path), "report": record["file_path"],
                              "outputs": {key: by_step[key]["result"]["values"] for key in ("pipe", "pump", "tank", "exchanger", "capex", "opex")}})
