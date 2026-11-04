import copy
import json
import math
from pathlib import Path

from plantdesign.errors import DesignError
from plantdesign.registry import calculate,METHODS
from plantdesign.integration import IntegrationService
from plantdesign.dwsim_workbench import DwsimWorkbench
from plantdesign.process_assessment import create_plan
from .support import VerificationCase,DatabaseCase,ROOT
from .test_dwsim_process import patch_process
from .test_api_resources import APICase


SLUGS=('thermal.pinch','process.routes','vessel.preliminary','reactor.ideal','separator.gravity','separation.adsorption','separation.membrane',
       'separation.ion_exchange','separation.crystallization','design.optimize','economics.uncertainty','safety.hazop_fmea','safety.relief',
       'environment.inventory','layout.review','properties.interpolate','pump.operating_point','utilities.inventory','hydraulics.economic',
       'assessment.process','balance.recycle','environment.treatment','environment.receiving_water','environment.noise','environment.impacts')
SAMPLES={slug:json.loads((ROOT/'examples/stage3'/(slug.replace('.','_')+'.json')).read_text(encoding='utf-8')) for slug in SLUGS}


def run(slug,**overrides):return calculate(slug,{**copy.deepcopy(SAMPLES[slug]),**overrides})['values']


class Stage3InputTests(VerificationCase):
    verification_phase='입력 검사'

    def test_dimension_missing_fields_and_inconsistent_disposition_rejected(self):
        for slug,changes in [('thermal.pinch',{'minimum_approach':{'value':10,'unit':'kg'}}),('separation.membrane',{'water_recovery':1}),('properties.interpolate',{'temperature':350}),('safety.relief',{'back_absolute_pressure':400000})]:
            with self.subTest(slug=slug),self.assertRaises(DesignError):run(slug,**changes)
        changed=copy.deepcopy(SAMPLES['environment.inventory']);changed['streams'][0]['disposition']['air']=.3
        with self.assertRaises(DesignError):calculate('environment.inventory',changed)

    def test_assessment_factor_currency_and_quality_basis_validated(self):
        for mutate in (lambda b:b['emission_factors']['electricity'].update(unit='kgCO2e/GJ'),lambda b:b['steam_price_per_kg'].update(unit='KRW/kg'),lambda b:b['stream_disposition']['GAS'].update(air=.5)):
            data=copy.deepcopy(SAMPLES['assessment.process']);mutate(data['basis'])
            with self.assertRaises(DesignError):calculate('assessment.process',data)

    def test_hazard_closure_unknown_nodes_and_duplicates_rejected(self):
        for mutate in (lambda d:d['reviews'][0].update(status='closed'),lambda d:d['reviews'][0].update(node='missing'),lambda d:d['reviews'].append(copy.deepcopy(d['reviews'][0]))):
            data=copy.deepcopy(SAMPLES['safety.hazop_fmea']);mutate(data)
            with self.assertRaises(DesignError):calculate('safety.hazop_fmea',data)

    def test_invalid_kinetics_curve_and_distribution_rejected(self):
        with self.assertRaises(DesignError):run('reactor.ideal',conversion=1)
        with self.assertRaises(DesignError):run('pump.operating_point',curve=[dict(volume_flow=0,head=10),dict(volume_flow=.02,head=30)])
        with self.assertRaises(DesignError):run('economics.uncertainty',distributions={'annual_revenue':dict(distribution='triangular',minimum=1,mode=3,maximum=2)})


