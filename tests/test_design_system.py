import copy
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from plantdesign import __version__
from plantdesign.database import Database, encode, now
from plantdesign.errors import Conflict, DesignError
from plantdesign.integration import IntegrationService
from plantdesign.reports import render
from plantdesign.registry import METHODS, calculate
from plantdesign.service import DesignService
from .support import DatabaseCase, ROOT
from .test_e2e import running_server


def basic_plan(case_id):
    return dict(name="통합 검증 계획", case_id=case_id, parameters=dict(flow={"value": 1, "unit": "m3/s"}, head=10, efficiency=.5, zero=0),
                parameter_specs=dict(flow=dict(dimension="volume_flow", minimum=0, exclusive_minimum=True), head=dict(dimension="dimensionless", minimum=0)),
                steps=[dict(id="pump", method="pump.size", inputs=dict(volume_flow={"$param": "flow"}, density=1000, source_pressure=100000,
                     destination_pressure=100000, elevation_difference={"$param": "head"}, pump_efficiency={"$param": "efficiency"})),
                     dict(id="electric", method="utilities.demand", inputs=dict(electric_power={"$ref": "pump#/values/electric_power"}, annual_operating_hours=1)),
                     dict(id="tank", method="tank.size", inputs=dict(required_liquid_volume=8, working_fraction=.8))],
                outputs=dict(power={"$ref": "pump#/values/electric_power"}, energy={"$ref": "electric#/values/annual_electricity"},
                             volume={"$ref": "tank#/values/total_gross_volume"}, zero={"$param": "zero"}))


class DesignCase(DatabaseCase):
    def setUp(self):
        super().setUp()
        self.integration = IntegrationService(self.service)
        self.plan = self.integration.create_plan(basic_plan(self.case["id"]))

    def run_plan(self, **parameters):
        return self.integration.run(self.plan["id"], {"parameters": parameters})


class DesignInputTests(DesignCase):
    verification_phase = "입력 검사"

    def test_unknown_parameter_rejected(self):
        with self.assertRaises(DesignError):
            self.run_plan(folw=2)

    def test_wrong_parameter_dimension_rejected(self):
        with self.assertRaises(DesignError):
            self.run_plan(flow={"value": 1, "unit": "kg"})

    def test_parameter_lower_bound_rejected(self):
        with self.assertRaises(DesignError):
            self.run_plan(flow=0)

    def test_stale_plan_revision_rejected(self):
        self.integration.update_plan(self.plan["id"], {"revision": 1, "name": "수정"})
        with self.assertRaises(Conflict):
            self.integration.run(self.plan["id"], {"expected_revision": 1})

    def test_parameter_cycle_rejected(self):
        payload = basic_plan(self.case["id"])
        payload["parameters"].update(flow={"$param": "head"}, head={"$param": "flow"})
        with self.assertRaises(DesignError) as caught:
            self.integration.create_plan(payload)
        self.assertEqual(caught.exception.code, "dependency_cycle")

    def test_parameter_cannot_reference_calculation(self):
        payload = basic_plan(self.case["id"])
        payload["parameters"]["head"] = {"$ref": "pump#/values/design_head"}
        with self.assertRaises(DesignError):
            self.integration.create_plan(payload)

    def test_other_case_equipment_tag_rejected(self):
        other = self.service.create_resource("cases", {"project_id": self.project["id"], "name": "other"})
        self.service.create_resource("equipment", dict(case_id=other["id"], tag="P-other", kind="pump", specification={"head": 10}))
        payload = basic_plan(self.case["id"])
        payload["parameters"]["head"] = {"$equipment": "P-other", "pointer": "/head"}
        with self.assertRaises(DesignError):
            self.integration.create_plan(payload)

    def test_foreign_parent_run_rejected(self):
        other = self.integration.create_plan(basic_plan(self.case["id"]))
        previous = self.integration.run(other["id"])
        with self.assertRaises(DesignError):
            self.integration.run(self.plan["id"], {"previous_run_id": previous["id"]})

    def test_case_owner_is_immutable(self):
        other = self.service.create_resource("cases", {"project_id": self.project["id"], "name": "other"})
        with self.assertRaises(DesignError):
            self.integration.update_plan(self.plan["id"], {"revision": 1, "case_id": other["id"]})

    def test_unknown_method_input_rejected_at_save(self):
        payload = basic_plan(self.case["id"])
        payload["steps"][0]["inputs"]["densitty"] = 1000
        with self.assertRaises(DesignError):
            self.integration.create_plan(payload)

    def test_missing_step_selector_rejected(self):
        payload = basic_plan(self.case["id"])
        payload["outputs"]["bad"] = {"$ref": "missing#/values/a"}
        with self.assertRaises(DesignError):
            self.integration.create_plan(payload)

    def test_wrong_comparison_selection_rejected(self):
        first, second = self.run_plan(), self.run_plan(flow=2)
        with self.assertRaises(DesignError):
            self.integration.compare(self.plan["id"], [first["id"], second["id"]], ["typo"])

    def test_blueprint_failure_rolls_back_every_resource(self):
        before = {table: len(self.db.list(table, limit=1000)) for table in ("project", "design_case", "chemical", "property_value", "equipment", "reference_data", "audit_event")}
        blueprint = json.loads((ROOT/"examples"/"integrated_project.json").read_text(encoding="utf-8"))
        blueprint["plan"]["parameters"]["bad"] = {"$property_alias": "missing"}
        with self.assertRaises(DesignError):
            self.integration.import_blueprint(blueprint)
        after = {table: len(self.db.list(table, limit=1000)) for table in before}
        self.assertEqual(before, after)


