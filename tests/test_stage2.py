import copy
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import uuid4

from plantdesign.database import Database
from plantdesign.errors import DesignError
from plantdesign.registry import METHODS, calculate
from plantdesign.reports import export
from plantdesign.service import DesignService
from plantdesign.workflow import execute
from .support import DatabaseCase, ROOT, VerificationCase
from .test_e2e import running_server

CASES = json.loads((ROOT/"examples"/"stage2_inputs.json").read_text(encoding="utf-8"))


def sample(method, **changes):
    return {**copy.deepcopy(CASES[method]), **changes}


def at(value, path):
    for part in path.split("."):
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


class Stage2FormulaTests(VerificationCase):
    verification_phase = "계산식 확인"


FORMULAS = [
    ("flash", "phase.flash", {}, {"vapor_fraction": .5, "vapor_molar_flow": 50, "liquid_molar_flow": 50,
                                   "liquid_composition.A": 1/3, "vapor_composition.A": 2/3}),
    ("liquid_flash", "phase.flash", {"k_values": {"A": .5, "B": .2}}, {"vapor_fraction": 0, "phase": "liquid", "vapor_composition": None}),
    ("vapor_flash", "phase.flash", {"k_values": {"A": 2, "B": 3}}, {"vapor_fraction": 1, "phase": "vapor", "liquid_composition": None}),
    ("batch", "batch.capacity", {}, {"cycle_time": 3600, "completed_batches": 20, "annual_product_mass": 200, "required_parallel_vessels": 2}),
    ("compressor", "gas.compressor", {}, {"shaft_power": 600000, "outlet_temperature": 900}),
    ("intercooled", "gas.compressor", {"stages": 2, "outlet_pressure": 1600000}, {"shaft_power": 1200000, "outlet_temperature": 900}),
    ("nonintercooled", "gas.compressor", {"stages": 2, "outlet_pressure": 1600000, "perfect_intercooling": False}, {"shaft_power": 2400000, "outlet_temperature": 2700}),
    ("blower", "gas.blower", {}, {"shaft_power": 20000, "fluid_power": 10000}),
    ("valve", "valve.liquid", {}, {"required_kv": 1}),
    ("valve_cv_definition", "valve.liquid", {"volume_flow": {"value": 30, "unit": "USgpm"}, "outlet_pressure": 300000-10*6894.757293168}, {"required_cv": 30/math.sqrt(10)}),
    ("phase_change", "thermal.phase_change", {}, {"heat_duty": 2000, "lmtd": 50/math.log(2), "required_area": .4*math.log(2)}),
    ("mixer", "mixing.power", {}, {"mixing_power": 40000, "torque": 10000/math.pi, "tip_speed": 2*math.pi}),
    ("mixer_laminar", "mixing.power", {"density": 1, "viscosity": 1, "rotation_frequency": .1, "impeller_diameter": .1,
                                       "regime": "laminar", "laminar_constant": 10, "power_number": None}, {"mixing_power": .0001}),
    # Independently stepped rational binary example: x1=2/3,x2=7/13,x3=157/363,x6=199009/1602131.
    ("distillation", "distillation.binary", {}, {"minimum_stages": 4, "minimum_reflux_ratio": .8, "theoretical_stages": 6,
                                                  "feed_stage": 3, "distillate_molar_flow": 50, "bottoms_molar_flow": 50}),
    ("column", "column.hydraulics", {}, {"flooding_velocity": 1, "cross_sectional_area": 2, "internal_diameter": math.sqrt(8/math.pi), "total_height": 3, "pressure_drop": 200}),
    ("absorption", "separation.stages", {}, {"remaining_fraction": 1/7, "outlet_solute_fraction": .09/7, "removal_fraction": 6/7}),
    ("stripping", "separation.stages", {"mode": "stripping"}, {"remaining_fraction": 1/7}),
    ("extraction", "separation.stages", {"mode": "extraction"}, {"remaining_fraction": 1/7}),
    ("unity_factor", "separation.stages", {"solvent_carrier_flow": 1, "equilibrium_stages": 3}, {"remaining_fraction": .25}),
    ("packed_height", "separation.packed_height", {}, {"ntu": math.log(2), "packed_height": 2*math.log(2)}),
    ("handling", "solids.handling", {}, {"gross_storage_volume": .2, "belt_mass_capacity": 2, "drive_power": 19.6133}),
    ("screen", "solids.screen", {}, {"undersize_mass_flow": 48, "oversize_mass_flow": 52, "undersize_fines_fraction": .75, "oversize_fines_fraction": 1/13}),
    ("grind", "solids.grind", {}, {"specific_grinding_energy": 36000, "shaft_power": 36000, "drive_power": 40000}),
    ("settling", "solids.settling", {}, {"settling_velocity": 9.80665/180000, "required_area": .0001/(9.80665/180000)}),
    ("centrifuge", "solids.centrifuge", {}, {"volume_capacity": (9.80665/180000)*50}),
    ("filter_area", "solids.filter", {}, {"filtration_area": 1, "filtration_time": 2}),
    ("filter_time", "solids.filter", {"mode": "time", "filtration_area": 1, "filtration_time": None}, {"filtration_area": 1, "filtration_time": 2}),
    ("cyclone", "solids.cyclone", {}, {"pressure_drop": 100, "grade_efficiency": .5}),
    ("dryer", "solids.dryer", {}, {"dry_solids_mass_flow": 5, "product_mass_flow": 5, "evaporation_mass_flow": 5, "heat_duty": 5000, "dry_air_mass_flow": 50, "drying_area": 10}),
    ("project", "economics.project", {}, {"npv": 0, "irr": .1, "payback_years": 10/11, "discounted_payback_years": 1}),
    ("project_tax_depreciation_debt", "economics.project", {"project_years": 2, "annual_revenue": 120, "annual_operating_cost": 20,
                   "tax_rate": .25, "discount_rate": 0, "loan_principal": 50, "loan_years": 2},
                   {"schedule.0.depreciation": 50, "schedule.0.project_tax": 12.5, "schedule.0.loan_repayment": 25,
                    "schedule.1.loan_balance": 0, "npv": 75, "equity_npv": 75}),
    ("negative_irr", "economics.project", {"annual_revenue": 50, "discount_rate": 0}, {"npv": -50, "irr": -.5, "payback_years": None}),
    ("amortized_interest", "economics.project", {"project_years": 2, "annual_revenue": 120, "annual_operating_cost": 20, "tax_rate": .25,
                   "discount_rate": 0, "loan_principal": 50, "loan_years": 2, "loan_interest_rate": .1},
                   {"schedule.0.loan_interest": 5, "schedule.0.loan_repayment": 500/21, "schedule.1.loan_interest": 55/21,
                    "schedule.1.loan_balance": 0, "npv": 75, "equity_npv": 485/7}),
    ("sensitivity", "economics.sensitivity", {}, {"baseline_npv": 0, "scenarios.0.npv": -100/11, "scenarios.1.npv": 100/11, "break_even_annual_revenue": 110}),
    ("materials", "materials.select", {}, {"eligible_candidates.0.id": "M1", "eligible_candidates.0.required_corrosion_allowance": .001,
                                            "evaluated_candidates.1.eligible": False}),
    ("controls", "controls.review", {}, {"loops.0.limits.setpoint.value": 323.15, "loops.0.limits.high_alarm.value": 353.15,
                                          "instrument_index.2.tag": "TV-101", "review_status": "draft"}),
]


