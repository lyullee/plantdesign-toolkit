import math

from plantdesign.errors import DesignError
from plantdesign.inputs import Inputs
from plantdesign.registry import calculate
from .support import CAPEX, COST, DUTY, HX, OPEX, PIPE, PUMP, REACTION, TANK, VerificationCase, changed


class ExtremeValueTests(VerificationCase):
    def test_unit_conversion_underflow_is_error(self):
        with self.assertRaises(DesignError) as caught:
            calculate("units.convert", dict(value=1e-323, source_unit="mm", target_unit="m"))
        self.assertEqual(caught.exception.code, "numeric_range_error")

    def test_trace_component_underflow_is_error(self):
        with self.assertRaises(DesignError):
            calculate("balance.mix", {"streams": [{"mass_flow": 1e-100, "composition": {"trace": 1e-300, "bulk": 1}}]})

    def test_split_underflow_is_error(self):
        with self.assertRaises(DesignError):
            calculate("balance.split", {"stream": {"mass_flow": 1e-100, "composition": {"A": 1}},
                       "splits": [{"name": "trace", "fraction": 1e-300}, {"name": "bulk", "fraction": 1}]})

    def test_tiny_reactant_shortage_not_clamped_away(self):
        with self.assertRaises(DesignError) as caught:
            calculate("balance.reaction", changed(REACTION, component_molar_flows={"H2": 2e-12, "O2": 1e-15}, conversion=1))
        self.assertEqual(caught.exception.code, "infeasible_design")

    def test_unrepresentable_cost_is_error(self):
        with self.assertRaises(DesignError):
            calculate("cost.equipment", changed(COST, capacity=1e-300, reference_capacity=1e300, base_cost=1, scaling_exponent=1))

    def test_opex_underflow_is_error(self):
        payload = changed(OPEX, items=[dict(name="trace", category="other", annual_quantity=1e-200, quantity_unit="kg", unit_price=1e-200)])
        with self.assertRaises(DesignError):
            calculate("cost.opex", payload)

    def test_capex_underflow_is_error(self):
        with self.assertRaises(DesignError):
            calculate("cost.capex", changed(CAPEX, purchased_equipment=[{"name": "A", "cost": 1e-200}], offsite_cost=0, indirect_fraction=1e-200))

    def test_utility_underflow_is_error(self):
        with self.assertRaises(DesignError):
            calculate("utilities.demand", dict(annual_operating_hours=1, heating_duty=1e-200, steam_specific_energy=1e200))

    def test_nonfinite_input(self):
        for value in (math.inf, -math.inf, math.nan):
            with self.assertRaises(DesignError):
                calculate("thermal.duty", changed(DUTY, mass_flow=value))

    def test_result_overflow_is_error(self):
        with self.assertRaises(DesignError) as caught:
            calculate("thermal.duty", changed(DUTY, mass_flow=1e308, heat_capacity=1e308))
        self.assertEqual(caught.exception.code, "numeric_range_error")

    def test_nonzero_underflow_is_error(self):
        with self.assertRaises(DesignError) as caught:
            calculate("thermal.duty", changed(DUTY, mass_flow=1e-200, heat_capacity=1e-200))
        self.assertEqual(caught.exception.code, "numeric_range_error")

    def test_tiny_representable_duty(self):
        result = calculate("thermal.duty", dict(mass_flow=1e-200, heat_capacity=1, inlet_temperature=300, outlet_temperature=301))
        self.close(result["values"]["total_heat_duty"], 1e-200, abs_tol=0)

    def test_intermediate_underflow_recovered(self):
        result = calculate("thermal.duty", dict(mass_flow=1e-200, heat_capacity=1e-200, inlet_temperature=1, outlet_temperature=1e300))
        self.close(result["values"]["total_heat_duty"], 1e-100, abs_tol=0)

    def test_tiny_pipe_does_not_silently_become_zero(self):
        try:
            result = calculate("hydraulics.pipe", changed(PIPE, volume_flow=1e-250))
        except DesignError as exc:
            self.assertEqual(exc.code, "numeric_range_error")
        else:
            self.assertGreater(result["values"]["total_pressure_drop"], 0)

    def test_large_tank_geometry_remains_finite(self):
        result = calculate("tank.size", changed(TANK, required_liquid_volume=1e308, working_fraction=1))["values"]
        self.close(result["internal_diameter"], math.exp((math.log(1e308)+math.log(4/math.pi))/3), rel=1e-12)

    def test_large_lmtd_avoids_average_overflow(self):
        result = calculate("thermal.exchanger", changed(HX, heat_duty=1e307, overall_coefficient=1,
                            hot_inlet_temperature=1.5e308, hot_outlet_temperature=1.4e308,
                            cold_inlet_temperature=4e307, cold_outlet_temperature=5e307))["values"]
        self.close(result["lmtd"], 1e308)
        self.close(result["required_area"], .1)

    def test_cost_intermediate_ratio_underflow(self):
        result = calculate("cost.equipment", changed(COST, capacity=1e-300, reference_capacity=1e300,
                                                     base_cost=1e300, scaling_exponent=1))["values"]
        self.close(result["total_purchase_cost"], 1e-300, rel=1e-10, abs_tol=0)

    def test_integer_does_not_round(self):
        original = 9007199254740993
        try:
            result = calculate("tank.size", changed(TANK, tank_count=original))
        except DesignError:
            return
        self.assertEqual(result["values"]["tank_count"], original)

    def test_laminar_upper_boundary(self):
        result = calculate("hydraulics.pipe", changed(PIPE, viscosity=100/2299.999))["values"]
        self.assertEqual(result["flow_regime"], "laminar")

    def test_transition_boundary_rejected(self):
        with self.assertRaises(DesignError):
            calculate("hydraulics.pipe", changed(PIPE, viscosity=100/2300))

    def test_turbulent_boundary_accepted(self):
        result = calculate("hydraulics.pipe", changed(PIPE, viscosity=100/4000))["values"]
        self.assertEqual(result["flow_regime"], "turbulent")

    def test_no_duty_exact_zero(self):
        self.close(calculate("thermal.duty", changed(DUTY, outlet_temperature=300))["values"]["total_heat_duty"], 0)

    def test_gravity_head_does_not_create_negative_motor_power(self):
        result = calculate("pump.size", changed(PUMP, destination_pressure=50000))
        self.close(result["values"]["electric_power"], 0)
        self.assertTrue(result["warnings"])

    def test_negative_available_npsh_is_flagged(self):
        result = calculate("pump.size", changed(PUMP, suction_absolute_pressure=1000, vapor_pressure=2000))
        self.assertLess(result["values"]["npsh_available"], 0)
        self.assertTrue(result["warnings"])
