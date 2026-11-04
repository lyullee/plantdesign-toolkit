import copy
import json
import math
from plantdesign.errors import DesignError
from plantdesign.registry import METHODS,calculate
from plantdesign.process_assessment import create_plan
from .support import ROOT,VerificationCase
from .test_stage3 import AssessmentCase
from .test_api_resources import APICase
from .test_dwsim_process import patch_process

SLUGS=('thermal.pinch_segmented','thermal.exchanger_rating','reactor.nonisothermal','design.multivariable','assessment.risk')
SAMPLES={s:json.loads((ROOT/'examples/stage4'/(s.replace('.','_')+'.json')).read_text(encoding='utf-8')) for s in SLUGS}
def value(slug,**changes):return calculate(slug,{**copy.deepcopy(SAMPLES[slug]),**changes})['values']


class RefinementInputTests(VerificationCase):
    verification_phase='입력 검사'
    def test_discontinuous_segments_and_wrong_units_rejected(self):
        d=copy.deepcopy(SAMPLES['thermal.pinch_segmented']);d['streams'][0]['segments'][1]['inlet_temperature']=349
        with self.assertRaises(DesignError):calculate('thermal.pinch_segmented',d)
        with self.assertRaises(DesignError):value('thermal.exchanger_rating',area={'value':10,'unit':'kg'})
        with self.assertRaises(DesignError):value('reactor.nonisothermal',maximum_valid_temperature=290)

    def test_correlation_symmetry_psd_and_forbidden_paths(self):
        for matrix in ([[1,.5,0],[0,1,0],[0,0,1]],[[1,.9,.9],[.9,1,-.9],[.9,-.9,1]],[[1,0],[0,1]]):
            with self.assertRaises(DesignError):value('assessment.risk',latent_correlation=matrix)
        with self.assertRaises(DesignError):value('assessment.risk',distributions={'project_years':dict(distribution='uniform',minimum=1,maximum=3)},latent_correlation=[[1]])

    def test_optimization_missing_paths_and_limits(self):
        with self.assertRaises(DesignError):value('design.multivariable',variables={'missing':[1,2]})
        with self.assertRaises(DesignError):value('design.multivariable',variables={'area':list(range(100)),'total_fouling_resistance_m2_K_W':list(range(100))})
        with self.assertRaises(DesignError):value('design.multivariable',method='design.multivariable')


