import json
import math

from plantdesign.errors import DesignError
from plantdesign.registry import calculate
from plantdesign.integration import IntegrationService
from .support import VerificationCase, DatabaseCase, ROOT

BASE=json.loads((ROOT/'examples/circulation.json').read_text(encoding='utf-8'))


class CirculationInputTests(VerificationCase):
    verification_phase='입력 검사'

    def test_infeasible_temperatures_and_power_rejected(self):
        for changes in (dict(return_temperature=320),dict(cooling_water_outlet_temperature=280),dict(cooling_water_inlet_temperature=300),dict(hot_water_mass_flow=.01),dict(steam_condensing_temperature=350),dict(pump_electric_power=999),dict(mass_flow=0)):
            with self.subTest(changes=changes), self.assertRaises(DesignError):
                calculate('thermal.circulation',{**BASE,**changes})


class CirculationFormulaTests(VerificationCase):
    verification_phase='계산식 확인'

    def test_closed_loop_hand_calculation(self):
        v=calculate('thermal.circulation',BASE)['values']
        self.close(v['heating_duty'],840000)
        self.close(v['cooling_duty'],841000)
        self.close(v['motor_heat_to_ambient'],200)
        self.close(v['cooler_inlet_temperature'],313.15+1000/42000)
        self.close(v['cooling_water_mass_flow'],841000/21000)
        self.close(v['return_temperature'],293.15)
        self.close(v['loop_energy_residual'],0)
        self.close(v['total_energy_residual'],0)


class CirculationExtremeTests(VerificationCase):
    verification_phase='극단적인 값 확인'

    def test_zero_pump_power_and_thermal_limit(self):
        v=calculate('thermal.circulation',{**BASE,'pump_shaft_power':0,'pump_electric_power':0})['values']
        self.close(v['cooling_duty'],v['heating_duty'])
        with self.assertRaises(DesignError):
            calculate('thermal.circulation',{**BASE,'mass_flow':1e308,'heat_capacity':1e308})


class CirculationIntegrationTests(DatabaseCase):
    verification_phase='모듈 연결 확인'

    def test_pump_heat_and_cooling_recompute_with_flow(self):
        s=IntegrationService(self.service)
        imported=s.import_blueprint(json.loads((ROOT/'examples/integrated_project.json').read_text(encoding='utf-8')))
        for flow in (28.8,36,43.2):
            run=s.run(imported['plan_id'],{'parameters':{'flow':{'value':flow,'unit':'m3/h'}}})
            self.assertEqual(run['status'],'succeeded',run['error'])
            rr={r['step_id']:r['result'] for r in run['workflow']['runs']}
            v=rr['loop']['values']; n=rr['loop']['normalized_inputs']; p=rr['pump']['values']
            water=rr['utility']['values']['cooling_water_mass_flow']
            qwater=water*n['cooling_water_heat_capacity']*(n['cooling_water_outlet_temperature']-n['cooling_water_inlet_temperature'])
            self.close(v['heating_duty']+p['shaft_power']-qwater,0,abs_tol=1e-7)
            self.close(rr['cooler']['normalized_inputs']['hot_inlet_temperature'],v['cooler_inlet_temperature'])
            self.close(rr['cooler']['normalized_inputs']['heat_duty'],qwater)
            self.close(v['return_temperature'],n['return_temperature'])
            # Removing pump heat must produce a detectable energy deficit.
            self.assertGreater(abs(v['heating_duty']-qwater),100)