def formula_test(method, changes, expected):
    def test(self):
        payload = sample(method, **changes)
        payload = {key: value for key, value in payload.items() if value is not None}
        result = calculate(method, payload)
        self.evidence.append({"method": method, "normalized_inputs": result["normalized_inputs"]})
        for path, value in expected.items():
            actual = at(result["values"], path)
            if isinstance(value, (float, int)) and not isinstance(value, bool):
                self.close(actual, value, label=path)
            else:
                self.assertEqual(actual, value, path)
    return test


for name, method, changes, expected in FORMULAS:
    setattr(Stage2FormulaTests, "test_"+name, formula_test(method, changes, expected))


class Stage2InputTests(VerificationCase):
    verification_phase = "입력 검사"


BAD = [
    ("phase.flash", {"k_values": {"A": 2}}),
    ("batch.capacity", {"steps": [{"name": "zero", "duration": 0}]}),
    ("gas.compressor", {"heat_capacity_ratio": 1}),
    ("gas.blower", {"pressure_rise": 11000}),
    ("valve.liquid", {"liquid_recovery_factor": .1}),
    ("thermal.phase_change", {"utility_outlet_temperature": 450}),
    ("mixing.power", {"viscosity": 1}),
    ("distillation.binary", {"reflux_ratio": .5}),
    ("column.hydraulics", {"liquid_density": 1}),
    ("separation.stages", {"inlet_solute_fraction": .5}),
    ("separation.packed_height", {"outlet_solute_fraction": .1}),
    ("solids.handling", {"bulk_density": -1}),
    ("solids.screen", {"fines_recovery_to_undersize": 1.1}),
    ("solids.grind", {"product_p80": 1}),
    ("solids.settling", {"particle_diameter": .01}),
    ("solids.centrifuge", {"sigma_efficiency": 0}),
    ("solids.filter", {"specific_cake_resistance": 0, "medium_resistance": 0}),
    ("solids.cyclone", {"particle_density": 1}),
    ("solids.dryer", {"inlet_moisture_fraction": 1}),
    ("economics.project", {"discount_rate": -1}),
    ("economics.sensitivity", {"variations": [{"name": "bad", "field": "arbitrary", "values": [1]}]}),
    ("materials.select", {"candidates": [{**CASES["materials.select"]["candidates"][0], "minimum_temperature": 400}]}),
    ("controls.review", {"loops": [{**CASES["controls.review"]["loops"][0], "low_trip": 30}]}),
]


