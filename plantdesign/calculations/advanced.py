"""Source-catalog extensions. Explicit engineering inputs; no expression eval or hidden data."""
import math
import random

from ..errors import DesignError
from ..inputs import Inputs
from ..numeric import product, positive_exp
from ..units import finite_number


def rows(r, key, maximum=500):
    values=r.array(key)
    if len(values)>maximum or any(not isinstance(v,dict) for v in values):
        raise DesignError(key+': 제한 이내의 객체 배열이 필요합니다.')
    return values


def unique(names):
    try:
        duplicate=len(set(names))!=len(names)
    except TypeError:raise DesignError('식별자는 단순 문자열/숫자여야 합니다.') from None
    if duplicate:raise DesignError('식별자/이름이 중복되었습니다.')


def pinch(data):
    """Model: 핀치·복합곡선·최소 유틸리티 (thermal.pinch).
    
    Operating scope: 일정 CP 현열 스트림 열 캐스케이드
    Equations / numerical basis: shift ±DTmin/2; QHmin=-min(cascade)
    Required inputs: minimum_approach, streams.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);dt=r.q('minimum_approach','temperature_difference',positive=True)
    streams=[]
    for raw in rows(r,'streams',100):
        s=Inputs(raw);name=s.text('name');a=s.q('inlet_temperature','temperature',positive=True);b=s.q('outlet_temperature','temperature',positive=True)
        cp=s.number('heat_capacity_flow_W_K',positive=True);s.finish()
        if a==b:raise DesignError('등온 잠열 스트림은 별도 온도 구간 모델이 필요합니다.')
        hot=a>b;shift=-dt/2 if hot else dt/2
        streams.append(dict(name=name,hot=hot,high=max(a,b)+shift,low=min(a,b)+shift,cp=cp,duty=product(cp,abs(a-b))))
    unique([s['name'] for s in streams]);levels=sorted({v for s in streams for v in (s['high'],s['low'])},reverse=True)
    cascade=0;minimum=0;intervals=[]
    for high,low in zip(levels,levels[1:]):
        middle=(high+low)/2
        hot=sum(s['cp'] for s in streams if s['hot'] and s['low']<middle<s['high'])
        cold=sum(s['cp'] for s in streams if not s['hot'] and s['low']<middle<s['high'])
        dh=product(high-low,hot-cold);cascade+=dh;minimum=min(minimum,cascade)
        intervals.append(dict(high_K=high,low_K=low,hot_CP_W_K=hot,cold_CP_W_K=cold,net_heat_W=dh,raw_cascade_W=cascade))
    heating=-minimum;cooling=cascade+heating
    curve=[dict(shifted_temperature_K=levels[0],heat_W=heating)]
    for i in intervals:
        i['adjusted_cascade_W']=i['raw_cascade_W']+heating;curve.append(dict(shifted_temperature_K=i['low_K'],heat_W=i['adjusted_cascade_W']))
    hot_total=sum(s['duty'] for s in streams if s['hot']);cold_total=sum(s['duty'] for s in streams if not s['hot'])
    pinches=[dict(hot_K=c['shifted_temperature_K']+dt/2,cold_K=c['shifted_temperature_K']-dt/2) for c in curve if abs(c['heat_W'])<max(1,hot_total,cold_total)*1e-10]
    def composite(hot):
        temperatures=sorted({v for s in streams if s['hot']==hot for v in (s['low'],s['high'])});q=0;points=[]
        for j,t in enumerate(temperatures):
            if j:
                prev=temperatures[j-1];cp=sum(s['cp'] for s in streams if s['hot']==hot and s['low']<(t+prev)/2<s['high']);q+=product(cp,t-prev)
            points.append(dict(shifted_temperature_K=t,heat_W=q))
        return points
    return r.result(dict(minimum_heating=heating,minimum_cooling=cooling,maximum_heat_recovery=hot_total-cooling,
                         intervals=intervals,pinch_temperatures=pinches,grand_composite_curve=curve,hot_composite=composite(True),cold_composite=composite(False)),
                    dict(minimum_heating='W',minimum_cooling='W',maximum_heat_recovery='W'),assumptions=['정상상태 일정 열용량 유량; 등온 잠열 제외','온도 시프트 ±ΔTmin/2, 열 캐스케이드; 열교환망 배치 최적화는 별도'])


def reactor(data):
    """Model: 등온 CSTR·PFR·배치 반응기 (reactor.ideal).
    
    Operating scope: 일정 밀도·단일 power-law 반응
    Equations / numerical basis: V_CSTR=FA0 X/rA; V_PFR=FA0 integral(dX/rA)
    Required inputs: reactor_type, inlet_concentration_mol_m3, rate_constant_SI, reaction_order, conversion, kinetics_source.
    Optional inputs: reaction_enthalpy_J_mol, volume_flow, charge_volume.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);kind=r.choice('reactor_type',('CSTR','PFR','batch'));c=r.number('inlet_concentration_mol_m3',positive=True)
    k=r.number('rate_constant_SI',positive=True);order=r.number('reaction_order',nonnegative=True);x=r.fraction('conversion',allow_zero=False)
    source=r.text('kinetics_source');dh=r.number('reaction_enthalpy_J_mol',0)
    if x>=1 or order>3:raise DesignError('전환율 < 1, 반응차수 0~3 범위가 필요합니다.')
    integral=-math.log1p(-x) if abs(order-1)<1e-12 else -math.expm1((1-order)*math.log1p(-x))/(1-order)
    concentration_factor=positive_exp((1-order)*math.log(c))
    time=product(concentration_factor,integral,denominators=(k,))
    values=dict(exit_concentration_mol_m3=c*(1-x),reaction_time=time,kinetics_source=source)
    units=dict(exit_concentration_mol_m3='mol/m3',reaction_time='s')
    if kind!='batch':
        flow=r.q('volume_flow','volume_flow',positive=True)
        volume=product(flow,concentration_factor,x,denominators=(k,positive_exp(order*math.log1p(-x)))) if kind=='CSTR' else product(flow,time)
        values.update(active_volume=volume,residence_time=volume/flow,heat_duty=product(flow,c,x,dh));units.update(active_volume='m3',residence_time='s',heat_duty='W')
    else:
        charge=r.q('charge_volume','volume',positive=True);values.update(active_volume=charge,reaction_heat=product(charge,c,x,dh));units.update(active_volume='m3',reaction_heat='J')
    return r.result(values,units,assumptions=['등온·일정 밀도·단일 비가역 power-law 반응 -rA=k CA^n','k 단위=(mol/m3)^(1-n)/s; 사용자 속도식 자료의 온도에서만 유효','활성 부피, 공간여유·전열·촉매·폭주 검토 별도; 양의 열부하는 흡열'])