class DesignFormulaTests(DesignCase):
    verification_phase = "계산식 확인"

    def test_integrated_known_power_energy_and_volume(self):
        run = self.run_plan()
        self.assertEqual(run["status"], "succeeded")
        self.close(run["summary"]["outputs"]["power"]["value"], 196133)
        self.close(run["summary"]["outputs"]["energy"]["value"], 196.133)
        self.close(run["summary"]["outputs"]["volume"]["value"], 10)

    def test_double_flow_changes_power_and_comparison(self):
        first, second = self.run_plan(), self.run_plan(flow=2)
        comparison = self.integration.compare(self.plan["id"], [first["id"], second["id"]], ["power"])
        value = comparison["metrics"][0]["values"][1]
        self.close(value["delta"], 196133)
        self.close(value["percentage_change"], 100)

    def test_equivalent_unit_override_reuses_same_calculations(self):
        self.run_plan()
        second = self.run_plan(flow={"value": 3600, "unit": "m3/h"})
        self.assertEqual(second["summary"]["computed_count"], 0)
        self.assertEqual(second["summary"]["reused_count"], 3)

    def test_two_parameter_dependency_resolves_in_order(self):
        payload = basic_plan(self.case["id"])
        payload["parameters"]["flow_source"] = {"value": 7200, "unit": "m3/h"}
        payload["parameters"]["flow"] = {"$param": "flow_source"}
        plan = self.integration.create_plan(payload)
        run = self.integration.run(plan["id"])
        self.close(run["summary"]["outputs"]["power"]["value"], 392266)