def input_test(method, changes):
    def test(self):
        with self.assertRaises(DesignError) as caught:
            calculate(method, sample(method, **changes))
        self.assertNotEqual(caught.exception.code, "internal_error")
        self.evidence.append({"method": method, "error": caught.exception.as_dict()})
    return test


for method, changes in BAD:
    setattr(Stage2InputTests, "test_"+method.replace(".", "_"), input_test(method, changes))


class Stage2ExtremeTests(VerificationCase):
    verification_phase = "극단적인 값 확인"

    def test_flash_unity_k_is_indeterminate(self):
        values = calculate("phase.flash", sample("phase.flash", k_values={"A": 1, "B": 1}))["values"]
        self.assertIsNone(values["vapor_fraction"])
        self.assertEqual(values["phase"], "indeterminate")

    def test_flash_extreme_k_must_balance_or_reject(self):
        try:
            result = calculate("phase.flash", sample("phase.flash", composition={"A": 1e-10, "B": 1-1e-10}, k_values={"A": 1e100, "B": 1e-100}))["values"]
        except DesignError as exc:
            self.assertIn(exc.code, {"numeric_range_error", "not_converged"})
        else:
            if result["phase"] == "two_phase":
                self.close(sum(result["liquid_composition"].values()), 1, rel=1e-8)
                self.close(sum(result["vapor_composition"].values()), 1, rel=1e-8)

    def test_zero_complete_batches_reports_unmet_target(self):
        result = calculate("batch.capacity", sample("batch.capacity", annual_operating_hours=.01))
        self.close(result["values"]["annual_product_mass"], 0)
        self.assertIsNone(result["values"]["required_parallel_vessels"])
        self.assertFalse(result["checks"]["target_satisfied"])

    def test_compressor_overflow_rejected(self):
        with self.assertRaises(DesignError) as caught:
            calculate("gas.compressor", sample("gas.compressor", mass_flow=1e300, heat_capacity=1e300))
        self.assertEqual(caught.exception.code, "numeric_range_error")

    def test_compressor_tiny_positive_pressure_rise_is_not_lost(self):
        result = calculate("gas.compressor", sample("gas.compressor", outlet_pressure=math.nextafter(100000, math.inf)))["values"]
        self.assertGreater(result["shaft_power"], 0)

    def test_screen_trace_product_is_not_lost(self):
        result = calculate("solids.screen", sample("solids.screen", feed_mass_flow=10, feed_fines_fraction=1e-20,
                                                   fines_recovery_to_undersize=0, coarse_recovery_to_oversize=0))["values"]
        self.close(result["oversize_mass_flow"], 1e-19, abs_tol=0)

    def test_grinding_near_equal_sizes_has_positive_work(self):
        result = calculate("solids.grind", sample("solids.grind", feed_p80=.0001, product_p80=math.nextafter(.0001, 0)))["values"]
        self.assertGreater(result["specific_grinding_energy"], 0)

    def test_valve_near_zero_drop_still_positive(self):
        result = calculate("valve.liquid", sample("valve.liquid", inlet_pressure=1, outlet_pressure=math.nextafter(1, 0), vapor_pressure=0))["values"]
        self.assertGreater(result["required_kv"], 0)
        self.assertTrue(math.isfinite(result["required_kv"]))

    def test_valve_choked_boundary_rejected(self):
        with self.assertRaises(DesignError):
            calculate("valve.liquid", sample("valve.liquid", inlet_pressure=4, outlet_pressure=3, vapor_pressure=0, liquid_recovery_factor=.5))

    def test_mixer_overflow_rejected(self):
        with self.assertRaises(DesignError) as caught:
            calculate("mixing.power", sample("mixing.power", rotation_frequency=1e200))
        self.assertEqual(caught.exception.code, "numeric_range_error")

    def test_near_minimum_reflux_is_bounded(self):
        with self.assertRaises(DesignError) as caught:
            calculate("distillation.binary", sample("distillation.binary", reflux_ratio=math.nextafter(.8, 1)))
        self.assertIn(caught.exception.code, {"not_converged", "infeasible_design"})

    def test_column_flood_fraction_one_rejected(self):
        with self.assertRaises(DesignError):
            calculate("column.hydraulics", sample("column.hydraulics", fraction_of_flooding=1))

    def test_kremser_unrepresentable_tail_is_error(self):
        with self.assertRaises(DesignError) as caught:
            calculate("separation.stages", sample("separation.stages", solvent_carrier_flow=1e150, equilibrium_stages=1000))
        self.assertEqual(caught.exception.code, "numeric_range_error")

    def test_ntu_tiny_outlet_remains_finite(self):
        values = calculate("separation.packed_height", sample("separation.packed_height", outlet_solute_fraction=1e-300))["values"]
        self.assertGreater(values["packed_height"], 1000)
        self.assertTrue(math.isfinite(values["packed_height"]))

    def test_storage_overflow_is_error(self):
        with self.assertRaises(DesignError):
            calculate("solids.handling", sample("solids.handling", mass_flow=1e300, storage_time=1e300))

    def test_pure_screen_product_has_no_false_composition(self):
        values = calculate("solids.screen", sample("solids.screen", feed_fines_fraction=1, fines_recovery_to_undersize=1))["values"]
        self.close(values["oversize_mass_flow"], 0)
        self.assertIsNone(values["oversize_fines_fraction"])

    def test_stokes_underflow_is_error(self):
        with self.assertRaises(DesignError) as caught:
            calculate("solids.settling", sample("solids.settling", particle_diameter=1e-200))
        self.assertEqual(caught.exception.code, "numeric_range_error")

    def test_filter_medium_only(self):
        values = calculate("solids.filter", sample("solids.filter", specific_cake_resistance=0))["values"]
        self.close(values["filtration_area"], .5)

    def test_cyclone_tail_must_not_silently_underflow(self):
        with self.assertRaises(DesignError) as caught:
            calculate("solids.cyclone", sample("solids.cyclone", particle_diameter=1e-300))
        self.assertEqual(caught.exception.code, "numeric_range_error")

    def test_dryer_trace_moisture_is_not_lost(self):
        values = calculate("solids.dryer", sample("solids.dryer", inlet_moisture_fraction=1e-20))["values"]
        self.close(values["evaporation_mass_flow"], 1e-19, abs_tol=0)

    def test_multiple_irr_roots_not_arbitrarily_selected(self):
        result = calculate("economics.project", sample("economics.project", project_years=2, annual_revenue=[230, 0], annual_operating_cost=[0, 132]))
        self.assertIsNone(result["values"]["irr"])
        self.assertTrue(result["warnings"])

    def test_material_zero_rate_and_allowance(self):
        candidate = {**CASES["materials.select"]["candidates"][0], "corrosion_rate": 0}
        result = calculate("materials.select", sample("materials.select", corrosion_allowance=0, candidates=[candidate]))
        self.assertTrue(result["checks"]["eligible_material_available"])

    def test_control_percent_limits(self):
        loop = {**CASES["controls.review"]["loops"][0], "variable": "level", "unit": "%"}
        values = calculate("controls.review", sample("controls.review", loops=[loop]))["values"]
        self.close(values["loops"][0]["limits"]["setpoint"]["value"], .5)