def separator(data):
    """Model: 기액·액액 중력 분리조 (separator.gravity).
    
    Operating scope: 지정 액적/계수·비포밍 예비 설계
    Equations / numerical basis: u=K sqrt((rhoL-rhoV)/rhoV); Stokes; V=Q t
    Required inputs: mode, continuous_volume_flow, light_density, heavy_density, residence_time, working_fraction.
    Optional inputs: souders_brown_coefficient, liquid_volume_flow, droplet_diameter, continuous_viscosity.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);mode=r.choice('mode',('vapor_liquid','liquid_liquid'));q=r.q('continuous_volume_flow','volume_flow',positive=True)
    light=r.q('light_density','density',positive=True);heavy=r.q('heavy_density','density',positive=True)
    hold=r.q('residence_time','time',positive=True);fill=r.fraction('working_fraction',allow_zero=False)
    if heavy<=light:raise DesignError('고밀도 상의 밀도가 더 커야 합니다.')
    if mode=='vapor_liquid':
        coefficient=r.q('souders_brown_coefficient','velocity',positive=True);velocity=product(coefficient,math.sqrt((heavy-light)/light))
        liquid=r.q('liquid_volume_flow','volume_flow',nonnegative=True);area=q/velocity;working=product(liquid,hold)
    else:
        size=r.q('droplet_diameter','length',positive=True);mu=r.q('continuous_viscosity','viscosity',positive=True)
        velocity=product(9.80665,heavy-light,size,size,denominators=(18,mu));re=product(heavy,velocity,size,denominators=(mu,))
        if re>.1:raise DesignError('Stokes 액액 분리 범위 Re<=0.1을 벗어났습니다.')
        area=q/velocity;working=product(q,hold)
    total=working/fill;diameter=math.sqrt(4*area/math.pi)
    return r.result(dict(allowable_velocity=velocity,cross_section_area=area,minimum_diameter=diameter,working_volume=working,total_volume=total),
        dict(allowable_velocity='m/s',cross_section_area='m2',minimum_diameter='m',working_volume='m3',total_volume='m3'),assumptions=['비포밍 중력 분리 예비 크기; 지정 액적/계수·체류시간','직경과 체류 용량 제약을 각각 만족하는 실제 형상은 별도 설계'])


def adsorption(data):
    """Model: 흡착 작업용량·베드 (separation.adsorption).
    
    Operating scope: 단일 성분 Langmuir·지정 이용률
    Equations / numerical basis: q=qmax bC/(1+bC); M=load/(delta_q utilization)
    Required inputs: solute_mass_flow, adsorption_time, langmuir_capacity_kg_kg, langmuir_affinity_m3_kg, feed_concentration_kg_m3, regeneration_concentration_kg_m3, bed_utilization, bulk_density, performance_source.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);flow=r.q('solute_mass_flow','mass_flow',positive=True);cycle=r.q('adsorption_time','time',positive=True)
    qmax=r.number('langmuir_capacity_kg_kg',positive=True);b=r.number('langmuir_affinity_m3_kg',positive=True)
    cin=r.number('feed_concentration_kg_m3',positive=True);regen=r.number('regeneration_concentration_kg_m3',nonnegative=True)
    utilization=r.fraction('bed_utilization',allow_zero=False);density=r.q('bulk_density','density',positive=True);source=r.text('performance_source')
    if regen>=cin:raise DesignError('재생 후 농도는 공급 농도보다 작아야 합니다.')
    loading=lambda c:product(qmax,b,c,denominators=(1+b*c,))
    capacity=loading(cin)-loading(regen);mass=product(flow,cycle,denominators=(capacity,utilization))
    return r.result(dict(working_capacity=capacity,adsorbent_mass=mass,bed_volume=mass/density,performance_source=source),dict(working_capacity='kg/kg',adsorbent_mass='kg',bed_volume='m3'),assumptions=['Langmuir 평형 작업용량·지정 베드 이용률','단일 용질; 파과곡선·경쟁흡착·재생 열부하 별도'])