class RefinementFormulaTests(VerificationCase):
    verification_phase='계산식 확인'
    def test_pure_latent_matching_and_cross_pinch(self):
        def stream(name,kind,t):return dict(name=name,kind=kind,data_source='가정',latent_loads=[dict(temperature=t,heat_duty=1000)])
        v=value('thermal.pinch_segmented',streams=[stream('H','hot',350),stream('C','cold',340)])
        self.close(v['minimum_heating'],0);self.close(v['minimum_cooling'],0);self.close(v['maximum_heat_recovery'],1000)
        v=value('thermal.pinch_segmented',streams=[stream('H','hot',340),stream('C','cold',350)])
        self.close(v['minimum_heating'],1000);self.close(v['minimum_cooling'],1000);self.close(v['maximum_heat_recovery'],0)

    def test_ntu_equal_capacity_hand_solution(self):
        v=value('thermal.exchanger_rating',total_fouling_resistance_m2_K_W=0)
        self.close(v['NTU'],1);self.close(v['effectiveness'],.5);self.close(v['heat_duty'],50000);self.close(v['hot_outlet_temperature'],350);self.close(v['cold_outlet_temperature'],350)
        self.close(v['entropy_generation'],1000*math.log(350/400)+1000*math.log(350/300));self.close(v['energy_residual'],0)
        w=value('thermal.exchanger_rating',arrangement='cocurrent',total_fouling_resistance_m2_K_W=0);self.close(w['effectiveness'],(1-math.exp(-2))/2)

    def test_nonisothermal_adiabatic_first_order_analytic_solution(self):
        v=value('reactor.nonisothermal',activation_energy_J_mol=0,volumetric_heat_transfer_W_m3_K=0)
        c=100*math.exp(-1);self.close(v['outlet_concentration_mol_m3'],c,rel=1e-6);self.close(v['outlet_temperature'],300+10000*(100-c)/4000000,rel=1e-8)
        self.close(v['energy_residual'],0,abs_tol=1e-5)
        b=copy.deepcopy(SAMPLES['reactor.nonisothermal']);b.pop('volume_flow');b.update(reactor_type='batch',reaction_time=10,activation_energy_J_mol=0,volumetric_heat_transfer_W_m3_K=0)
        batch=calculate('reactor.nonisothermal',b)['values'];self.close(batch['outlet_concentration_mol_m3'],c,rel=1e-6);self.close(batch['reaction_heat_released'],.1*10000*(100-c),rel=1e-6)

    def test_cooling_only_exponential_solution_and_refinement(self):
        v=value('reactor.nonisothermal',reaction_enthalpy_J_mol=0,activation_energy_J_mol=0,volumetric_heat_transfer_W_m3_K=400000)
        self.close(v['outlet_temperature'],290+10*math.exp(-1),rel=1e-7)
        tighter=value('reactor.nonisothermal',reaction_enthalpy_J_mol=0,activation_energy_J_mol=0,volumetric_heat_transfer_W_m3_K=400000,relative_tolerance=1e-9)
        self.assertLess(abs(tighter['outlet_temperature']-(290+10*math.exp(-1))),abs(v['outlet_temperature']-(290+10*math.exp(-1))))

    def test_correlated_risk_matches_evaluated_sample_and_mean(self):
        d=copy.deepcopy(SAMPLES['assessment.risk']);d['samples']=20;v=calculate('assessment.risk',d)['values']
        from plantdesign.calculations.refinement import path_value
        b=copy.deepcopy(d['basis'])
        for path,sample in v['input_samples'][0].items():path_value(b,path,sample,True)
        direct=calculate('assessment.process',dict(process_metrics=d['process_metrics'],basis=b,process_source=d['process_source']))['values']
        self.close(v['outcomes'][0]['npv'],direct['npv']);self.close(v['npv_mean'],sum(x['npv'] for x in v['outcomes'])/20)
        self.close(v['annual_CO2e_mean'],sum(x['annual_CO2e'] for x in v['outcomes'])/20)
        self.assertLessEqual(v['npv_p05'],v['npv_p50']);self.assertLessEqual(v['npv_p50'],v['npv_p95'])


class RefinementExtremeTests(VerificationCase):
    verification_phase='극단적인 값 확인'
    def test_workflow_step_boundary_preserves_finite_limit(self):
        from plantdesign.workflow import prepare
        steps=[dict(id='t'+str(i),method='thermal.exchanger_rating',inputs=SAMPLES['thermal.exchanger_rating']) for i in range(128)]
        self.assertEqual(len(prepare(dict(steps=steps))[3]),128)
        with self.assertRaises(DesignError):prepare(dict(steps=steps+[dict(steps[0],id='overflow')]))
    def test_singular_perfect_correlation_and_seed_repeatability(self):
        distributions={key:dict(distribution='uniform',minimum=1,maximum=2) for key in ('feed_price_per_kg.value','steam_price_per_kg.value')}
        a=value('assessment.risk',distributions=distributions,latent_correlation=[[1,1],[1,1]],samples=20)
        b=value('assessment.risk',distributions=distributions,latent_correlation=[[1,1],[1,1]],samples=20)
        self.assertEqual(a,b)
        for sample in a['input_samples']:self.close(sample['feed_price_per_kg.value'],sample['steam_price_per_kg.value'])

    def test_high_ntu_small_ntu_and_fouling_limits(self):
        self.close(value('thermal.exchanger_rating',area=1e20,total_fouling_resistance_m2_K_W=0)['effectiveness'],1)
        v=value('thermal.exchanger_rating',area=1e-10,total_fouling_resistance_m2_K_W=0);self.close(v['heat_duty'],1e-6,rel=1e-10,abs_tol=0)
        self.assertLess(value('thermal.exchanger_rating',total_fouling_resistance_m2_K_W=.01)['heat_duty'],value('thermal.exchanger_rating')['heat_duty'])
        with self.assertRaises(DesignError):value('thermal.exchanger_rating',area=1e308,clean_overall_coefficient=1e308,total_fouling_resistance_m2_K_W=0)

    def test_temperature_validity_and_step_budget_reject_unresolved_reactor(self):
        with self.assertRaises(DesignError):value('reactor.nonisothermal',reaction_enthalpy_J_mol=-1e7,maximum_valid_temperature=300.01,volumetric_heat_transfer_W_m3_K=0,maximum_steps=100)
        with self.assertRaises(DesignError):value('assessment.risk',samples=501)