class Stage2IntegrationTests(DatabaseCase):
    verification_phase = "모듈 연결 확인"

    def test_flash_to_condenser_moles_to_mass(self):
        thermal = sample("thermal.phase_change", molar_flow={"$ref": "flash#/values/vapor_molar_flow"}, molecular_weight=.02)
        del thermal["mass_flow"]
        workflow = execute(self.service, {"case_id": self.case["id"], "steps": [
            {"id": "flash", "method": "phase.flash", "inputs": sample("phase.flash")},
            {"id": "thermal", "method": "thermal.phase_change", "inputs": thermal}]})
        self.assertEqual(workflow["status"], "succeeded")
        rows = {row["step_id"]: row for row in workflow["runs"]}
        self.close(rows["thermal"]["result"]["values"]["mass_flow"], 1)
        self.assertEqual(rows["thermal"]["provenance"]["upstream_runs"]["flash"], rows["flash"]["id"])

    def test_capex_currency_and_annual_cost_to_economics(self):
        workflow = execute(self.service, {"steps": [
            {"id": "cost", "method": "cost.opex", "inputs": dict(currency="USD", basis_date="2026-11-04", annual_production=1, production_unit="t",
                items=[dict(name="fixed", category="other", annual_quantity=1, quantity_unit="year", unit_price=10)])},
            {"id": "economics", "method": "economics.project", "inputs": sample("economics.project", annual_operating_cost={"$ref": "cost#/values/annual_operating_cost"})}]})
        self.assertEqual(workflow["status"], "succeeded")
        row = next(row for row in workflow["runs"] if row["step_id"] == "economics")
        self.close(row["result"]["values"]["npv"], -100/11)

    def test_k_dataset_reference_revision_preserved(self):
        record = self.service.create_resource("reference-data", dict(kind="phase_equilibrium", name="K", data={"K": {"A": 2, "B": .5}}, provenance={"source": "가정"}))
        run = self.service.calculate("phase.flash", sample("phase.flash", k_values={"$reference": record["id"], "pointer": "/K"}), self.case["id"])
        self.assertEqual(run["status"], "succeeded")
        self.assertEqual(run["provenance"]["data_snapshots"][0]["record"]["revision"], 1)

    def test_phase_failure_blocks_downstream_only(self):
        thermal = sample("thermal.phase_change", mass_flow={"$ref": "bad#/values/vapor_molar_flow"})
        result = execute(self.service, {"steps": [
            {"id": "bad", "method": "phase.flash", "inputs": sample("phase.flash", k_values={"A": 0, "B": 1})},
            {"id": "thermal", "method": "thermal.phase_change", "inputs": thermal},
            {"id": "batch", "method": "batch.capacity", "inputs": sample("batch.capacity")}]})
        states = {run["step_id"]: run["status"] for run in result["runs"]}
        self.assertEqual(states, {"bad": "failed", "thermal": "blocked", "batch": "succeeded"})

    def test_gas_power_to_utility_unit_chain(self):
        result = execute(self.service, {"steps": [
            {"id": "gas", "method": "gas.compressor", "inputs": sample("gas.compressor")},
            {"id": "utility", "method": "utilities.demand", "inputs": dict(electric_power={"$ref": "gas#/values/electric_power"}, annual_operating_hours=1)}]})
        self.assertEqual(result["status"], "succeeded")
        utility = next(run for run in result["runs"] if run["step_id"] == "utility")
        self.close(utility["result"]["values"]["annual_electricity"], 600)