def membrane(data):
    """Model: 막분리 투과량·면적·물질수지 (separation.membrane).
    
    Operating scope: 지정 투과도·배제율 일정
    Equations / numerical basis: J=Lp(deltaP-deltaPi); A=Qp/J
    Required inputs: feed_volume_flow, water_recovery, solute_rejection, feed_concentration_kg_m3, hydraulic_permeability_m_Pa_s, pressure_difference, osmotic_pressure_difference, performance_source.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);feed=r.q('feed_volume_flow','volume_flow',positive=True);recovery=r.fraction('water_recovery',allow_zero=False)
    rejection=r.fraction('solute_rejection');cin=r.number('feed_concentration_kg_m3',nonnegative=True)
    permeability=r.number('hydraulic_permeability_m_Pa_s',positive=True);dp=r.q('pressure_difference','pressure',positive=True)
    osmotic=r.q('osmotic_pressure_difference','pressure',nonnegative=True);source=r.text('performance_source')
    if recovery>=1 or dp<=osmotic:raise DesignError('회수율 < 1, 구동압력 > 삼투압 차이가 필요합니다.')
    permeate=feed*recovery;retentate=feed-permeate;flux=product(permeability,dp-osmotic)
    cp=cin*(1-rejection);cr=(feed*cin-permeate*cp)/retentate
    return r.result(dict(permeate_flow=permeate,retentate_flow=retentate,membrane_area=permeate/flux,permeate_concentration=cp,retentate_concentration=cr,performance_source=source),
        dict(permeate_flow='m3/s',retentate_flow='m3/s',membrane_area='m2',permeate_concentration='kg/m3',retentate_concentration='kg/m3'),assumptions=['지정 투과도·배제율 일정; 용매 부피수지·용질 질량수지','농도분극·오염·막 수명·축방향 압력손실 별도'])


def ion_exchange(data):
    """Model: 이온교환 수지·재생량 (separation.ion_exchange).
    
    Operating scope: 지정 등가 작업용량
    Equations / numerical basis: V=Q C t/(capacity utilization)
    Required inputs: volume_flow, ionic_load_eq_m3, service_time, resin_capacity_eq_m3, capacity_utilization, regenerant_kg_per_eq, performance_source.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);flow=r.q('volume_flow','volume_flow',positive=True);load=r.number('ionic_load_eq_m3',positive=True)
    time=r.q('service_time','time',positive=True);capacity=r.number('resin_capacity_eq_m3',positive=True)
    utilization=r.fraction('capacity_utilization',allow_zero=False);dose=r.number('regenerant_kg_per_eq',positive=True);source=r.text('performance_source')
    equivalents=product(flow,load,time);volume=product(equivalents,denominators=(capacity,utilization))
    return r.result(dict(resin_volume=volume,cycle_load_eq=equivalents,regenerant_mass=product(equivalents,dose),performance_source=source),dict(resin_volume='m3',cycle_load_eq='eq',regenerant_mass='kg'),assumptions=['수지 제조사 작업용량·재생 소비계수 입력; 경쟁 이온·파과 해석 별도'])


