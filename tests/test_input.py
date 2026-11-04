from plantdesign.errors import DesignError
from plantdesign.jsonio import loads
from plantdesign.registry import calculate
from .support import COST, DUTY, HX, MIX, PIPE, PUMP, REACTION, TANK, VerificationCase, changed


class InputValidationTests(VerificationCase):
    def test_json_duplicate_key(self):
        with self.assertRaises(DesignError):
            loads('{"a":1,"a":2}')

    def test_json_nan(self):
        with self.assertRaises(DesignError):
            loads('{"a":NaN}')

    def test_json_float_overflow(self):
        with self.assertRaises(DesignError):
            loads('{"a":1e999}')

    def test_json_explicit_depth_bound_ignores_quoted_escaped_brackets(self):
        import json
        from plantdesign.jsonio import MAX_JSON_DEPTH
        self.assertIsInstance(loads('['*MAX_JSON_DEPTH+'0'+']'*MAX_JSON_DEPTH),list)
        with self.assertRaises(DesignError):
            loads('['*(MAX_JSON_DEPTH+1)+'0'+']'*(MAX_JSON_DEPTH+1))
        text='[{'*1000+'\\"'+']}'*1000
        self.assertEqual(loads(json.dumps({'text':text})),{'text':text})
        self.assertEqual(loads(json.dumps({'text':text}).encode('utf-8')),{'text':text})


CASES = [
    ("missing_unit_in_quantity", "hydraulics.pipe", changed(PIPE, internal_diameter={"value": 100})),
    ("missing_value_in_quantity", "hydraulics.pipe", changed(PIPE, internal_diameter={"unit": "mm"})),
    ("wrong_dimension", "hydraulics.pipe", changed(PIPE, internal_diameter={"value": 1, "unit": "kg"})),
    ("missing_required", "hydraulics.pipe", {key: value for key, value in PIPE.items() if key != "density"}),
    ("negative_flow", "hydraulics.pipe", changed(PIPE, volume_flow=-1)),
    ("zero_diameter", "hydraulics.pipe", changed(PIPE, internal_diameter=0)),
    ("negative_viscosity", "hydraulics.pipe", changed(PIPE, viscosity=-1)),
    ("both_flow_bases", "hydraulics.pipe", changed(PIPE, mass_flow=1)),
    ("unknown_input", "hydraulics.pipe", changed(PIPE, densitty=1000)),
    ("bool_number", "hydraulics.pipe", changed(PIPE, density=True)),
    ("string_number", "hydraulics.pipe", changed(PIPE, density="1000")),
    ("roughness_exceeds_diameter_laminar", "hydraulics.pipe", changed(PIPE, roughness=1)),
    ("missing_gauge_reference", "pump.size", changed(PUMP, source_pressure={"value": 1, "unit": "barg"})),
    ("gauge_for_pressure_loss", "pump.size", changed(PUMP, pressure_losses={"value": 1, "unit": "barg", "atmospheric_pressure": 100000})),
    ("efficiency_above_one", "pump.size", changed(PUMP, pump_efficiency=1.1)),
    ("zero_efficiency", "pump.size", changed(PUMP, pump_efficiency=0)),
    ("npsh_without_vapor", "pump.size", changed(PUMP, suction_absolute_pressure=100000)),
    ("zero_working_fraction", "tank.size", changed(TANK, working_fraction=0)),
    ("incompatible_tank_inputs", "tank.size", changed(TANK, volume_flow=1, storage_time=1)),
    ("fractional_tank_count", "tank.size", changed(TANK, tank_count=1.5)),
    ("mass_fractions_not_unity", "balance.mix", {"streams": [{"mass_flow": 1, "composition": {"A": .2}}]}),
    ("split_fractions_not_unity", "balance.split", {"stream": MIX["streams"][0], "splits": [{"name": "a", "fraction": .2}]}),
    ("unbalanced_reaction", "balance.reaction", changed(REACTION, molecular_weights={"H2": .002, "O2": .032, "H2O": .02})),
    ("insufficient_reactant", "balance.reaction", changed(REACTION, component_molar_flows={"H2": 2, "O2": .01}, conversion=1)),
    ("negative_absolute_temperature", "thermal.duty", changed(DUTY, inlet_temperature={"value": -274, "unit": "degC"})),
    ("latent_fraction_without_heat", "thermal.duty", changed(DUTY, phase_change_fraction=1)),
    ("temperature_cross", "thermal.exchanger", changed(HX, cold_outlet_temperature=400)),
    ("zero_u", "thermal.exchanger", changed(HX, overall_coefficient=0)),
    ("cooling_without_water_data", "utilities.demand", {"cooling_duty": 100, "annual_operating_hours": 100}),
    ("currency_without_fx", "cost.equipment", changed(COST, target_currency="KRW")),
    ("date_without_index", "cost.equipment", changed(COST, target_date="2027-11-04")),
    ("compact_date_format", "cost.equipment", changed(COST, basis_date="20261104")),
    ("out_of_capacity_range", "cost.equipment", changed(COST, maximum_capacity=10)),
]


def reject_case(slug, payload):
    def test(self):
        with self.assertRaises(DesignError) as caught:
            calculate(slug, payload)
        self.evidence.append({"method": slug, "error": caught.exception.as_dict()})
        self.assertNotEqual(caught.exception.code, "internal_error")
    return test


for name, slug, payload in CASES:
    setattr(InputValidationTests, "test_" + name, reject_case(slug, payload))