class Stage2RegressionTests(DatabaseCase):
    verification_phase = "기존 기능 재확인"

    def test_all_phase2_catalog_families_have_methods(self):
        catalog = self.service.modules()
        phase2 = [item for item in catalog if item["development_phase"] == 2]
        self.assertEqual(len(phase2), 16)
        self.assertTrue(all(item["methods"] for item in phase2))
        self.assertEqual(len(CASES), 23)
        self.assertTrue(len(METHODS) >= 37)

    def test_all_new_functions_preserve_inputs(self):
        for method, payload in CASES.items():
            standalone = json.loads((ROOT/"examples"/"stage2"/(method.replace(".", "_")+".json")).read_text(encoding="utf-8"))
            self.assertEqual(standalone, payload, "단독 예제와 입력 모음이 일치해야 합니다.")
            original = copy.deepcopy(payload)
            calculate(method, payload)
            self.assertEqual(original, payload, method)

    def test_new_metadata_and_db_reinitialization(self):
        first = self.service.calculate("phase.flash", sample("phase.flash"), self.case["id"])
        self.db.initialize()
        self.assertEqual(self.service.get_resource("runs", first["id"])["result"]["method"]["version"], first["method_version"])
        self.assertEqual(len(self.service.modules()), 44)


class Stage2EndToEndTests(DatabaseCase):
    verification_phase = "전체 계산 실행"

    def definition(self):
        definition = json.loads((ROOT/"examples"/"stage2_workflow.json").read_text(encoding="utf-8"))
        definition["case_id"] = self.case["id"]
        return definition

    def test_stage2_http_workflow_and_report(self):
        with running_server(self.service) as server:
            url = f"http://127.0.0.1:{server.server_port}"
            req = Request(url+"/api/workflows", json.dumps(self.definition()).encode(), headers={"Content-Type": "application/json"})
            with urlopen(req, timeout=45) as response:
                self.assertEqual(response.status, 201)
                result = json.load(response)
            self.assertEqual(len(result["runs"]), 27)
            with urlopen(url+"/api/workflows/"+result["id"]+"/report", timeout=30) as response:
                text = response.read().decode("utf-8")
            self.assertIn("economics.sensitivity", text)
            self.assertIn("controls.review", text)

    def test_stage2_cli_workflow(self):
        result = subprocess.run([sys.executable, "-m", "plantdesign", "--db", str(self.directory/"cli2.sqlite3"),
                                 "workflow", "--input", "examples/stage2_workflow.json"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(json.loads(result.stdout)["runs"]), 27)
        single = subprocess.run([sys.executable, "-m", "plantdesign", "--db", str(self.directory/"cli2.sqlite3"),
                                 "calculate", "phase.flash", "--input", "examples/stage2/phase_flash.json"], cwd=ROOT,
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(single.returncode, 0, single.stderr)
        self.close(json.loads(single.stdout)["result"]["values"]["vapor_fraction"], .5)

    def test_persistent_acceptance_artifacts(self):
        folder = Path(os.environ.get("PLANTDESIGN_VERIFICATION_OUTPUT", self.directory))
        db = Database(folder/("stage2_"+uuid4().hex[:8]+".sqlite3"))
        db.initialize()
        service = DesignService(db)
        project = service.create_resource("projects", {"name": "2차 전체 계산"})
        case = service.create_resource("cases", {"name": "2차 인수", "project_id": project["id"], "basis": {"data": "illustrative assumptions"}})
        definition = self.definition()
        definition["case_id"] = case["id"]
        result = execute(service, definition)
        self.assertEqual(result["status"], "succeeded", [(run["step_id"], run["error"]) for run in result["runs"] if run["status"] != "succeeded"])
        self.assertEqual(len(result["runs"]), 27)
        methods = {run["method_slug"] for run in result["runs"]}
        self.assertTrue(set(CASES) <= methods)
        runs = {run["step_id"]: run for run in result["runs"]}
        self.close(runs["phase_flash"]["result"]["values"]["vapor_fraction"], .5)
        self.close(runs["thermal_phase_change"]["result"]["values"]["heat_duty"], 1000)
        self.assertGreater(runs["economics_project"]["result"]["values"]["npv"], 0)
        report = export(service, [runs[key]["id"] for key in result["definition"]["execution_order"]], folder/("stage2_calculation_"+result["id"][:8]+".html"))
        workflow_path = folder/"stage2_acceptance_workflow.json"
        workflow_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        self.evidence.append(dict(workflow_id=result["id"], step_count=27, database=str(db.path), report=report["file_path"],
                                  workflow_file=str(workflow_path), outputs={key: runs[key]["result"]["values"] for key in ("phase_flash", "thermal_phase_change", "economics_project")}))