def crystallization(data):
    """Model: 결정화·침전 평형 수지 (separation.crystallization).
    
    Operating scope: 무수 결정·용매 증발·평형 용해도
    Equations / numerical basis: crystals=solute_in-solubility*remaining_solvent
    Required inputs: feed_mass_flow, feed_solute_fraction, solubility_kg_per_kg_solvent, solubility_source.
    Optional inputs: solvent_evaporated_fraction.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);feed=r.q('feed_mass_flow','mass_flow',positive=True);z=r.fraction('feed_solute_fraction',allow_zero=False)
    sol=r.number('solubility_kg_per_kg_solvent',nonnegative=True);evap=r.fraction('solvent_evaporated_fraction',0);source=r.text('solubility_source')
    solvent=feed*(1-z);vapor=solvent*evap;remaining=solvent-vapor;dissolved=min(feed*z,remaining*sol)
    crystals=feed*z-dissolved;mother=remaining+dissolved
    return r.result(dict(crystal_mass_flow=crystals,mother_liquor_mass_flow=mother,vapor_mass_flow=vapor,solute_recovery=crystals/(feed*z),mass_residual=feed-crystals-mother-vapor,solubility_source=source),
        dict(crystal_mass_flow='kg/s',mother_liquor_mass_flow='kg/s',vapor_mass_flow='kg/s',solute_recovery='1',mass_residual='kg/s'),assumptions=['무수 순수 결정·용매만 증발·평형 용해도','수화물·입도 분포·핵생성·모액 동반은 별도'])


def vessel(data):
    """Model: 내압 용기 동체·헤드·중량 예비 계산 (vessel.preliminary).
    
    Operating scope: 원통·2:1 타원 헤드; 코드 인증 아님
    Equations / numerical basis: t=PD/(2(SE-0.6P)); t_head=PD/(2SE-0.2P)
    Required inputs: design_pressure_difference, inside_diameter, straight_length, allowable_stress, joint_efficiency, corrosion_allowance, minimum_fabrication_thickness, material_density, code_basis, code_edition, stress_source.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);p=r.q('design_pressure_difference','pressure',positive=True);d=r.q('inside_diameter','length',positive=True)
    length=r.q('straight_length','length',positive=True);stress=r.q('allowable_stress','pressure',positive=True);eff=r.fraction('joint_efficiency',allow_zero=False)
    ca=r.q('corrosion_allowance','length',nonnegative=True);minimum=r.q('minimum_fabrication_thickness','length',positive=True)
    rho=r.q('material_density','density',positive=True);basis=r.text('code_basis');edition=r.text('code_edition');source=r.text('stress_source')
    if p>=.385*stress*eff:raise DesignError('내압 박육식의 적용 범위를 벗어났습니다.')
    hoop=product(p,d,denominators=(2*(stress*eff-.6*p),));axial=product(p,d,denominators=(2*(2*stress*eff+.4*p),))
    shell=max(hoop,axial)+ca;head=product(p,d,denominators=(2*stress*eff-.2*p,))+ca
    shell=max(shell,minimum);head=max(head,minimum)
    if max(shell,head)/d>.1:raise DesignError('박육 예비설계 t/D<=0.1 범위를 벗어났습니다.')
    shell_volume=math.pi*((d/2+shell)**2-(d/2)**2)*length
    # Exact half-oblate-spheroid surface for a 2:1 ellipsoidal head; thin-wall mass estimate.
    a=d/2;c=d/4;e=math.sqrt(1-(c/a)**2);head_area=math.pi*a*a*(1+(1-e*e)/e*math.atanh(e))
    return r.result(dict(shell_thickness=shell,head_thickness=head,estimated_empty_mass=product(rho,shell_volume+2*head_area*head),code_basis=basis,code_edition=edition,stress_source=source),
        dict(shell_thickness='m',head_thickness='m',estimated_empty_mass='kg'),warnings=['예비 내압식 계산이며 코드 적합 판정·인증이 아닙니다.'],assumptions=['문헌 내압 원통·2:1 타원 헤드 식; 완전 부식 상태에 부식여유 추가','외압·좌굴·노즐·지지·피로·풍하중·지진·가공 공차 및 시험압력 검토 제외','입력 코드·판본 및 온도별 허용응력은 설계자의 검토 근거'])