class DesignExtremeTests(DesignCase):
    verification_phase = "극단적인 값 확인"

    def test_zero_baseline_percentage_is_null(self):
        first, second = self.run_plan(), self.run_plan(zero=1)
        values = self.integration.compare(self.plan["id"], [first["id"], second["id"]], ["zero"])["metrics"][0]["values"]
        self.assertIsNone(values[1]["percentage_change"])
        self.close(values[1]["delta"], 1)

    def test_comparison_overflow_is_structured_error(self):
        first, second = self.run_plan(zero=-1e308), self.run_plan(zero=1e308)
        with self.assertRaises(DesignError) as caught:
            self.integration.compare(self.plan["id"], [first["id"], second["id"]], ["zero"])
        self.assertEqual(caught.exception.code, "numeric_range_error")

    def test_deep_reference_chain_rejected(self):
        payload = basic_plan(self.case["id"])
        for index in range(40):
            payload["parameters"]["p"+str(index)] = {"$param": "p"+str(index+1)} if index < 39 else 1
        payload["parameters"]["head"] = {"$param": "p0"}
        with self.assertRaises(DesignError):
            self.integration.create_plan(payload)

    def test_129_steps_rejected(self):
        payload = basic_plan(self.case["id"])
        base = payload["steps"][2]
        payload["steps"] = [{**base, "id": "t"+str(index)} for index in range(129)]
        payload["outputs"] = {"value": {"$ref": "t0#/values/total_gross_volume"}}
        with self.assertRaises(DesignError):
            self.integration.create_plan(payload)

    def test_scenario_limit_checked_before_execution(self):
        with self.assertRaises(DesignError):
            self.integration.scenarios(self.plan["id"], {"scenarios": [{"name": str(index), "parameters": {}} for index in range(21)]})
        self.assertEqual(self.service.list_resource("plan-runs"), [])

    def test_constraint_failure_is_not_reported_as_clear(self):
        payload = basic_plan(self.case["id"])
        payload["steps"][0]["inputs"].update(suction_absolute_pressure=1000, vapor_pressure=2000, npsh_required=1)
        plan = self.integration.create_plan(payload)
        run = self.integration.run(plan["id"])
        self.assertEqual(run["status"], "succeeded")
        self.assertEqual(run["summary"]["constraint_status"], "violated")
        self.assertTrue(run["summary"]["constraint_failures"])
        self.assertEqual(run["summary"]["review_status"], "not_reviewed")

    def test_bad_output_path_marks_plan_incomplete(self):
        payload = basic_plan(self.case["id"])
        payload["outputs"]["bad"] = {"$ref": "pump#/values/missing"}
        plan = self.integration.create_plan(payload)
        run = self.integration.run(plan["id"])
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["workflow"]["status"], "succeeded")
        self.assertIn("bad", run["summary"]["output_errors"])

    def test_money_units_not_silently_compared(self):
        payload = basic_plan(self.case["id"])
        payload["parameters"]["money"] = {"value": 1, "unit": "USD"}
        payload["outputs"]["money"] = {"$param": "money"}
        plan = self.integration.create_plan(payload)
        first = self.integration.run(plan["id"])
        second = self.integration.run(plan["id"], {"parameters": {"money": {"value": 1, "unit": "KRW"}}})
        with self.assertRaises(DesignError):
            self.integration.compare(plan["id"], [first["id"], second["id"]], ["money"])