class RefinementIntegrationTests(AssessmentCase):
    verification_phase='모듈 연결 확인'
    def test_risk_scenarios_preserve_common_draws_and_reuse(self):
        study=self.process();opts={k:copy.deepcopy(SAMPLES['assessment.risk'][k]) for k in ('distributions','latent_correlation','samples','seed','uncertainty_source')};opts['samples']=20
        plan=create_plan(self.manager,study['id'],SAMPLES['assessment.risk']['basis'],opts);first=self.integration.run(plan['plan_id'],{});self.assertEqual(first['status'],'succeeded')
        runs=first['workflow']['runs'];self.assertEqual(runs[0]['result']['values']['input_samples'],runs[1]['result']['values']['input_samples'])
        repeat=self.integration.run(plan['plan_id'],{});self.assertEqual(repeat['summary']['reused_count'],2)
        with self.assertRaises(DesignError):create_plan(self.manager,study['id'],SAMPLES['assessment.risk']['basis'],{**opts,'basis':{}})

    def test_multivariable_constraints_exclude_high_duty_candidate(self):
        v=value('design.multivariable');self.assertEqual(v['evaluated_count'],9);self.assertEqual(v['best']['inputs']['area'],15);self.close(v['best']['inputs']['total_fouling_resistance_m2_K_W'],0)
        v=value('design.multivariable',constraints={'cold_outlet_temperature':{'maximum':340}});self.assertTrue(all(not row['feasible'] or row['objective']<=40000+1e-8 for row in v['evaluations']))


class RefinementRegressionTests(VerificationCase):
    verification_phase='기존 기능 재확인'
    def test_old_sensible_pinch_target_is_preserved(self):
        old=calculate('thermal.pinch',dict(minimum_approach=10,streams=[dict(name='H',inlet_temperature=400,outlet_temperature=300,heat_capacity_flow_W_K=100),dict(name='C',inlet_temperature=300,outlet_temperature=400,heat_capacity_flow_W_K=100)]))['values']
        streams=[dict(name='H',kind='hot',data_source='가정',segments=[dict(inlet_temperature=400,outlet_temperature=300,heat_capacity_flow_W_K=100)]),dict(name='C',kind='cold',data_source='가정',segments=[dict(inlet_temperature=300,outlet_temperature=400,heat_capacity_flow_W_K=100)])]
        new=value('thermal.pinch_segmented',streams=streams)
        for key in ('minimum_heating','minimum_cooling','maximum_heat_recovery'):self.close(new[key],old[key])

    def test_registered_samples_and_input_immutability(self):
        self.assertEqual(len(METHODS),67)
        for slug,d in SAMPLES.items():
            original=copy.deepcopy(d);calculate(slug,d);self.assertEqual(d,original)


class RefinementEndToEndTests(APICase):
    verification_phase='전체 계산 실행'
    def test_http_fixed_process_to_risk_comparison_and_report(self):
        patch_process(self)
        study=self.json('/api/dwsim/studies',dict(case_id=self.case['id'],preset_id='integrated_process'),202)
        import time
        for _ in range(300):
            result=self.json('/api/dwsim/studies/'+study['id'])
            if result['status'] not in ('queued','running'):break
            time.sleep(.01)
        options=self.json('/api/dwsim/assessment-risk');options['samples']=20
        data=self.json('/api/dwsim/studies/'+study['id']+'/risk',dict(basis=SAMPLES['assessment.risk']['basis'],uncertainty_options=options),201)
        self.assertEqual(data['run']['status'],'succeeded');self.assertEqual(self.request('/ui/risk.js')[0],404)
        self.assertEqual(self.request('/api/workflows/'+data['run']['workflow_id']+'/report')[0],200)