def relief(data):
    """Model: 단상 방출 오리피스 예비 면적 (safety.relief).
    
    Operating scope: 기체/비압축성 액체; 인증 용량·규격 적합 판정 아님
    Equations / numerical basis: A=mass_flow/mass_flux
    Required inputs: fluid_model, relief_mass_flow, relieving_absolute_pressure, back_absolute_pressure, discharge_coefficient, combined_correction, scenario, code_basis, code_edition, coefficient_source.
    Optional inputs: density, heat_capacity_ratio, molar_mass, temperature, compressibility_factor.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);mode=r.choice('fluid_model',('incompressible_liquid','ideal_gas'));load=r.q('relief_mass_flow','mass_flow',positive=True)
    p=r.q('relieving_absolute_pressure','pressure',positive=True);back=r.q('back_absolute_pressure','pressure',positive=True)
    cd=r.fraction('discharge_coefficient',allow_zero=False);correction=r.fraction('combined_correction',allow_zero=False)
    scenario=r.text('scenario');code=r.text('code_basis');edition=r.text('code_edition');source=r.text('coefficient_source')
    if back>=p:raise DesignError('방출 절대압력이 배압보다 커야 합니다.')
    if mode=='incompressible_liquid':
        rho=r.q('density','density',positive=True);flux=cd*correction*math.sqrt(2*rho*(p-back));choked=False
    else:
        gamma=r.number('heat_capacity_ratio',positive=True);mw=r.q('molar_mass','molar_mass',positive=True);t=r.q('temperature','temperature',positive=True);z=r.number('compressibility_factor',1,positive=True)
        if gamma<=1 or gamma>2:raise DesignError('기체 비열비 1<γ<=2 범위가 필요합니다.')
        critical=(2/(gamma+1))**(gamma/(gamma-1));ratio=back/p;choked=ratio<=critical
        factor=gamma*(2/(gamma+1))**((gamma+1)/(gamma-1)) if choked else 2*gamma/(gamma-1)*(ratio**(2/gamma)-ratio**((gamma+1)/gamma))
        flux=product(cd,correction,p,math.sqrt(mw*factor/(z*8.314462618*t)))
    return r.result(dict(required_area=load/flux,choked=choked,scenario=scenario,code_basis=code,code_edition=edition,coefficient_source=source),dict(required_area='m2'),warnings=['방출량·계수는 사용자 제공. 규격별 인증 용량 또는 최종 밸브 선정이 아닙니다.'],assumptions=['정상 단상 오리피스 식; 2상·반응폭주·점성·액체 기화·배관 배압 해석 별도'])


def hazards(data):
    """Model: HAZOP·FMEA·조치 검토 기록 (safety.hazop_fmea).
    
    Operating scope: 사용자 위험 기록·담당·종결 근거; 자동 안전 승인 아님
    Equations / numerical basis: RPN=S*O*D
    Required inputs: node_tags, reviews.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);nodes=r.array('node_tags');unique(nodes);records=[]
    for raw in rows(r,'reviews'):
        s=Inputs(raw);name=s.text('id');node=s.text('node');deviation=s.text('deviation');cause=s.text('cause');consequence=s.text('consequence')
        severity=s.integer('severity',minimum=1);occurrence=s.integer('occurrence',minimum=1);detection=s.integer('detection',minimum=1)
        safeguards=s.array('safeguards',nonempty=False);recommendation=s.text('recommendation');owner=s.text('owner');status=s.choice('status',('open','in_review','closed'));evidence=s.text('closure_evidence','pending');s.finish()
        if node not in nodes or max(severity,occurrence,detection)>10:raise DesignError('노드 참조와 FMEA 1~10 척도를 확인하세요.')
        if status=='closed' and evidence=='pending':raise DesignError('종결에는 검토 근거가 필요합니다.')
        records.append(dict(id=name,node=node,deviation=deviation,cause=cause,consequence=consequence,safeguards=safeguards,recommendation=recommendation,owner=owner,status=status,closure_evidence=evidence,rpn=severity*occurrence*detection))
    unique([v['id'] for v in records])
    return r.result(dict(reviews=records,open_actions=sum(v['status']!='closed' for v in records),maximum_rpn=max(v['rpn'] for v in records)),dict(maximum_rpn='1'),warnings=['RPN은 사용자 상대 척도이며 허용 위험·SIL·법규 적합 판정이 아닙니다.'],assumptions=['사용자가 작성한 HAZOP/FMEA 검토 기록·권고·담당·종결 근거 보존; 자동 위험 발견을 보장하지 않음'])


def layout(data):
    """Model: 2D 배치·이격·배관거리 검토 (layout.review).
    
    Operating scope: 제공 설치 경계·이격 근거; 3D·법규 자동 판단 아님
    Equations / numerical basis: clearance=distance-r1-r2
    Required inputs: equipment, connections.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);equipment={}
    for raw in rows(r,'equipment'):
        s=Inputs(raw);tag=s.text('tag');x=s.q('x','length',nonnegative=True);y=s.q('y','length',nonnegative=True);radius=s.q('footprint_radius','length',positive=True);s.finish()
        if tag in equipment:raise DesignError('장치 태그 중복')
        equipment[tag]=(x,y,radius)
    checks=[];distance_total=0
    for raw in rows(r,'connections'):
        s=Inputs(raw);a=s.text('from');b=s.text('to');minimum=s.q('required_clearance','length',nonnegative=True);basis=s.text('clearance_basis');s.finish()
        if a not in equipment or b not in equipment or a==b:raise DesignError('유효한 서로 다른 장치 태그가 필요합니다.')
        x,y,ra=equipment[a];xx,yy,rb=equipment[b];distance=math.hypot(x-xx,y-yy);clearance=distance-ra-rb
        pipe=abs(x-xx)+abs(y-yy);distance_total+=pipe
        checks.append(dict(source=a,target=b,center_distance_m=distance,clearance_m=clearance,required_m=minimum,passes=clearance>=minimum,rectilinear_pipe_m=pipe,basis=basis))
    return r.result(dict(connections=checks,total_rectilinear_pipe_length=distance_total,violations=sum(not c['passes'] for c in checks)),dict(total_rectilinear_pipe_length='m'),assumptions=['2D 원형 설치 경계·직교 배관거리 예비 검토','접근성·피난·법정 이격은 사용자 요구 거리 근거로 검토; 3D/구조설계 별도'])


def routes(data):
    """Model: 공정경로·입지 대안·Pareto 비교 (process.routes).
    
    Operating scope: 지정 대안·제약·정규화 가중 점수
    Equations / numerical basis: constraint screening; min-max score; Pareto
    Required inputs: weights, alternatives.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);weights=r.mapping('weights');criteria={}
    for key,raw in weights.items():
        s=Inputs(raw);weight=s.number('weight',nonnegative=True);direction=s.choice('direction',('min','max'));limit=s.number('limit') if s.has('limit') else None;s.finish();criteria[key]=(weight,direction,limit)
    if not criteria or sum(c[0] for c in criteria.values())<=0:raise DesignError('양의 평가 가중치가 필요합니다.')
    alternatives=[]
    for raw in rows(r,'alternatives',100):
        s=Inputs(raw);name=s.text('name');metrics=s.mapping('metrics');s.finish()
        if set(metrics)!=set(criteria):raise DesignError('대안마다 모든 비교 지표와 동일한 단위 기준이 필요합니다.')
        metrics={key:finite_number(value,key) for key,value in metrics.items()};violations=[]
        for key,(_,direction,limit) in criteria.items():
            if limit is not None and (metrics[key]>limit if direction=='min' else metrics[key]<limit):violations.append(key)
        alternatives.append(dict(name=name,metrics=metrics,violations=violations,feasible=not violations))
    unique([a['name'] for a in alternatives]);feasible=[a for a in alternatives if a['feasible']]
    for a in alternatives:
        score=0
        for key,(weight,direction,_) in criteria.items():
            vals=[b['metrics'][key] for b in feasible] or [a['metrics'][key]];lo=min(vals);hi=max(vals)
            normalized=(a['metrics'][key]-lo)/(hi-lo) if hi>lo else 0
            score+=weight*(normalized if direction=='min' else 1-normalized) if hi>lo else 0
        a['score']=score/sum(c[0] for c in criteria.values()) if a['feasible'] else None
        a['pareto']=a['feasible'] and not any(all((b['metrics'][k]<=a['metrics'][k] if d=='min' else b['metrics'][k]>=a['metrics'][k]) for k,(_,d,_) in criteria.items()) and any(b['metrics'][k]!=a['metrics'][k] for k in criteria) for b in feasible)
    return r.result(dict(alternatives=sorted(alternatives,key=lambda a:(not a['feasible'],a['score'] or 0)),recommended=min(feasible,key=lambda a:a['score'])['name'] if feasible else None),{},assumptions=['사전 정의 대안의 제약·min-max 정규화 가중 점수(낮을수록 우수)·Pareto 비교','지표 단위·경계는 대안 간 동일하게 준비; 범용 자동 공정 합성 제외'])


