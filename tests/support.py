import copy
import math
import tempfile
import unittest
from pathlib import Path

from plantdesign.database import Database
from plantdesign.service import DesignService

ROOT = Path(__file__).resolve().parents[1]
PIPE = dict(volume_flow=math.pi / 400, density=1000, viscosity=1,
            internal_diameter=.1, length=10, roughness=0, minor_loss_coefficient=0)
PUMP = dict(volume_flow=.01, density=1000, source_pressure=100000,
            destination_pressure=198066.5, pump_efficiency=.5, motor_efficiency=.8)
TANK = dict(required_liquid_volume=8, working_fraction=.8, height_to_diameter_ratio=1)
HX = dict(heat_duty=10000, hot_inlet_temperature=373.15, hot_outlet_temperature=353.15,
          cold_inlet_temperature=293.15, cold_outlet_temperature=313.15, overall_coefficient=100)
DUTY = dict(mass_flow=2, heat_capacity=1000, inlet_temperature=300, outlet_temperature=310)
MIX = {"streams": [{"name": "A", "mass_flow": 2, "composition": {"A": 1}},
                   {"name": "B", "mass_flow": 3, "composition": {"B": 1}}]}
REACTION = dict(component_molar_flows={"H2": 2, "O2": 1}, stoichiometry={"H2": -2, "O2": -1, "H2O": 2},
                molecular_weights={"H2": .002, "O2": .032, "H2O": .018}, key_reactant="H2", conversion=.5)
COST = dict(capacity_dimension="area", capacity=40, reference_capacity=10, base_cost=100,
            scaling_exponent=.5, base_currency="USD", basis_date="2026-11-04",
            target_date="2026-11-04", basis_note="독립 검증용 가상 기준값")
CAPEX = dict(currency="USD", basis_date="2026-11-04", purchased_equipment=[{"name": "A", "cost": 100}],
             installation_factor=2, offsite_cost=50, indirect_fraction=.1,
             contingency_fraction=.2, working_capital=30, land_cost=40)
OPEX = dict(currency="USD", basis_date="2026-11-04", annual_production=10, production_unit="t",
            items=[dict(name="A", category="raw_material", annual_quantity=10, quantity_unit="kg", unit_price=2),
                   dict(name="B", category="labor", annual_quantity=1, quantity_unit="year", unit_price=30)])


def changed(base, **values):
    return {**copy.deepcopy(base), **values}


class VerificationCase(unittest.TestCase):
    def setUp(self):
        self.evidence = []

    def close(self, actual, expected, *, rel=1e-9, abs_tol=1e-12, label="value"):
        self.evidence.append(dict(label=label, actual=actual, expected=expected, rel_tol=rel, abs_tol=abs_tol))
        self.assertTrue(math.isfinite(actual), f"{label}: nonfinite {actual}")
        self.assertTrue(math.isclose(actual, expected, rel_tol=rel, abs_tol=abs_tol),
                        f"{label}: actual={actual!r}, expected={expected!r}")


class DatabaseCase(VerificationCase):
    def setUp(self):
        super().setUp()
        scratch = ROOT / "tmp" / "verification"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.db = Database(self.directory / "verification.sqlite3")
        self.db.initialize()
        self.service = DesignService(self.db)
        self.project = self.service.create_resource("projects", {"name": "검증 프로젝트"})
        self.case = self.service.create_resource("cases", {"name": "기준", "project_id": self.project["id"], "basis": {"version": 1}})
