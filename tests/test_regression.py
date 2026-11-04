import copy
import json

from plantdesign.errors import Conflict, DesignError
from plantdesign.registry import METHODS, calculate
from plantdesign.reports import export, render
from .support import COST, PIPE, ROOT, DatabaseCase, changed


class RegressionTests(DatabaseCase):
    def test_all_registered_methods_remain_available(self):
        original_methods = {"units.convert", "balance.mix", "balance.split", "balance.reaction", "thermal.duty",
                            "hydraulics.pipe", "pump.size", "tank.size", "thermal.exchanger", "utilities.demand", "cost.equipment", "cost.capex", "cost.opex"}
        self.assertTrue(original_methods <= set(METHODS))
        self.assertEqual(len(self.service.modules()), 44)

    def test_calculation_does_not_mutate_input(self):
        payload = copy.deepcopy(PIPE)
        original = copy.deepcopy(payload)
        calculate("hydraulics.pipe", payload)
        self.assertEqual(payload, original)

    def test_bare_si_and_explicit_units_agree(self):
        bare = calculate("hydraulics.pipe", PIPE)["values"]
        explicit = calculate("hydraulics.pipe", changed(PIPE, internal_diameter={"value": 100, "unit": "mm"},
                                                     length={"value": 1000, "unit": "cm"}))["values"]
        self.close(explicit["total_pressure_drop"], bare["total_pressure_drop"])

    def test_reinitialization_keeps_runs_and_data(self):
        run = self.service.calculate("hydraulics.pipe", PIPE, self.case["id"])
        self.db.initialize()
        self.assertEqual(self.service.get_resource("runs", run["id"])["status"], "succeeded")
        self.assertEqual(self.service.get_resource("projects", self.project["id"])["revision"], 1)

    def test_stale_revision_rejected(self):
        self.service.update_resource("projects", self.project["id"], {"revision": 1, "name": "개정"})
        with self.assertRaises(Conflict):
            self.service.update_resource("projects", self.project["id"], {"revision": 1, "name": "오래된 변경"})
        self.assertEqual(self.service.get_resource("projects", self.project["id"])["name"], "개정")
        self.assertEqual(len(self.service.list_resource("audit", {"entity_id": self.project["id"]})), 2)

    def test_reports_escape_and_refuse_overwrite(self):
        run = self.service.calculate("cost.equipment", changed(COST, basis_note="<script>alert(1)</script>"), self.case["id"])
        content = render(self.service, [run["id"]])
        self.assertNotIn("<script>", content)
        self.assertIn("&lt;script&gt;", content)
        path = self.directory / "report.html"
        record = export(self.service, [run["id"]], path)
        self.assertEqual(record["case_id"], self.case["id"])
        with self.assertRaises(DesignError):
            export(self.service, [run["id"]], path)

    def test_original_example_inputs(self):
        examples = {"pipe": "hydraulics.pipe", "pump": "pump.size", "tank": "tank.size", "exchanger": "thermal.exchanger", "mix": "balance.mix"}
        for filename, method in examples.items():
            payload = json.loads((ROOT / "examples" / f"{filename}.json").read_text(encoding="utf-8"))
            run = self.service.calculate(method, payload, self.case["id"])
            self.assertEqual(run["status"], "succeeded", (filename, run["error"]))

    def test_run_case_snapshot_survives_case_revision(self):
        run = self.service.calculate("hydraulics.pipe", PIPE, self.case["id"])
        self.service.update_resource("cases", self.case["id"], {"revision": 1, "basis": {"version": 2}})
        saved = self.service.get_resource("runs", run["id"])
        self.assertEqual(saved["provenance"]["case"]["revision"], 1)
        self.assertEqual(saved["provenance"]["case"]["basis"]["version"], 1)