def optimize(data):
    """Model: 제약조건 단일변수 설계 탐색 (design.optimize).
    
    Operating scope: 2~200점 유계 격자 탐색; 연속 최적성 보장 없음
    Equations / numerical basis: feasible grid argmin/argmax
    Required inputs: method, base_inputs, variable, objective, direction, lower, upper, grid_points.
    Optional inputs: constraints.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);slug=r.text('method');inputs=r.mapping('base_inputs');variable=r.text('variable');metric=r.text('objective');direction=r.choice('direction',('min','max'))
    lo=r.number('lower');hi=r.number('upper');count=r.integer('grid_points',minimum=2);constraints=r.mapping('constraints',{})
    if count>200 or hi<=lo or slug in ('design.optimize','economics.uncertainty'):raise DesignError('독립 계산의 증가 구간·2~200점 격자가 필요합니다.')
    from ..registry import calculate
    evaluations=[]
    for i in range(count):
        value=lo+(hi-lo)*i/(count-1);candidate=dict(inputs);candidate[variable]=value
        try:
            result=calculate(slug,candidate);v=result['values'];objective=finite_number(v[metric],metric)
            feasible=True
            for key,raw in constraints.items():
                c=Inputs(raw);lower=c.number('minimum') if c.has('minimum') else -math.inf;upper=c.number('maximum') if c.has('maximum') else math.inf;c.finish()
                if lower>upper:raise DesignError('제약 하한이 상한보다 큽니다.')
                feasible=feasible and lower<=finite_number(v[key],key)<=upper
            evaluations.append(dict(variable=value,objective=objective,feasible=feasible))
        except (DesignError,KeyError) as ex:evaluations.append(dict(variable=value,feasible=False,error=str(ex)))
    feasible=[v for v in evaluations if v['feasible']];best=(min if direction=='min' else max)(feasible,key=lambda v:v['objective']) if feasible else None
    return r.result(dict(best=best,evaluations=evaluations,feasible_count=len(feasible)),{},assumptions=['단일 변수 유계 전수 격자 탐색; 격자 내 최선이며 연속/전역 최적성 증명 아님','변수는 해당 계산의 숫자 단독 SI 규약을 사용'])


def uncertainty(data):
    """Model: 경제성 Monte Carlo 불확실성 (economics.uncertainty).
    
    Operating scope: 독립 일양·삼각 분포, 2000회 이하
    Equations / numerical basis: sample NPV; empirical quantiles
    Required inputs: base_inputs, samples, seed, distributions.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    from .economics2 import project
    r=Inputs(data);base=r.mapping('base_inputs');count=r.integer('samples',minimum=2);seed=r.integer('seed');distributions=r.mapping('distributions')
    if count>2000 or not distributions or set(distributions)-{'initial_capital','annual_revenue','annual_operating_cost','discount_rate'}:raise DesignError('최대 2000회·지원 경제성 입력 분포가 필요합니다.')
    specifications={}
    for key,raw in distributions.items():
        s=Inputs(raw);kind=s.choice('distribution',('uniform','triangular'));lo=s.number('minimum');hi=s.number('maximum');mode=s.number('mode') if kind=='triangular' else None;s.finish()
        if hi<=lo or (mode is not None and not lo<=mode<=hi):raise DesignError('분포의 최소/최빈/최대 순서를 확인하세요.')
        specifications[key]=(kind,lo,hi,mode)
    rng=random.Random(seed);npvs=[]
    for _ in range(count):
        candidate=dict(base)
        for key,(kind,lo,hi,mode) in specifications.items():candidate[key]=rng.uniform(lo,hi) if kind=='uniform' else rng.triangular(lo,hi,mode)
        npvs.append(project(candidate)['values']['npv'])
    npvs.sort()
    def quantile(p):
        index=(count-1)*p;i=int(index);return npvs[i]+(npvs[min(i+1,count-1)]-npvs[i])*(index-i)
    return r.result(dict(mean_npv=math.fsum(npvs)/count,p05_npv=quantile(.05),p50_npv=quantile(.5),p95_npv=quantile(.95),probability_positive_npv=sum(x>0 for x in npvs)/count,seed=seed,samples=count),{k:base['currency'] for k in ('mean_npv','p05_npv','p50_npv','p95_npv')},assumptions=['독립 일양/삼각 분포 Monte Carlo; 상관관계 모형 없음','단가·비용·분포는 사용자 가정, 표본 확률은 금융 수익 보장 아님'])


