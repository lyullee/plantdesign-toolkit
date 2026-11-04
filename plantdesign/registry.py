import json
from dataclasses import asdict, dataclass
from typing import Callable

from .calculations import balance, costs, hydraulics, storage, thermal
from .calculations import design_support2, economics2, equipment2, phase2, separation2, solids2
from .calculations import advanced, assessment
from .calculations import refinement
from .errors import DesignError, NotFound
from .inputs import Inputs
from .units import convert
from . import VERIFICATION_STATUS, __version__

METHOD_VERSION = __version__


def unit_conversion(data):
    """Model: 단위변환 (units.convert).
    
    Operating scope: 같은 차원의 단위변환; 게이지압은 기준 대기압 필요
    Equations / numerical basis: SI 선형·온도 오프셋 변환
    Required inputs: value, source_unit, target_unit.
    Optional inputs: atmospheric_pressure.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    value = r.number("value")
    source = r.text("source_unit")
    target = r.text("target_unit")
    atmosphere = r.raw("atmospheric_pressure") if r.has("atmospheric_pressure") else None
    result = convert(value, source, target, atmosphere)
    return r.result({"converted_value": result}, {"converted_value": target})


@dataclass(frozen=True)
class Method:
    slug: str
    name: str
    module_ids: tuple
    handler: Callable
    required_inputs: tuple
    optional_inputs: tuple
    scope: str
    equations: tuple
    version: str = METHOD_VERSION
    verification_status: str = VERIFICATION_STATUS
    supplemental_references: tuple = ()

    def metadata(self):
        result = asdict(self)
        result.pop("handler")
        return result


METHODS = {}


def _register(slug, name, ids, handler, required, optional, scope, equations, references=()):
    METHODS[slug] = Method(slug, name, tuple(ids.split()), handler, tuple(required.split()), tuple(optional.split()), scope, tuple(equations), supplemental_references=tuple(references))


_register("units.convert", "단위변환", "F02", unit_conversion,
          "value source_unit target_unit", "atmospheric_pressure", "같은 차원의 단위변환; 게이지압은 기준 대기압 필요", ["SI 선형·온도 오프셋 변환"])
_register("balance.mix", "질량기준 혼합", "P01", balance.mix, "streams", "",
          "비반응 정상 혼합; streams=[{name,mass_flow,composition}]", ["성분별 질량 보존"])
_register("balance.split", "질량기준 분할", "P01", balance.split, "stream splits", "",
          "splits=[{name,fraction}]; 성분 선택성이 없는 분할", ["분할비 합=1"])
_register("balance.reaction", "전환율 기준 단일 반응", "P01", balance.reaction,
          "component_molar_flows stoichiometry molecular_weights key_reactant conversion", "",
          "반응물 계수 음수·생성물 양수; 분자량 기준 질량수지 검사", ["n_out=n_in+nu*extent"])
_register("thermal.duty", "현열·잠열 부하", "P02", thermal.duty,
          "mass_flow heat_capacity inlet_temperature outlet_temperature", "latent_heat phase_change_fraction additional_heat_duty",
          "제공된 평균 비열·잠열 기반; 양의 부하는 열 투입", ["Q=m*Cp*(Tout-Tin)+m*latent*fraction+additional"])
_register('thermal.circulation', '폐회로 순환계 열수지', 'P02 P04', thermal.circulation,
          'mass_flow heat_capacity return_temperature heated_temperature pump_shaft_power hot_water_mass_flow hot_water_heat_capacity hot_water_inlet_temperature cooling_water_heat_capacity cooling_water_inlet_temperature cooling_water_outlet_temperature steam_condensing_temperature assumption_source',
          'pump_electric_power', '일정 물성 액체 폐회로, 축동력 전량 소산·모터손실 외기 방출의 등가 모델',
          ['Qcool=Qheat+Pshaft', 'Tcool_in=Theated+Pshaft/(m*Cp)', 'Qheat+Pelectric=Qcool+Qmotor'])
_register("hydraulics.pipe", "배관 압력손실", "E01", hydraulics.pipe,
          "density viscosity internal_diameter length", "volume_flow mass_flow roughness minor_loss_coefficient fittings max_velocity max_pressure_drop",
          "volume_flow/mass_flow 중 하나 필수; 정상 단상 비압축성 Newtonian 유체; 천이영역 제외", ["Darcy-Weisbach", "Colebrook", "laminar f=64/Re"])
_register("pump.size", "펌프 양정·동력", "E02", hydraulics.pump,
          "volume_flow density source_pressure destination_pressure pump_efficiency",
          "elevation_difference pressure_losses motor_efficiency head_margin_fraction suction_absolute_pressure vapor_pressure suction_velocity npsh_required npsh_margin",
          "지정 효율의 예비 선정; NPSH는 흡입 플랜지 정압 기준", ["H=deltaP/(rho*g)+deltaZ+loss/(rho*g)", "P=rho*g*Q*H/efficiency"])
_register("tank.size", "수직 원통 탱크 용량", "E05", storage.tank, "working_fraction",
          "required_liquid_volume volume_flow storage_time dead_volume tank_count height_to_diameter_ratio",
          "직접 요구체적 또는 유량*저장시간 입력; 원통부 용량", ["Vgross=(Vliquid+Vdead)/working_fraction", "V=pi*D^2*H/4"])
_register("thermal.exchanger", "열교환기 LMTD 기본설계", "E07", thermal.exchanger,
          "heat_duty hot_inlet_temperature hot_outlet_temperature cold_inlet_temperature cold_outlet_temperature overall_coefficient",
          "flow_arrangement correction_factor area_margin_fraction installed_area",
          "지정 열부하·온도·유효 U 사용; 단상 기본설계", ["Q=U*A*F*LMTD"])
_register("utilities.demand", "유틸리티 소요량", "P04", thermal.utilities, "annual_operating_hours",
          "heating_duty cooling_duty electric_power steam_specific_energy cooling_water_heat_capacity cooling_water_temperature_rise",
          "가열부하가 있으면 스팀 엔탈피 차이, 냉각부하가 있으면 냉각수 비열·온도상승 필수", ["steam=Q/delta_h", "cooling_water=Q/(Cp*deltaT)"])
_register("cost.equipment", "장치 구매비·보정", "C01", costs.equipment,
          "capacity_dimension capacity reference_capacity base_cost scaling_exponent base_currency basis_date target_date basis_note",
          "target_currency material_factor pressure_factor location_factor quantity base_index target_index exchange_rate minimum_capacity maximum_capacity allow_extrapolation",
          "사용자 제공 기준비용·지수; 통화 변경은 환율 필수, 날짜 변경은 비용지수 필수", ["C=Cref*(S/Sref)^n*material*pressure*location*(I/Iref)*fx"])
_register("cost.capex", "설치비·총투자비", "C02", costs.capex,
          "currency basis_date purchased_equipment installation_factor", "indirect_fraction contingency_fraction offsite_cost working_capital land_cost",
          "설치계수에 구매비 포함; 간접비·OSBL·예비비 별도 집계", ["TCI=fixed_capital+working_capital+land"])
_register("cost.opex", "운영비·단위 제조원가", "C03", costs.opex,
          "currency basis_date annual_production production_unit items", "",
          "items=[{name,category,annual_quantity,quantity_unit,unit_price,currency?}]", ["annual_cost=sum(quantity*unit_price)"])


_register("phase.flash", "지정 K값 기액 플래시", "P03", phase2.flash,
          "feed_molar_flow temperature pressure composition k_values coefficient_source", "",
          "Rachford-Rice·2상/단일상 판정; K≈1에서는 기화율 미결정 반환", ["sum(z_i*(K_i-1)/(1+beta*(K_i-1)))=0"],
          ["https://idaes-pse.readthedocs.io/_/downloads/en/1.7.0/pdf/"])
_register("batch.capacity", "배치 사이클·생산능력", "P06", phase2.batch,
          "batch_product_mass annual_operating_hours steps", "availability parallel_vessels target_annual_mass",
          "독립 병렬 용기·순차 레시피·완성 배치 기준", ["cycle=sum(step times)", "annual=mass_per_batch*floor(available_time/cycle)*vessels"])
_register("gas.compressor", "이상기체 다단 압축기", "E03", equipment2.compressor,
          "mass_flow inlet_temperature inlet_pressure outlet_pressure heat_capacity heat_capacity_ratio isentropic_efficiency",
          "motor_efficiency stages perfect_intercooling maximum_outlet_temperature",
          "일정 cp·gamma, 동일 단별 압력비, 완전 중간냉각 선택", ["dT=T*((P2/P1)^((gamma-1)/gamma)-1)/eta", "P=m*cp*dT"],
          ["https://www.grc.nasa.gov/www/k-12/airplane/compth.html"])
_register("gas.blower", "저압 송풍기", "E03", equipment2.blower,
          "volume_flow inlet_pressure pressure_rise efficiency", "", "ΔP/P<=0.1, 입구 실제 체적유량", ["P=Q*dP/eta"])
_register("valve.liquid", "비초크 액체 조절밸브", "E04", equipment2.liquid_valve,
          "volume_flow density inlet_pressure outlet_pressure vapor_pressure critical_pressure liquid_recovery_factor", "selected_kv",
          "난류·비초크·Fp=1; FL 제공, 플래싱/초크는 거부", ["Kv=Q_m3h*sqrt(SG/dP_bar)", "FF=0.96-0.28*sqrt(Pv/Pc)", "dP_limit=FL^2*(P1-FF*Pv)"],
          ["https://www.emerson.com/is/content/emerson/en/final-control/pressure-management/jt-valves/documents/guide-control-valve-sourcebook-oil-gas-fisher-en-135836.pdf"])
_register("thermal.phase_change", "응축기·리보일러·증발기", "E08", phase2.phase_change,
          "mode latent_heat saturation_temperature utility_inlet_temperature utility_outlet_temperature overall_coefficient",
          "mass_flow molar_flow molecular_weight phase_change_fraction correction_factor area_margin_fraction additional_heat_duty utility_specific_energy",
          "mass_flow 또는 molar_flow+molecular_weight; 상변화측 등온", ["Q=m*latent*fraction+sensible", "A=Q/(U*F*LMTD)"])
_register("mixing.power", "교반 동력·토크", "E10", equipment2.mixer,
          "density viscosity rotation_frequency impeller_diameter tank_diameter regime coefficient_source",
          "drive_efficiency power_number laminar_constant", "단일 임펠러, Re<=10 또는 Re>=10000; 제공된 계수", ["Re=rho*N*D^2/mu", "P=Np*rho*N^3*D^5"])
_register("distillation.binary", "이성분 증류 단수·환류비", "E12", separation2.binary_distillation,
          "feed_molar_flow feed_light_fraction distillate_light_fraction bottoms_light_fraction relative_volatility reflux_ratio equilibrium_source", "",
          "이상계·일정 상대휘발도·포화액 feed(q=1), McCabe-Thiele 단수", ["Fenske Nmin", "McCabe-Thiele equilibrium and operating lines"])
_register("column.hydraulics", "트레이·충전탑 예비 수력학", "E13", separation2.column,
          "kind gas_volume_flow gas_density liquid_density capacity_factor fraction_of_flooding coefficient_source",
          "actual_trays tray_spacing pressure_drop_per_tray packed_height pressure_drop_per_height additional_height",
          "제공된 용량계수·압력손실 성능자료; 상세 내부구조 검토는 별도", ["u_flood=C*sqrt((rhoL-rhoV)/rhoV)", "A=Q/u_design"])
_register("separation.stages", "흡수·스트리핑·추출 평형단", "E14", separation2.equilibrium_stages,
          "mode feed_carrier_flow solvent_carrier_flow equilibrium_slope equilibrium_stages inlet_solute_fraction equilibrium_source", "",
          "Kremser, 선형 평형·신선 상대상·희석 용질<=0.1", ["remaining=(A-1)/(A^(N+1)-1); at A=1: 1/(N+1)"])
_register("separation.packed_height", "HTU/NTU 충전높이", "E14", separation2.packed_height,
          "inlet_solute_fraction outlet_solute_fraction htu coefficient_source", "equilibrium_fraction_at_inlet equilibrium_fraction_at_outlet",
          "선형 구동력 변화·제공된 총괄 HTU", ["NTU=(y_in-y_out)/log_mean_driving_force", "Z=HTU*NTU"])
_register("solids.handling", "분체 저장·벨트 이송", "E16", solids2.handling,
          "mass_flow bulk_density storage_time working_fraction belt_speed belt_loading_area conveyor_length effective_resistance drive_efficiency coefficient_source",
          "conveyor_lift no_load_power", "벌크용량·수평/상향 벨트 예비 용량·동력", ["V=m*t/(rho_bulk*fill)", "P=m*g*(lift+resistance*length)"])
_register("solids.screen", "분급 회수율·물질수지", "E16", solids2.screen,
          "feed_mass_flow feed_fines_fraction fines_recovery_to_undersize coarse_recovery_to_oversize", "",
          "미립/조립 2성분군, 제공된 회수율", ["undersize=m*(fine*fine_recovery+(1-fine)*(1-coarse_recovery))"])
_register("solids.grind", "Bond 분쇄 동력", "E16", solids2.grind,
          "mass_flow feed_p80 product_p80 bond_work_index coefficient_source", "drive_efficiency",
          "시험 일지수와 80% 통과입도, 원식 입도 um", ["W=10*Wi*(1/sqrt(P80_um)-1/sqrt(F80_um))"])
_register("solids.settling", "Stokes 침강·면적", "E17", solids2.settling,
          "particle_diameter particle_density fluid_density viscosity volume_flow", "area_margin_fraction",
          "희석 구형 입자 Re_p<=0.1", ["v=(rhoP-rhoF)*g*d^2/(18*mu)", "A=Q/v"])
_register("solids.centrifuge", "Sigma 원심분리 용량", "E17", solids2.centrifuge,
          "particle_diameter particle_density fluid_density viscosity volume_flow equivalent_sigma_area sigma_efficiency coefficient_source", "",
          "제공된 등가 Sigma 면적·효율, Stokes 입자", ["Q_capacity=v_gravity*Sigma*efficiency"])
_register("solids.filter", "정압 케이크 여과", "E17", solids2.filtration,
          "mode viscosity specific_cake_resistance solids_per_filtrate_volume filtrate_volume pressure_difference medium_resistance coefficient_source",
          "filtration_time filtration_area", "비압축성 케이크, 초기 케이크 0; 면적 또는 시간 산정", ["t=mu*alpha*c*V^2/(2*A^2*dP)+mu*Rm*V/(A*dP)"])
_register("solids.cyclone", "Lapple 사이클론 예비 성능", "E17", solids2.cyclone,
          "gas_volume_flow inlet_width inlet_height gas_viscosity gas_density particle_density effective_turns pressure_loss_coefficient coefficient_source",
          "particle_diameter", "제공된 유효 회전수·손실계수, 단일 입경 효율", ["d50=sqrt(9*mu*b/(2*pi*Ne*uin*(rhoP-rhoG)))", "eta=d^2/(d^2+d50^2)"])
_register("solids.dryer", "건조기 수지·열부하·면적", "E18", solids2.dryer,
          "wet_feed_mass_flow inlet_moisture_fraction outlet_moisture_fraction latent_heat inlet_humidity_ratio outlet_humidity_ratio",
          "heat_loss_fraction additional_sensible_heat drying_flux coefficient_source", "습량기준 수분·수분수지 공기량; 제공 건조속도로 면적 산정", ["dry_solid=mfeed*(1-Xin)", "Q=evaporation*latent/(1-loss)"])
_register("economics.project", "현금흐름·NPV·IRR·회수기간", "C04", economics2.project,
          "currency project_years initial_capital annual_revenue annual_operating_cost discount_rate",
          "working_capital depreciable_capital depreciation_residual depreciation_years salvage_value tax_rate loan_principal loan_interest_rate loan_years",
          "연말 현금흐름·정액 감가상각·제공 세율·균등 원리금; 비전형 현금흐름 IRR 미선택", ["NPV=sum(CF_t/(1+r)^t)", "after-tax annual project/equity cash flows"])
_register("economics.sensitivity", "시나리오·민감도·손익분기", "C05", economics2.sensitivity,
          "base_inputs variations", "solve_break_even_revenue", "OAT 절대 시나리오, project NPV 기준 비교; 확률분석 별도", ["delta_NPV=NPV_scenario-NPV_base", "break-even: project NPV(revenue)=0"])
_register("materials.select", "재질·균일 부식 검토", "S01", design_support2.materials,
          "fluid_name temperature concentration design_life corrosion_allowance candidates", "",
          "제공된 매질·온도·농도·부식률 데이터 범위 내 선별", ["required_corrosion_allowance=corrosion_rate*design_life"])
_register("controls.review", "계기·제어루프·알람·인터록 초안", "S02", design_support2.controls,
          "equipment_tags loops", "", "제공된 태그·범위·설정값·동작의 일관성 검토, 독립 단순 루프", ["range, alarm/trip ordering, tag consistency"])


_register('thermal.pinch','핀치·복합곡선·최소 유틸리티','P05',advanced.pinch,'minimum_approach streams','','일정 CP 현열 스트림 열 캐스케이드',['shift ±DTmin/2; QHmin=-min(cascade)'])
_register('process.routes','공정경로·입지 대안·Pareto 비교','P07 S06',advanced.routes,'weights alternatives','','지정 대안·제약·정규화 가중 점수',['constraint screening; min-max score; Pareto'])
_register('vessel.preliminary','내압 용기 동체·헤드·중량 예비 계산','E06',advanced.vessel,'design_pressure_difference inside_diameter straight_length allowable_stress joint_efficiency corrosion_allowance minimum_fabrication_thickness material_density code_basis code_edition stress_source','','원통·2:1 타원 헤드; 코드 인증 아님',['t=PD/(2(SE-0.6P)); t_head=PD/(2SE-0.2P)'])
_register('reactor.ideal','등온 CSTR·PFR·배치 반응기','E09 P02',advanced.reactor,'reactor_type inlet_concentration_mol_m3 rate_constant_SI reaction_order conversion kinetics_source','reaction_enthalpy_J_mol volume_flow charge_volume','일정 밀도·단일 power-law 반응',['V_CSTR=FA0 X/rA; V_PFR=FA0 integral(dX/rA)'])
_register('separator.gravity','기액·액액 중력 분리조','E11',advanced.separator,'mode continuous_volume_flow light_density heavy_density residence_time working_fraction','souders_brown_coefficient liquid_volume_flow droplet_diameter continuous_viscosity','지정 액적/계수·비포밍 예비 설계',['u=K sqrt((rhoL-rhoV)/rhoV); Stokes; V=Q t'])
_register('separation.adsorption','흡착 작업용량·베드','E15',advanced.adsorption,'solute_mass_flow adsorption_time langmuir_capacity_kg_kg langmuir_affinity_m3_kg feed_concentration_kg_m3 regeneration_concentration_kg_m3 bed_utilization bulk_density performance_source','','단일 성분 Langmuir·지정 이용률',['q=qmax bC/(1+bC); M=load/(delta_q utilization)'])
_register('separation.membrane','막분리 투과량·면적·물질수지','E15',advanced.membrane,'feed_volume_flow water_recovery solute_rejection feed_concentration_kg_m3 hydraulic_permeability_m_Pa_s pressure_difference osmotic_pressure_difference performance_source','','지정 투과도·배제율 일정',['J=Lp(deltaP-deltaPi); A=Qp/J'])
_register('separation.ion_exchange','이온교환 수지·재생량','E15',advanced.ion_exchange,'volume_flow ionic_load_eq_m3 service_time resin_capacity_eq_m3 capacity_utilization regenerant_kg_per_eq performance_source','','지정 등가 작업용량',['V=Q C t/(capacity utilization)'])
_register('separation.crystallization','결정화·침전 평형 수지','E19',advanced.crystallization,'feed_mass_flow feed_solute_fraction solubility_kg_per_kg_solvent solubility_source','solvent_evaporated_fraction','무수 결정·용매 증발·평형 용해도',['crystals=solute_in-solubility*remaining_solvent'])
_register('design.optimize','제약조건 단일변수 설계 탐색','C06',advanced.optimize,'method base_inputs variable objective direction lower upper grid_points','constraints','2~200점 유계 격자 탐색; 연속 최적성 보장 없음',['feasible grid argmin/argmax'])
_register('economics.uncertainty','경제성 Monte Carlo 불확실성','C05',advanced.uncertainty,'base_inputs samples seed distributions','','독립 일양·삼각 분포, 2000회 이하',['sample NPV; empirical quantiles'])
_register('safety.hazop_fmea','HAZOP·FMEA·조치 검토 기록','S03',advanced.hazards,'node_tags reviews','','사용자 위험 기록·담당·종결 근거; 자동 안전 승인 아님',['RPN=S*O*D'])
_register('safety.relief','단상 방출 오리피스 예비 면적','S04',advanced.relief,'fluid_model relief_mass_flow relieving_absolute_pressure back_absolute_pressure discharge_coefficient combined_correction scenario code_basis code_edition coefficient_source','density heat_capacity_ratio molar_mass temperature compressibility_factor','기체/비압축성 액체; 인증 용량·규격 적합 판정 아님',['A=mass_flow/mass_flux'])
_register('environment.inventory','온실가스·폐수·폐기물·용수 부하','S05',assessment.environment,'annual_operating_hours boundary inventory_source streams activities water_withdrawal_flow water_consumption_fraction','','명시 경계·출처별 활동량; 전과정 LCA·허가 판정 별도',['emission=activity*factor; waste=stream*disposition'])
_register('layout.review','2D 배치·이격·배관거리 검토','S06',advanced.layout,'equipment connections','','제공 설치 경계·이격 근거; 3D·법규 자동 판단 아님',['clearance=distance-r1-r2'])
_register('properties.interpolate','온도별 사용자 물성 보간','F03',advanced.property_curve,'temperature property_unit source points','','구간 선형 보간·범위 외 거부',['piecewise linear interpolation'])
_register('pump.operating_point','제조사 곡선·시스템 운전점','E02',advanced.pump_curve,'static_head system_resistance_s2_m5 density pump_efficiency curve_source curve','','단조 Q-H 곡선 구간 보간·범위 내 교점',['Hpump(Q)=Hstatic+K Q^2'])
_register('utilities.inventory','전력·스팀·질소·공기 등 집계','P04',advanced.utility_inventory,'annual_operating_hours consumers','','유틸리티·차원별 소요량 합산',['annual=rate*operating_time'])
_register('hydraulics.economic','경제 관경 대안 비교','E01 C03',advanced.economic_pipe,'hydraulic_inputs currency pump_efficiency electricity_price_per_kWh annual_operating_hours annual_capital_charge_fraction cost_source candidates','','동일 유량 후보 설치비+압손 전력비',['annual_cost=capital*charge+Q deltaP/eff*hours*price'])
_register('assessment.process','공정 연계 경제성·환경성 종합 평가','C01 C02 C03 C04 C05 S05 P07',assessment.process,'process_metrics basis process_source','','명시 견적·단가·처분·배출계수·경계; 가정 예비 평가',['process -> utilities -> CAPEX/OPEX/revenue -> NPV/IRR + inventory'])
_register('balance.recycle','전환·회수·퍼지 재순환 수지','P01',advanced.recycle,'fresh_reactant_flow single_pass_conversion unreacted_recovery purge_fraction','','단일 반응물 선형 정상 재순환 고정점',['Freactor=Ffresh/(1-(1-X)*recovery*(1-purge))'])
_register('environment.treatment','대기·폐수·폐기물 처리단계 부하 비교','S05',assessment.treatment,'annual_operating_hours inlet_pollutant_mass_flows performance_source stages','','제공 물질별 제거율·직렬 처리 단계; 제거=소멸 아님',['outlet=inlet*product(1-removal_fraction)'])
_register('environment.receiving_water','방류 수질·열오염 완전혼합 수지','S05',assessment.receiving_water,'receiving_volume_flow effluent_volume_flow receiving_temperature effluent_temperature density heat_capacity mixing_basis receiving_concentrations_kg_m3 effluent_concentrations_kg_m3','','단순 완전혼합·열부하; 방류 허가 모델 아님',['Cmix=sum(Q*C)/sum(Q); heat=Q*rho*Cp*dT'])
_register('environment.noise','복수 음원 예비 소음 합산','S05',assessment.noise,'acoustic_basis sources','','독립 점음원 자유음장·지정 감쇠; 법적 적합 판정 별도',['Lp=Lw+10log(Qdirectivity/(4pi*r^2)); total=10log(sum(10^(Lp/10)))'])
_register('environment.impacts','인벤토리 영향범주 특성화','S05',assessment.impacts,'inventory characterization_source characterization_factors','','사용자 방법/연도별 특성화계수·범주별 합산; LCA 인증 아님',['impact_category=sum(inventory*characterization_factor)'])
_register('thermal.pinch_segmented','잠열·구간 CP 핀치 분석','P05',refinement.segmented_pinch,'minimum_approach streams','','구간별 CP·등온 잠열 이벤트 캐스케이드; 열교환망 상세 합성 별도',['temperature shift; latent jumps + sensible cascade'])
_register('thermal.exchanger_rating','오염저항·ε-NTU 출구온도 성능평가','E07',refinement.exchanger_rating,'arrangement hot_inlet_temperature cold_inlet_temperature hot_mass_flow cold_mass_flow hot_heat_capacity cold_heat_capacity clean_overall_coefficient total_fouling_resistance_m2_K_W area coefficient_source','','향류/병류 일정 CP 두 유체; 출구 온도·부하·엔트로피',['1/Udirty=1/Uclean+Rf; Q=epsilon*Cmin*(Th-Tc)'])
_register('reactor.nonisothermal','비등온 PFR·배치 반응·냉각 연성','E09 P02',refinement.nonisothermal,'reactor_type inlet_concentration_mol_m3 inlet_temperature reference_temperature reference_rate_constant_SI activation_energy_J_mol reaction_order reaction_enthalpy_J_mol volumetric_heat_capacity_J_m3_K volumetric_heat_transfer_W_m3_K coolant_temperature kinetics_and_heat_transfer_source minimum_valid_temperature maximum_valid_temperature active_volume','volume_flow reaction_time relative_tolerance maximum_steps','단일 power-law·Arrhenius·일정 밀도/CP·적응 RK4; 강성 다중반응 제외',['dC/dt=-k(T) C^n; rhoCp*dT/dt=-deltaH*r-UAvol*(T-Tc)'])
_register('design.multivariable','다변수 제약 조합 탐색','C06',refinement.multivariable,'method base_inputs variables objective direction','constraints','1~4변수·2500개 유한 조합 내 최선; 연속 전역 최적성 보장 없음',['feasible Cartesian grid argmin/argmax'])
_register('assessment.risk','상관 단가·배출계수 경제환경 불확실성','C05 S05',refinement.correlated_risk,'process_metrics basis process_source distributions latent_correlation samples seed uncertainty_source','','고정 공정량·Gaussian copula·일양/삼각 분포; 20~500표본',['PSD Cholesky; inverse marginal CDF; coupled NPV/CO2e quantiles'])


def get_method(slug):
    if slug not in METHODS:
        raise NotFound(f"구현되지 않은 계산 방법입니다: {slug}")
    return METHODS[slug]


def calculate(slug, inputs):
    method = get_method(slug)
    try:
        result = method.handler(inputs)
        json.dumps(result, ensure_ascii=False, allow_nan=False)
    except (ArithmeticError, ValueError) as exc:
        raise DesignError("계산이 수치 범위를 벗어났습니다. 입력값과 단위를 확인하세요.", code="numeric_range_error", details={"reason": str(exc)}) from exc
    result["method"] = method.metadata()
    return result