class Stage3FormulaTests(VerificationCase):
    verification_phase='계산식 확인'

    def test_pinch_problem_table_has_independent_targets(self):
        v=run('thermal.pinch');self.close(v['minimum_heating'],0);self.close(v['minimum_cooling'],0);self.close(v['maximum_heat_recovery'],10000)
        v=run('thermal.pinch',streams=[dict(name='H',inlet_temperature=400,outlet_temperature=300,heat_capacity_flow_W_K=100),dict(name='C',inlet_temperature=300,outlet_temperature=400,heat_capacity_flow_W_K=100)])
        self.close(v['minimum_heating'],1000);self.close(v['minimum_cooling'],1000);self.close(v['maximum_heat_recovery'],9000)

    def test_reactor_residence_heat_and_recycle_balances(self):
        c=run('reactor.ideal');self.close(c['active_volume'],.1);self.close(c['heat_duty'],-5000)
        p=run('reactor.ideal',reactor_type='PFR');self.close(p['active_volume'],.1*math.log(2))
        d=copy.deepcopy(SAMPLES['reactor.ideal']);d.pop('volume_flow');d.update(reactor_type='batch',charge_volume=1)
        b=calculate('reactor.ideal',d)['values'];self.close(b['reaction_time'],10*math.log(2));self.close(b['reaction_heat'],-500000)
        v=run('balance.recycle');self.close(v['reactor_reactant_feed'],100/.595);self.close(v['fresh_balance_residual'],0,abs_tol=1e-10)

    def test_separation_equilibrium_and_capacity_hand_values(self):
        self.close(run('separation.adsorption')['adsorbent_mass'],45)
        v=run('separation.membrane');self.close(v['membrane_area'],500);self.close(v['permeate_concentration'],.1);self.close(v['retentate_concentration'],1.9)
        self.close(run('separation.ion_exchange')['resin_volume'],.009)
        v=run('separation.crystallization');self.close(v['crystal_mass_flow'],1.6);self.close(v['mother_liquor_mass_flow'],8.4);self.close(v['mass_residual'],0)

    def test_vessel_relief_and_gravity_physical_relations(self):
        v=run('vessel.preliminary');self.close(v['shell_thickness'],1e6/(2*(.85e8-.6e6))+.002);self.assertGreater(v['estimated_empty_mass'],0)
        v=run('safety.relief');self.assertTrue(v['choked']);self.assertGreater(v['required_area'],0)

    def test_liquid_relief_has_bernoulli_area(self):
        data=copy.deepcopy(SAMPLES['safety.relief']);data.update(fluid_model='incompressible_liquid',density=1000)
        for key in ('heat_capacity_ratio','molar_mass','temperature'):data.pop(key)
        v=calculate('safety.relief',data)['values'];self.close(v['required_area'],1/(.8*math.sqrt(2*1000*200000)))

    def test_environment_water_pollutants_and_treatment_conserve_loads(self):
        v=run('environment.inventory');self.close(v['annual_CO2e'],400);self.close(v['annual_water_withdrawal'],28800);self.close(v['annual_water_consumption'],14400)
        self.close(v['annual_pollutants_kg']['wastewater/methanol'],28800);self.close(v['annual_disposition_kg']['air'],0)
        v=run('environment.treatment');self.close(v['outlet_pollutant_mass_flows']['VOC'],.005);self.close(v['removed_loads']['VOC'],.095);self.close(v['annual_electricity'],12000)
        v=run('environment.receiving_water');self.close(v['mixed_temperature'],295.15);self.close(v['mixed_concentrations_kg_m3']['A'],.002);self.close(v['thermal_discharge'],84000000)
        self.close(run('environment.noise')['receiver_level_dBA'],90-20-10*math.log10(4*math.pi)+10*math.log10(2))
        self.close(run('environment.impacts')['impacts']['GWP_example']['value'],150)

    def test_interpolation_curve_utility_layout_and_scores(self):
        self.close(run('properties.interpolate')['property_value'],990)
        v=run('pump.operating_point');q=(-1000+math.sqrt(1000000+8000000))/200000;self.close(v['operating_volume_flow'],q);self.close(v['operating_head'],10+1e5*q*q)
        v=run('utilities.inventory');self.close(next(i for i in v['totals'] if i['utility']=='electricity')['annual_quantity'],8000)
        v=run('layout.review');self.close(v['connections'][0]['clearance_m'],8);self.close(v['total_rectilinear_pipe_length'],10);self.assertEqual(v['violations'],0)
        v=run('process.routes');self.assertTrue(all(a['pareto'] for a in v['alternatives']))
        self.close(run('safety.hazop_fmea')['maximum_rpn'],96)
        self.close(run('separator.gravity')['allowable_velocity'],.1*math.sqrt(499))
        v=run('hydraulics.economic',hydraulic_inputs=dict(volume_flow=1e-6,density=1000,viscosity=1,length=100))
        expected=1000+128*100*1e-6/(math.pi*.05**4)*1e-6/.8*8000/1000*.1
        self.close(v['minimum_annualized_cost'],expected)

    def test_process_cashflows_and_inventory_independent_references(self):
        data=SAMPLES['assessment.process'];v=run('assessment.process');b=data['basis'];m=data['process_metrics']
        from plantdesign.units import to_si
        steam=to_si(m['reboiler_duty'],'power')/2100000*8000*3600;self.close(v['annual_cost_breakdown']['steam'],steam*.025)
        expected_npv=-v['initial_capital']-100000
        for year,row in enumerate(v['cash_flow_schedule'],1):expected_npv+=row['project_cash_flow']/(1.08**year)
        self.close(v['npv'],expected_npv)
        e=v['environmental_inventory'];self.close(v['annual_CO2e'],sum(a['quantity']*a['factor'] for a in e['emission_activities']))
        self.close(v['annual_air_mass'],0)