def property_curve(data):
    """Model: 온도별 사용자 물성 보간 (properties.interpolate).
    
    Operating scope: 구간 선형 보간·범위 외 거부
    Equations / numerical basis: piecewise linear interpolation
    Required inputs: temperature, property_unit, source, points.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);temperature=r.q('temperature','temperature',positive=True);unit=r.text('property_unit');source=r.text('source');points=[]
    for raw in rows(r,'points'):
        s=Inputs(raw);t=s.q('temperature','temperature',positive=True);value=s.number('value');s.finish();points.append((t,value))
    points.sort();unique([p[0] for p in points])
    if len(points)<2 or not points[0][0]<=temperature<=points[-1][0]:raise DesignError('2점 이상·입력 온도가 제공 물성 범위 안이어야 합니다. 외삽 금지.')
    for (a,x),(b,y) in zip(points,points[1:]):
        if a<=temperature<=b:result=x+(y-x)*(temperature-a)/(b-a);break
    return r.result(dict(property_value=result,source=source),dict(property_value=unit),assumptions=['사용자 검증 물성의 온도별 구간 선형 보간; 압력·조성 기준은 입력 출처에서 관리'])


def pump_curve(data):
    """Model: 제조사 곡선·시스템 운전점 (pump.operating_point).
    
    Operating scope: 단조 Q-H 곡선 구간 보간·범위 내 교점
    Equations / numerical basis: Hpump(Q)=Hstatic+K Q^2
    Required inputs: static_head, system_resistance_s2_m5, density, pump_efficiency, curve_source, curve.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);static=r.q('static_head','length',nonnegative=True);resistance=r.number('system_resistance_s2_m5',positive=True);rho=r.q('density','density',positive=True);eff=r.fraction('pump_efficiency',allow_zero=False);source=r.text('curve_source');points=[]
    for raw in rows(r,'curve',100):
        s=Inputs(raw);q=s.q('volume_flow','volume_flow',nonnegative=True);h=s.q('head','length',nonnegative=True);s.finish();points.append((q,h))
    points.sort();unique([v[0] for v in points])
    if len(points)<2 or any(b[1]>a[1] for a,b in zip(points,points[1:])):raise DesignError('유량 증가에 따라 감소하는 2점 이상 펌프 곡선이 필요합니다.')
    roots=[]
    for (qa,ha),(qb,hb) in zip(points,points[1:]):
        def residual(q):return ha+(hb-ha)*(q-qa)/(qb-qa)-static-resistance*q*q
        if residual(qa)*residual(qb)<=0:
            lo,hi=qa,qb
            for _ in range(80):
                mid=(lo+hi)/2
                if residual(mid)>0:lo=mid
                else:hi=mid
            roots.append((lo+hi)/2)
    if not roots:raise DesignError('제공 곡선 범위 안에 시스템 운전점이 없습니다.')
    q=roots[0];head=static+resistance*q*q
    return r.result(dict(operating_volume_flow=q,operating_head=head,shaft_power=product(rho,9.80665,q,head,denominators=(eff,)),curve_source=source),dict(operating_volume_flow='m3/s',operating_head='m',shaft_power='W'),assumptions=['제공 제조사 Q-H 구간 선형 보간·단조 시스템 H=Hstatic+KQ²','곡선 외삽·NPSH·최소연속유량·가변속도 선정 별도'])


