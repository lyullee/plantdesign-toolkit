from plantdesign.errors import DesignError
from plantdesign.workflow import execute, prepare
from .support import COST, HX, PIPE, PUMP, DatabaseCase, changed


class IntegrationTests(DatabaseCase):
    def workflow(self, steps):
        result = execute(self.service, {"case_id": self.case["id"], "steps": steps})
        return result, {run["step_id"]: run for run in result["runs"]}

    def test_non_si_volume_flow_reference(self):
        workflow, runs = self.workflow([
            {"id": "convert", "method": "units.convert", "inputs": dict(value=.01, source_unit="m3/s", target_unit="m3/h")},
            {"id": "pipe", "method": "hydraulics.pipe", "inputs": changed(PIPE, volume_flow={"$ref": "convert#/values/converted_value"})}])
        self.assertEqual(workflow["status"], "succeeded")
        self.close(runs["pipe"]["result"]["values"]["volume_flow"], .01)

    def test_percent_reference_preserves_scale(self):
        workflow, runs = self.workflow([
            {"id": "ratio", "method": "units.convert", "inputs": dict(value=.5, source_unit="1", target_unit="%")},
            {"id": "pump", "method": "pump.size", "inputs": changed(PUMP, pump_efficiency={"$ref": "ratio#/values/converted_value"})}])
        self.assertEqual(workflow["status"], "succeeded")
        self.close(runs["pump"]["result"]["normalized_inputs"]["pump_efficiency"], .5)

    def test_wrong_dimension_between_modules_rejected(self):
        workflow, runs = self.workflow([
            {"id": "length", "method": "units.convert", "inputs": dict(value=1, source_unit="m", target_unit="mm")},
            {"id": "pump", "method": "pump.size", "inputs": changed(PUMP, pressure_losses={"$ref": "length#/values/converted_value"})}])
        self.assertEqual(runs["pump"]["status"], "failed")
        self.assertEqual(workflow["status"], "failed")

    def test_nested_reference_preserves_dimension(self):
        workflow, runs = self.workflow([
            {"id": "mix", "method": "balance.mix", "inputs": {"streams": [{"mass_flow": 1, "composition": {"A": 1}}]}},
            {"id": "hx", "method": "thermal.exchanger", "inputs": changed(HX, heat_duty={"$ref": "mix#/values/component_mass_flows/A"})}])
        self.assertEqual(runs["hx"]["status"], "failed")

    def test_cross_currency_reference_rejected(self):
        workflow, runs = self.workflow([
            {"id": "cost", "method": "cost.equipment", "inputs": COST},
            {"id": "capital", "method": "cost.capex", "inputs": dict(currency="KRW", basis_date="2026-11-04", installation_factor=1,
              purchased_equipment=[{"name": "A", "cost": {"$ref": "cost#/values/total_purchase_cost"}}])}])
        self.assertEqual(runs["capital"]["status"], "failed")

    def test_source_run_ids_preserved(self):
        workflow, runs = self.workflow([
            {"id": "pipe", "method": "hydraulics.pipe", "inputs": PIPE},
            {"id": "pump", "method": "pump.size", "inputs": changed(PUMP, pressure_losses={"$ref": "pipe#/values/total_pressure_drop"})}])
        self.assertEqual(workflow["status"], "succeeded")
        self.assertEqual(runs["pump"]["case_id"], self.case["id"])
        self.assertEqual(runs["pump"]["workflow_id"], workflow["id"])
        self.assertEqual(runs["pump"]["provenance"].get("upstream_runs", {}).get("pipe"), runs["pipe"]["id"])

    def test_property_snapshot_and_normalization(self):
        chemical = self.service.create_resource("chemicals", {"name": "가상 유체"})
        record = self.service.create_resource("properties", {"chemical_id": chemical["id"], "property_name": "density",
                    "value": {"value": 1, "unit": "g/cm3"}, "dataset_version": "manual-1", "provenance": {"source": "검증 가정"}})
        run = self.service.calculate("hydraulics.pipe", changed(PIPE, density={"$property": record["id"]}), self.case["id"])
        self.assertEqual(run["status"], "succeeded")
        self.close(run["result"]["normalized_inputs"]["density"], 1000)
        snapshot = run["provenance"]["data_snapshots"][0]["record"]
        self.assertEqual(snapshot["id"], record["id"])
        self.assertEqual(snapshot["dataset_version"], "manual-1")
        self.assertEqual(snapshot["provenance"]["original_observation"]["value"]["unit"], "g/cm3")

    def test_reference_revision_snapshot_is_immutable(self):
        record = self.service.create_resource("reference-data", dict(kind="fitting", name="가상 K", data={"k": 2}, provenance={"source": "검증"}))
        run = self.service.calculate("hydraulics.pipe", changed(PIPE, minor_loss_coefficient={"$reference": record["id"], "pointer": "/k"}), self.case["id"])
        self.service.update_resource("reference-data", record["id"], {"revision": 1, "data": {"k": 3}})
        saved = self.service.get_resource("runs", run["id"])
        self.assertEqual(saved["provenance"]["data_snapshots"][0]["record"]["revision"], 1)
        self.close(saved["result"]["normalized_inputs"]["minor_loss_coefficient"], 2)

    def test_failed_step_blocks_only_dependents(self):
        workflow, runs = self.workflow([
            {"id": "bad", "method": "hydraulics.pipe", "inputs": changed(PIPE, density=-1)},
            {"id": "blocked", "method": "pump.size", "inputs": changed(PUMP, pressure_losses={"$ref": "bad#/values/total_pressure_drop"})},
            {"id": "independent", "method": "units.convert", "inputs": dict(value=1, source_unit="m", target_unit="mm")}])
        self.assertEqual(workflow["status"], "failed")
        self.assertEqual(runs["bad"]["status"], "failed")
        self.assertEqual(runs["blocked"]["status"], "blocked")
        self.assertEqual(runs["independent"]["status"], "succeeded")

    def test_cycle_rejected_before_execution(self):
        with self.assertRaises(DesignError):
            prepare({"steps": [{"id": "a", "method": "pump.size", "inputs": PUMP, "depends_on": ["b"]},
                               {"id": "b", "method": "pump.size", "inputs": PUMP, "depends_on": ["a"]}]})
        self.assertEqual(self.service.list_resource("workflows"), [])

    def test_cross_case_connection_rejected(self):
        other = self.service.create_resource("cases", {"project_id": self.project["id"], "name": "다른 케이스"})
        equipment = self.service.create_resource("equipment", {"case_id": other["id"], "tag": "P1", "kind": "pump"})
        stream = self.service.create_resource("streams", {"case_id": self.case["id"], "tag": "S1", "mass_flow": 1, "composition": {"A": 1}})
        with self.assertRaises(DesignError):
            self.service.create_resource("connections", {"case_id": self.case["id"], "stream_id": stream["id"], "to_equipment_id": equipment["id"]})

    def test_missing_reference_is_recorded_failure(self):
        run = self.service.calculate("hydraulics.pipe", changed(PIPE, density={"$property": "missing"}), self.case["id"])
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["error"]["code"], "not_found")