class Stage3ExtremeTests(VerificationCase):
    verification_phase='극단적인 값 확인'

    def test_overflow_underflow_and_nonfinite_inputs_rejected(self):
        for slug,changes in [('thermal.pinch',{'minimum_approach':float('nan')}),('separation.membrane',{'hydraulic_permeability_m_Pa_s':1e-320,'pressure_difference':1e-10,'osmotic_pressure_difference':0}),('separation.adsorption',{'solute_mass_flow':1e308,'adsorption_time':1e308}),('reactor.ideal',{'rate_constant_SI':0})]:
            with self.subTest(slug=slug),self.assertRaises(DesignError):run(slug,**changes)

    def test_zero_production_does_not_divide_by_zero(self):
        data=copy.deepcopy(SAMPLES['assessment.process'])
        for key in data['basis']['stream_disposition']:data['basis']['stream_disposition'][key]=dict(product=0,air=0,wastewater=1,solid=0,recycle=0)
        v=calculate('assessment.process',data)['values'];self.assertIsNone(v['CO2e_per_kg_product']);self.assertIsNone(v['operating_cost_per_kg_product']);self.close(v['annual_revenue'],0)

    def test_optimizer_and_uncertainty_bounds_and_determinism(self):
        with self.assertRaises(DesignError):run('design.optimize',grid_points=201)
        with self.assertRaises(DesignError):run('economics.uncertainty',samples=2001)
        a=run('economics.uncertainty');b=run('economics.uncertainty');self.assertEqual(a,b);self.assertLessEqual(a['p05_npv'],a['p95_npv'])
        self.close(run('design.optimize')['best']['variable'],.4)

    def test_sale_quality_failure_zeroes_revenue_without_hiding_mass(self):
        data=copy.deepcopy(SAMPLES['assessment.process']);data['basis']['minimum_methanol_mass_fraction']={'GAS':1,'LIQUID':1,'BOTTOMS':1}
        result=calculate('assessment.process',data);self.close(result['values']['annual_revenue'],0);self.assertTrue(result['warnings']);self.assertFalse(result['checks']['product_quality_met'])


class AssessmentCase(DatabaseCase):
    def setUp(self):
        super().setUp();self.integration=IntegrationService(self.service);self.manager=DwsimWorkbench(self.service,self.integration);patch_process(self)

    def process(self):
        study=self.manager.submit(dict(case_id=self.case['id'],preset_id='integrated_process',scenarios=[dict(name='alternative',controls={}),dict(name='bad',controls={'feed_flow':{'value':0,'unit':'kg/s'}})]),start=False)
        self.manager.execute(study['id']);return self.db.get('dwsim_study',study['id'])