def utility_inventory(data):
    """Model: 전력·스팀·질소·공기 등 집계 (utilities.inventory).
    
    Operating scope: 유틸리티·차원별 소요량 합산
    Equations / numerical basis: annual=rate*operating_time
    Required inputs: annual_operating_hours, consumers.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);hours=r.number('annual_operating_hours',positive=True)
    if hours>8784:raise DesignError('연간 운전시간은 8784시간 이하여야 합니다.')
    totals={};items=[]
    for raw in rows(r,'consumers'):
        s=Inputs(raw);tag=s.text('tag');utility=s.text('utility');dimension=s.choice('dimension',('power','mass_flow','volume_flow'));demand=s.q('demand',dimension,nonnegative=True);s.finish()
        key=(utility,dimension);totals[key]=totals.get(key,0)+demand;items.append(dict(tag=tag,utility=utility,dimension=dimension,demand_SI=demand))
    unique([(i['tag'],i['utility']) for i in items])
    annual=[dict(utility=k[0],dimension=k[1],rate_SI=v,annual_quantity=v*hours/(1000 if k[1]=='power' else 1)* (1 if k[1]=='power' else 3600),annual_unit={'power':'kWh','mass_flow':'kg','volume_flow':'m3'}[k[1]]) for k,v in totals.items()]
    return r.result(dict(totals=annual,consumers=items),{},assumptions=['스팀·냉수·전력·질소·공기 등 사용자 지정 유틸리티별 합계; 서로 다른 차원은 합산하지 않음'])


def economic_pipe(data):
    """Model: 경제 관경 대안 비교 (hydraulics.economic).
    
    Operating scope: 동일 유량 후보 설치비+압손 전력비
    Equations / numerical basis: annual_cost=capital*charge+Q deltaP/eff*hours*price
    Required inputs: hydraulic_inputs, currency, pump_efficiency, electricity_price_per_kWh, annual_operating_hours, annual_capital_charge_fraction, cost_source, candidates.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    from .hydraulics import pipe
    from .costs import currency
    r=Inputs(data);base=r.mapping('hydraulic_inputs');code=currency(r);eff=r.fraction('pump_efficiency',allow_zero=False)
    price=r.money('electricity_price_per_kWh',code+'/kWh',nonnegative=True);hours=r.number('annual_operating_hours',positive=True)
    annualization=r.number('annual_capital_charge_fraction',positive=True);source=r.text('cost_source');results=[]
    if hours>8784:raise DesignError('연간 운전시간 범위 초과')
    for raw in rows(r,'candidates',100):
        s=Inputs(raw);name=s.text('name');diameter=s.raw('diameter');capex=s.money('installed_cost',code,nonnegative=True);s.finish()
        result=pipe({**base,'internal_diameter':diameter});values=result['values']
        q=values['volume_flow'];power=product(values['total_pressure_drop'],q,denominators=(eff,))
        energy=product(power,hours,1/1000,price);total=energy+capex*annualization
        results.append(dict(name=name,annualized_total_cost=total,annual_electricity_cost=energy,pressure_drop_Pa=values['total_pressure_drop'],electric_power_W=power))
    unique([v['name'] for v in results]);best=min(results,key=lambda v:v['annualized_total_cost'])
    return r.result(dict(candidates=results,recommended=best['name'],minimum_annualized_cost=best['annualized_total_cost'],cost_source=source),dict(minimum_annualized_cost=code+'/year'),assumptions=['사용자 후보 관경·설치비의 연간 자본비+압력손실 전력비 비교; 정상 단상 비압축성','정수압·구매 펌프·유량 제어 비용은 별도; 실제 시장 가격 자동 가정 없음'])


def recycle(data):
    """Model: 전환·회수·퍼지 재순환 수지 (balance.recycle).
    
    Operating scope: 단일 반응물 선형 정상 재순환 고정점
    Equations / numerical basis: Freactor=Ffresh/(1-(1-X)*recovery*(1-purge))
    Required inputs: fresh_reactant_flow, single_pass_conversion, unreacted_recovery, purge_fraction.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);fresh=r.q('fresh_reactant_flow','molar_flow',positive=True);x=r.fraction('single_pass_conversion',allow_zero=False)
    recovery=r.fraction('unreacted_recovery');purge=r.fraction('purge_fraction');ratio=(1-x)*recovery*(1-purge)
    feed=product(fresh,denominators=(1-ratio,));returned=feed*ratio;converted=feed*x;unreacted=feed*(1-x)
    purge_flow=unreacted*recovery*purge;loss=unreacted*(1-recovery)
    return r.result(dict(reactor_reactant_feed=feed,recycle_flow=returned,converted_reactant_flow=converted,purge_flow=purge_flow,unrecovered_flow=loss,overall_conversion=converted/fresh,fresh_balance_residual=fresh-converted-purge_flow-loss),
        dict(reactor_reactant_feed='mol/s',recycle_flow='mol/s',converted_reactant_flow='mol/s',purge_flow='mol/s',unrecovered_flow='mol/s',overall_conversion='1',fresh_balance_residual='mol/s'),assumptions=['단일 반응물·지정 단회 전환율/미반응 회수율·퍼지; 선형 재순환 정상 고정점 해석해','다성분 비선형 열역학 재순환은 별도 DWSIM 공정 필요'])
