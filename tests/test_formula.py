import math

from plantdesign.registry import calculate
from .support import CAPEX, COST, DUTY, HX, MIX, OPEX, PIPE, PUMP, REACTION, TANK, VerificationCase, changed


class FormulaTests(VerificationCase):
    def values(self, method, inputs):
        return calculate(method, inputs)["values"]

    def test_length_definition(self):
        self.close(self.values("units.convert", dict(value=1, source_unit="in", target_unit="mm"))["converted_value"], 25.4)

    def test_freezing_temperature(self):
        self.close(self.values("units.convert", dict(value=32, source_unit="degF", target_unit="degC"))["converted_value"], 0)

    def test_gauge_absolute(self):
        self.close(self.values("units.convert", dict(value=1, source_unit="barg", target_unit="Pa", atmospheric_pressure=101325))["converted_value"], 201325)

    def test_mixture(self):
        values = self.values("balance.mix", MIX)
        self.close(values["mass_flow"], 5)
        self.close(values["composition"]["A"], .4)
        self.close(values["composition"]["B"], .6)
        self.close(values["mass_balance_residual"], 0)

    def test_split(self):
        values = self.values("balance.split", {"stream": {"mass_flow": 10, "composition": {"A": 1}},
                                               "splits": [{"name": "a", "fraction": .3}, {"name": "b", "fraction": .7}]})
        self.close(values["outlets"][0]["mass_flow"], 3)
        self.close(values["outlets"][1]["mass_flow"], 7)

    def test_stoichiometric_conversion(self):
        values = self.values("balance.reaction", REACTION)
        for key, expected in {"H2": 1, "O2": .5, "H2O": 1}.items():
            self.close(values["component_molar_flows"][key], expected, label=key)
        self.close(values["mass_flow"], .036)

    def test_sensible_heat(self):
        self.close(self.values("thermal.duty", DUTY)["total_heat_duty"], 20000)

    def test_latent_heat(self):
        self.close(self.values("thermal.duty", changed(DUTY, latent_heat=100000, phase_change_fraction=.5))["total_heat_duty"], 120000)

    def test_cooling_sign(self):
        values = self.values("thermal.duty", changed(DUTY, outlet_temperature=290))
        self.close(values["total_heat_duty"], -20000)
        self.close(values["cooling_duty"], 20000)

    def test_pipe_hagen_poiseuille(self):
        # D=.1m, L=10m, v=1m/s, mu=1Pa*s: deltaP=32*mu*L*v/D^2=32000Pa.
        values = self.values("hydraulics.pipe", PIPE)
        self.close(values["velocity"], 1)
        self.close(values["reynolds"], 100)
        self.close(values["darcy_friction_factor"], .64)
        self.close(values["total_pressure_drop"], 32000)

    def test_pipe_minor_losses(self):
        values = self.values("hydraulics.pipe", changed(PIPE, minor_loss_coefficient=2))
        self.close(values["minor_pressure_drop"], 1000)
        self.close(values["total_pressure_drop"], 33000)

    def test_colebrook_independent_root(self):
        # Bisection of the defining equation, independent of production fixed-point iteration.
        reynolds, roughness = 100000, .0002
        lo, hi = .005, .1
        for _ in range(100):
            middle = (lo + hi) / 2
            residual = 1/math.sqrt(middle) + 2*math.log10(roughness/3.7 + 2.51/(reynolds*math.sqrt(middle)))
            if residual > 0:
                lo = middle
            else:
                hi = middle
        values = self.values("hydraulics.pipe", changed(PIPE, viscosity=.001, roughness=.00002))
        self.close(values["darcy_friction_factor"], (lo+hi)/2, rel=1e-8)

    def test_pump_ten_metre_head(self):
        values = self.values("pump.size", PUMP)
        self.close(values["system_head"], 10)
        self.close(values["hydraulic_power"], 980.665)
        self.close(values["shaft_power"], 1961.33)
        self.close(values["electric_power"], 2451.6625)

    def test_npsh(self):
        values = self.values("pump.size", changed(PUMP, suction_absolute_pressure=100000, vapor_pressure=1933.5,
                                                 suction_velocity=0, npsh_required=9, npsh_margin=1))
        self.close(values["npsh_available"], 10)
        self.close(values["npsh_surplus"], 1)

    def test_tank_geometry(self):
        values = self.values("tank.size", TANK)
        self.close(values["total_gross_volume"], 10)
        self.close(math.pi*values["internal_diameter"]**2*values["cylindrical_height"]/4, 10)

    def test_tank_residence(self):
        values = self.values("tank.size", dict(volume_flow={"value": 10, "unit": "m3/h"}, storage_time={"value": 2, "unit": "h"}, working_fraction=.5))
        self.close(values["total_gross_volume"], 40)

    def test_exchanger_equal_end_differences(self):
        values = self.values("thermal.exchanger", HX)
        self.close(values["lmtd"], 60)
        self.close(values["required_area"], 5/3)

    def test_exchanger_unequal_end_differences(self):
        values = self.values("thermal.exchanger", changed(HX, cold_outlet_temperature=323.15))
        self.close(values["lmtd"], 54.84814947747078)

    def test_utility_quantities(self):
        values = self.values("utilities.demand", dict(heating_duty=2000, cooling_duty=4000, electric_power=1000,
                           steam_specific_energy=1000, cooling_water_heat_capacity=1000,
                           cooling_water_temperature_rise=2, annual_operating_hours=1))
        self.close(values["steam_mass_flow"], 2)
        self.close(values["cooling_water_mass_flow"], 2)
        self.close(values["annual_steam_mass"], 7200)
        self.close(values["annual_electricity"], 1)

    def test_cost_square_root(self):
        self.close(self.values("cost.equipment", COST)["total_purchase_cost"], 200)

    def test_cost_corrections(self):
        values = self.values("cost.equipment", changed(COST, target_date="2027-11-04", base_index=100, target_index=200,
                            target_currency="KRW", exchange_rate=1000, material_factor=2, pressure_factor=3, location_factor=4, quantity=2))
        self.close(values["total_purchase_cost"], 19200000)

    def test_capex_bases(self):
        values = self.values("cost.capex", CAPEX)
        self.close(values["total_direct_cost"], 250)
        self.close(values["indirect_cost"], 25)
        self.close(values["contingency"], 55)
        self.close(values["fixed_capital"], 330)
        self.close(values["total_capital"], 400)

    def test_opex(self):
        values = self.values("cost.opex", OPEX)
        self.close(values["annual_operating_cost"], 50)
        self.close(values["unit_production_cost"], 5)