class Stage3IntegrationTests(AssessmentCase):
    verification_phase='모듈 연결 확인'

    def test_baseline_and_six_variants_fit_existing_output_limit(self):
        study=self.manager.submit(dict(case_id=self.case['id'],preset_id='integrated_process',scenarios=[dict(name='condition '+str(i),controls={}) for i in range(6)]),start=False)
        self.manager.execute(study['id']);connected=create_plan(self.manager,study['id'],SAMPLES['assessment.process']['basis'])
        result=self.integration.run(connected['plan_id'],{});self.assertEqual(result['status'],'succeeded');self.assertEqual(len(result['workflow']['runs']),7)

    def test_native_references_assessments_database_and_reuse(self):
        study=self.process();connected=create_plan(self.manager,study['id'],SAMPLES['assessment.process']['basis']);self.assertEqual(len(connected['omitted']),1)
        first=self.integration.run(connected['plan_id'],{});self.assertEqual(first['status'],'succeeded');self.assertEqual(len(first['workflow']['runs']),2)
        repeat=self.integration.run(connected['plan_id'],{});self.assertEqual(repeat['summary']['reused_count'],2)
        self.assertTrue(any(b['kind']=='reference_data' for b in first['workflow']['runs'][0]['provenance']['context']['bindings']))

    def test_cross_case_or_modified_snapshot_cannot_feed_assessment(self):
        study=self.process();ref=self.service.get_resource('reference-data',study['results']['items'][0]['reference_id'])
        data=copy.deepcopy(ref['data']);data['values']['feed_mass']['value']+=1
        self.service.update_resource('reference-data',ref['id'],dict(revision=ref['revision'],data=data))
        with self.assertRaises(DesignError):create_plan(self.manager,study['id'],SAMPLES['assessment.process']['basis'])

    def test_price_change_recomputes_but_old_basis_and_report_remain(self):
        study=self.process();connected=create_plan(self.manager,study['id'],SAMPLES['assessment.process']['basis']);first=self.integration.run(connected['plan_id'],{})
        basis=copy.deepcopy(SAMPLES['assessment.process']['basis']);basis['electricity_price_per_kWh']['value']*=2
        second=self.integration.run(connected['plan_id'],dict(parameters={'assessment_basis':basis}));self.assertEqual(second['summary']['reused_count'],0)
        self.assertGreater(second['workflow']['runs'][0]['result']['values']['annual_operating_cost'],first['workflow']['runs'][0]['result']['values']['annual_operating_cost'])
        from plantdesign.reports import render
        self.assertIn('annual_CO2e',render(self.service,[first['workflow']['runs'][0]['id']]))


class Stage3RegressionTests(DatabaseCase):
    verification_phase='기존 기능 재확인'

    def test_all_44_catalog_families_have_initial_implementation_and_samples(self):
        self.assertEqual(len(self.service.modules()),44);self.assertTrue(all(i['implementation_status']!='planned' for i in self.service.modules()))
        self.assertTrue(set(SLUGS)<=set(METHODS));self.assertGreaterEqual(len(METHODS),62)
        samples=json.loads((ROOT/'plantdesign/api_examples.json').read_text(encoding='utf-8'))['methods'];self.assertEqual(set(samples),set(METHODS))

    def test_new_calculations_do_not_mutate_inputs(self):
        for slug,data in SAMPLES.items():
            before=copy.deepcopy(data);calculate(slug,data);self.assertEqual(data,before,slug)


class Stage3EndToEndTests(APICase):
    verification_phase='전체 계산 실행'

    def test_http_native_study_to_assessment_plan_report(self):
        patch_process(self)
        study=self.json('/api/dwsim/studies',dict(case_id=self.case['id'],preset_id='integrated_process'),202)
        import time
        for _ in range(300):
            current=self.json('/api/dwsim/studies/'+study['id'])
            if current['status'] not in ('queued','running'):break
            time.sleep(.01)
        basis=self.json('/api/dwsim/assessment-basis');result=self.json('/api/dwsim/studies/'+study['id']+'/assessment',dict(basis=basis),201)
        self.assertEqual(result['run']['status'],'succeeded');self.assertEqual(self.request('/ui/assessment.js')[0],404)
        self.assertEqual(self.request('/api/plan-runs/'+result['run']['id']+'/report')[0],200)
        status,_,body=self.request('/api/assessments/'+result['run']['id']+'/report');self.assertEqual(status,200)
        for text in ('IRR','연간 취수량','현금흐름','환경 인벤토리','실행 당시 평가 기준'):self.assertIn(text,body.decode('utf-8') if isinstance(body,bytes) else body)