class DesignIntegrationTests(DesignCase):
    verification_phase = "모듈 연결 확인"

    def test_second_run_does_not_call_calculators(self):
        first = self.run_plan()
        with patch("plantdesign.service.calculate", side_effect=AssertionError("재사용 단계가 계산기를 호출했습니다.")):
            second = self.run_plan()
        self.assertEqual(second["status"], "succeeded")
        self.assertEqual(second["summary"]["computed_count"], 0)
        self.assertEqual(second["summary"]["reused_count"], 3)
        old = {row["step_id"]: row for row in first["workflow"]["runs"]}
        for row in second["workflow"]["runs"]:
            self.assertEqual(row["provenance"]["reused_from_run_id"], old[row["step_id"]]["id"])

    def test_change_recalculates_only_affected_branch(self):
        self.run_plan()
        preview = self.integration.preview(self.plan["id"], {"parameters": {"head": 20}})
        self.assertEqual(set(preview["impact"]["affected_steps"]), {"pump", "electric"})
        second = self.run_plan(head=20)
        self.assertEqual(second["summary"]["computed_count"], 2)
        self.assertEqual(second["summary"]["reused_count"], 1)
        self.close(second["summary"]["outputs"]["power"]["value"], 392266)

    def test_force_executes_every_step(self):
        self.run_plan()
        result = self.integration.run(self.plan["id"], {"force": True})
        self.assertEqual(result["summary"]["computed_count"], 3)
        self.assertEqual(result["summary"]["reused_count"], 0)

    def test_failed_branch_is_resumable(self):
        first = self.run_plan(efficiency=0)
        self.assertEqual(first["status"], "failed")
        self.assertEqual(first["summary"]["blocked_count"], 1)
        second = self.integration.run(self.plan["id"], {"previous_run_id": first["id"], "parameters": {"efficiency": .5}})
        self.assertEqual(second["status"], "succeeded")
        self.assertEqual(second["summary"]["reused_count"], 1)
        self.assertEqual(second["summary"]["computed_count"], 2)

    def test_corrupted_cached_result_is_recomputed(self):
        first = self.run_plan()
        pump = next(row for row in first["workflow"]["runs"] if row["step_id"] == "pump")
        altered = copy.deepcopy(pump["result"])
        altered["values"]["electric_power"] = 0
        with self.db.connection() as con:
            con.execute("UPDATE calculation_run SET result_json=? WHERE id=?", (encode(altered), pump["id"]))
        second = self.run_plan()
        self.assertEqual(second["summary"]["computed_count"], 1)
        self.close(second["summary"]["outputs"]["power"]["value"], 196133)

    def test_case_snapshot_is_fixed_during_execution(self):
        case = self.service.update_resource("cases", self.case["id"], {"revision": 1, "basis": {"head": 10}})
        payload = basic_plan(case["id"])
        payload["parameters"]["head"] = {"$case": "/basis/head"}
        plan = self.integration.create_plan(payload)
        original = self.service.calculate
        edited = []
        def calculate_and_edit(*args, **kwargs):
            if not edited:
                self.service.update_resource("cases", case["id"], {"revision": case["revision"], "basis": {"head": 20}})
                edited.append(True)
            return original(*args, **kwargs)
        with patch.object(self.service, "calculate", side_effect=calculate_and_edit):
            first = self.integration.run(plan["id"])
        self.close(first["summary"]["outputs"]["power"]["value"], 196133)
        self.assertEqual(first["snapshot"]["case"]["revision"], case["revision"])
        second = self.integration.run(plan["id"])
        self.close(second["summary"]["outputs"]["power"]["value"], 392266)

    def test_scenario_batch_keeps_one_data_snapshot(self):
        case = self.service.update_resource("cases", self.case["id"], {"revision": 1, "basis": {"head": 10}})
        payload = basic_plan(case["id"])
        payload["parameters"]["head"] = {"$case": "/basis/head"}
        plan = self.integration.create_plan(payload)
        original = self.service.calculate
        edited = []
        def calculate_and_edit(*args, **kwargs):
            if not edited:
                self.service.update_resource("cases", case["id"], {"revision": case["revision"], "basis": {"head": 20}})
                edited.append(True)
            return original(*args, **kwargs)
        with patch.object(self.service, "calculate", side_effect=calculate_and_edit):
            batch = self.integration.scenarios(plan["id"], {"scenarios": [{"name": "double", "parameters": {"flow": 2}}]})
        self.close(batch["results"]["baseline"]["summary"]["outputs"]["power"]["value"], 196133)
        self.close(batch["results"]["scenarios"][0]["summary"]["outputs"]["power"]["value"], 392266)
        status = self.integration.project_status(self.project["id"])
        row = next(row for row in status["plans"] if row["plan_id"] == plan["id"])
        self.assertEqual(row["latest_run_id"], batch["baseline_run_id"])
        self.assertTrue(row["needs_recalculation"])

    def test_invalid_scenario_does_not_discard_valid_ones(self):
        result = self.integration.scenarios(self.plan["id"], {"scenarios": [
            {"name": "bad", "parameters": {"unknown": 1}}, {"name": "valid", "parameters": {"flow": 2}}]})
        self.assertEqual(result["status"], "partial")
        self.assertEqual([row["status"] for row in result["results"]["scenarios"]], ["invalid", "succeeded"])

    def test_typed_stream_binding_rejects_mass_volume_mismatch(self):
        self.service.create_resource("streams", dict(case_id=self.case["id"], tag="S1", mass_flow=1, composition={"A": 1}))
        payload = basic_plan(self.case["id"])
        payload["parameters"]["flow"] = {"$stream": "S1", "pointer": "/mass_flow"}
        with self.assertRaises(DesignError):
            self.integration.create_plan(payload)


class DesignRegressionTests(DesignCase):
    verification_phase = "기존 기능 재확인"

    def test_existing_case_schema_migrates_without_losing_project(self):
        path = self.directory/"legacy.sqlite3"
        schema = (ROOT/"plantdesign"/"schema.sql").read_text(encoding="utf-8").split("CREATE TABLE IF NOT EXISTS design_plan")[0]
        with closing(sqlite3.connect(path)) as con:
            with con:
                con.executescript(schema)
                con.execute("INSERT INTO project VALUES(?,?,?,?,?,?,?)", ("legacy", "기존 프로젝트", "설명", "{}", 1, now(), now()))
        migrated = Database(path)
        self.assertEqual(migrated.initialize()["schema_version"], 3)
        self.assertEqual(migrated.get("project", "legacy")["name"], "기존 프로젝트")

    def test_plan_revision_audit_and_rename_reuse(self):
        self.run_plan()
        self.integration.update_plan(self.plan["id"], {"revision": 1, "name": "새 이름"})
        run = self.run_plan()
        self.assertEqual(run["plan_revision"], 2)
        self.assertEqual(run["summary"]["reused_count"], 3)
        self.assertEqual(len(self.service.list_resource("audit", {"entity_id": self.plan["id"]})), 2)

    def test_transactions_are_thread_local_and_read_snapshot_isolated(self):
        errors = []
        def write():
            try:
                self.service.update_resource("projects", self.project["id"], {"revision": 1, "name": "다른 연결에서 수정"})
            except Exception as exc:
                errors.append(str(exc))
        with self.db.transaction(readonly=True):
            before = self.db.get("project", self.project["id"])
            thread = threading.Thread(target=write)
            thread.start()
            thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(self.db.get("project", self.project["id"])["name"], before["name"])
        self.assertEqual(self.db.get("project", self.project["id"])["name"], "다른 연결에서 수정")

    def test_package_idempotence_and_file_integrity(self):
        run = self.run_plan()
        root = self.directory/"packages"
        package = self.integration.export_package(run["id"], root)
        self.assertEqual(package["id"], self.integration.export_package(run["id"], root)["id"])
        manifest = json.loads(Path(package["files"]["manifest"]).read_text(encoding="utf-8"))
        for name, expected in manifest["sha256"].items():
            self.assertEqual(hashlib.sha256((Path(package["files"]["directory"])/name).read_bytes()).hexdigest(), expected)
        Path(package["files"]["overview"]).write_text("changed", encoding="utf-8")
        with self.assertRaises(Conflict):
            self.integration.export_package(run["id"], root)

    def test_package_manifest_changes_are_detected(self):
        run = self.run_plan()
        package = self.integration.export_package(run["id"], self.directory/"packages")
        Path(package["files"]["manifest"]).write_text("{}", encoding="utf-8")
        with self.assertRaises(Conflict):
            self.integration.export_package(run["id"], self.directory/"packages")

    def test_reports_keep_case_header_from_execution_snapshot(self):
        run = self.run_plan()
        later_name = "실행 이후에만 등록한 케이스 이름"
        self.service.update_resource("cases", self.case["id"], {"revision": 1, "name": later_name})
        content = render(self.service, [row["id"] for row in run["workflow"]["runs"]])
        self.assertIn("설계 케이스 (실행 시점)", content)
        self.assertNotIn(later_name, content)
        package = self.integration.export_package(run["id"], self.directory/"packages")
        self.assertNotIn(later_name, Path(package["files"]["calculations"]).read_text(encoding="utf-8"))


class DesignEndToEndTests(DesignCase):
    verification_phase = "전체 계산 실행"

    def test_all_registered_methods_through_saved_plan(self):
        blueprint = json.loads((ROOT/"examples"/"integrated_all_modules.json").read_text(encoding="utf-8"))
        imported = self.integration.import_blueprint(blueprint)
        run = self.integration.run(imported["plan_id"])
        self.assertEqual(run["status"], "succeeded", run["error"])
        self.assertEqual({row["method_slug"] for row in run["workflow"]["runs"]}, set(METHODS))
        self.assertEqual(run["summary"]["step_count"], len(METHODS))
        reused = self.integration.run(imported["plan_id"])
        self.assertEqual(reused["summary"]["reused_count"], len(METHODS))

    def test_http_import_run_scenarios_status_and_report(self):
        blueprint = json.loads((ROOT/"examples"/"integrated_project.json").read_text(encoding="utf-8"))
        with running_server(self.service) as server:
            base = f"http://127.0.0.1:{server.server_port}"
            def request(path, data=None):
                req = Request(base+path, json.dumps(data).encode() if data is not None else None, headers={"Content-Type": "application/json"})
                with urlopen(req, timeout=60) as response:
                    raw = response.read()
                    return json.loads(raw) if response.headers["Content-Type"].startswith("application/json") else raw.decode("utf-8")
            imported = request("/api/design/import", blueprint)
            first = request("/api/plans/"+imported["plan_id"]+"/run", {})
            second = request("/api/plans/"+imported["plan_id"]+"/run", {})
            self.assertEqual(second["summary"]["reused_count"], 14)
            status = request("/api/projects/"+imported["project_id"]+"/design-status")
            self.assertFalse(status["plans"][0]["needs_recalculation"])
            report = request("/api/plan-runs/"+first["id"]+"/report")
            self.assertIn("/api/workflows/"+first["workflow_id"]+"/report", report)
            batch = request("/api/plans/"+imported["plan_id"]+"/scenarios", {"scenarios": [{"name": "head", "parameters": {"head_margin": .2}}]})
            self.assertEqual(batch["status"], "succeeded")
            package = request("/api/plan-runs/"+first["id"]+"/package", {"output_root": str(self.directory/"api_packages")})
            self.assertTrue(Path(package["files"]["overview"]).is_file())

    def test_cli_import_run_preview_and_export(self):
        command = [sys.executable, "-m", "plantdesign", "--db", str(self.directory/"cli.sqlite3"), "design"]
        def invoke(args):
            completed = subprocess.run(command+args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            return json.loads(completed.stdout)
        imported = invoke(["import", "--input", "examples/integrated_project.json"])
        run = invoke(["run", imported["plan_id"]])
        self.assertEqual(run["summary"]["computed_count"], 14)
        preview = invoke(["preview", imported["plan_id"]])
        self.assertEqual(len(preview["impact"]["reusable_candidates"]), 14)
        package = invoke(["export", run["id"], "--output-root", str(self.directory/"cli_packages")])
        self.assertTrue(Path(package["files"]["manifest"]).is_file())

    def test_persistent_acceptance_artifacts(self):
        folder = Path(os.environ.get("PLANTDESIGN_VERIFICATION_OUTPUT", self.directory))
        db = Database(folder/("integrated_"+uuid4().hex[:8]+".sqlite3"))
        db.initialize()
        integration = IntegrationService(DesignService(db))
        imported = integration.import_blueprint(json.loads((ROOT/"examples"/"integrated_project.json").read_text(encoding="utf-8")))
        first = integration.run(imported["plan_id"])
        second = integration.run(imported["plan_id"])
        changed = integration.run(imported["plan_id"], {"parameters": {"head_margin": .2}})
        self.assertEqual(first["status"], "succeeded")
        self.assertEqual(first["summary"]["computed_count"], 14)
        self.assertEqual(second["summary"]["reused_count"], 14)
        self.assertEqual(changed["summary"]["computed_count"], 11)
        self.assertEqual(changed["summary"]["reused_count"], 3)
        batch = integration.scenarios(imported["plan_id"], json.loads((ROOT/"examples"/"integrated_scenarios.json").read_text(encoding="utf-8")))
        self.assertEqual(batch["status"], "succeeded")
        package = integration.export_package(changed["id"], folder/"design_packages")
        workflow_path = folder/"integrated_acceptance.json"
        workflow_path.write_text(json.dumps(dict(imported=imported, first=first, reused=second, changed=changed, scenarios=batch, package=package), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        self.evidence.append(dict(step_count=14, report=package["files"]["overview"], database=str(db.path), workflow_file=str(workflow_path),
                                  plan_id=imported["plan_id"], first_computed=14, second_reused=14, changed_computed=11, changed_reused=3,
                                  package=package["files"], software_version=__version__))
