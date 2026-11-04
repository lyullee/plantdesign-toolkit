"""Bounded higher-resolution engineering models with explicit data and numerical checks."""
import copy
import itertools
import math
import random
from statistics import NormalDist

from ..errors import DesignError
from ..inputs import Inputs
from ..numeric import product, positive_exp
from .advanced import rows, unique


def segmented_pinch(data):
    """Model: 잠열·구간 CP 핀치 분석 (thermal.pinch_segmented).
    
    Operating scope: 구간별 CP·등온 잠열 이벤트 캐스케이드; 열교환망 상세 합성 별도
    Equations / numerical basis: temperature shift; latent jumps + sensible cascade
    Required inputs: minimum_approach, streams.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);dt=r.q('minimum_approach','temperature_difference',positive=True);sensible=[];latent=[];names=[]
    for raw in rows(r,'streams',100):
        s=Inputs(raw);name=s.text('name');names.append(name);kind=s.choice('kind',('hot','cold'));source=s.text('data_source')
        segments=s.array('segments',[],nonempty=False);events=s.array('latent_loads',[],nonempty=False);s.finish()
        if not segments and len(events)!=1:raise DesignError('순수 잠열 스트림은 한 개의 잠열 항목이 필요합니다.')
        if max(len(segments),len(events))>30:raise DesignError('스트림당 최대 30개 구간/잠열 항목입니다.')
        shift=-dt/2 if kind=='hot' else dt/2;previous=None;limits=[]
        for item in segments:
            q=Inputs(item);a=q.q('inlet_temperature','temperature',positive=True);b=q.q('outlet_temperature','temperature',positive=True);cp=q.number('heat_capacity_flow_W_K',positive=True);q.finish()
            if (a<=b if kind=='hot' else a>=b) or (previous is not None and not math.isclose(a,previous,abs_tol=1e-8,rel_tol=1e-10)):
                raise DesignError('구간 온도는 연속이며 스트림의 가열/냉각 방향과 같아야 합니다.')
            previous=b;limits.extend((a,b));sensible.append(dict(name=name,kind=kind,high=max(a,b)+shift,low=min(a,b)+shift,cp=cp,duty=product(cp,abs(a-b)),source=source))
        for item in events:
            q=Inputs(item);t=q.q('temperature','temperature',positive=True);duty=q.q('heat_duty','power',positive=True);q.finish()
            if limits and not min(limits)-1e-8<=t<=max(limits)+1e-8:raise DesignError('잠열 온도가 해당 스트림의 구간 범위 밖입니다.')
            latent.append(dict(name=name,kind=kind,temperature=t+shift,duty=duty,source=source))
    unique(names);levels=sorted({v for s in sensible for v in (s['high'],s['low'])}|{e['temperature'] for e in latent},reverse=True)
    raw=0;minimum=0;points=[];intervals=[]
    for index,t in enumerate(levels):
        points.append(dict(shifted_temperature_K=t,raw_heat_W=raw,position='before_latent'))
        jump=math.fsum(e['duty']*(1 if e['kind']=='hot' else -1) for e in latent if e['temperature']==t)
        raw+=jump;minimum=min(minimum,raw);points.append(dict(shifted_temperature_K=t,raw_heat_W=raw,position='after_latent'))
        if index==len(levels)-1:continue
        low=levels[index+1];mid=(t+low)/2
        hot=math.fsum(s['cp'] for s in sensible if s['kind']=='hot' and s['low']<mid<s['high'])
        cold=math.fsum(s['cp'] for s in sensible if s['kind']=='cold' and s['low']<mid<s['high'])
        net=product(hot-cold,t-low);raw+=net;minimum=min(minimum,raw)
        intervals.append(dict(high_K=t,low_K=low,net_CP_W_K=hot-cold,net_heat_W=net,latent_jump_at_top_W=jump,raw_bottom_W=raw))
    heating=max(0,-minimum);cooling=raw+heating
    total=lambda kind:math.fsum(s['duty'] for s in sensible if s['kind']==kind)+math.fsum(e['duty'] for e in latent if e['kind']==kind)
    hot_total=total('hot');cold_total=total('cold');tolerance=max(hot_total,cold_total,1)*1e-10
    for point in points:point['heat_W']=point['raw_heat_W']+heating
    def composite(kind):
        output=[];heat=0;ascending=sorted(levels)
        for index,t in enumerate(ascending):
            if index:
                low=ascending[index-1];mid=(low+t)/2;cp=sum(s['cp'] for s in sensible if s['kind']==kind and s['low']<mid<s['high']);heat+=product(cp,t-low)
            output.append(dict(shifted_temperature_K=t,heat_W=heat))
            jump=sum(e['duty'] for e in latent if e['kind']==kind and e['temperature']==t)
            if jump:heat+=jump;output.append(dict(shifted_temperature_K=t,heat_W=heat))
        return output
    pinch=sorted({p['shifted_temperature_K'] for p in points if abs(p['heat_W'])<=tolerance},reverse=True)
    return r.result(dict(minimum_heating=heating,minimum_cooling=cooling,maximum_heat_recovery=hot_total-cooling,total_hot_duty=hot_total,total_cold_duty=cold_total,
        energy_residual=hot_total+heating-cold_total-cooling,intervals=intervals,grand_composite_curve=points,hot_composite=composite('hot'),cold_composite=composite('cold'),
        pinch_temperatures=[dict(hot_K=t+dt/2,cold_K=t-dt/2) for t in pinch],sensible_segments=sensible,latent_events=latent),
        {key:'W' for key in ('minimum_heating','minimum_cooling','maximum_heat_recovery','total_hot_duty','total_cold_duty','energy_residual')},
        assumptions=['구간별 일정 CP·등온 잠열의 온도 시프트와 열 캐스케이드; 잠열 전후 잔차 모두 확인','공급 가능한 유틸리티 온도/압력과 열교환망·면적·경제 최적화는 별도','제공된 데이터 구간 내 목표값이며 실제 DWSIM 열부하를 자동 감산하지 않음'])


def exchanger_rating(data):
    """Model: 오염저항·ε-NTU 출구온도 성능평가 (thermal.exchanger_rating).
    
    Operating scope: 향류/병류 일정 CP 두 유체; 출구 온도·부하·엔트로피
    Equations / numerical basis: 1/Udirty=1/Uclean+Rf; Q=epsilon*Cmin*(Th-Tc)
    Required inputs: arrangement, hot_inlet_temperature, cold_inlet_temperature, hot_mass_flow, cold_mass_flow, hot_heat_capacity, cold_heat_capacity, clean_overall_coefficient, total_fouling_resistance_m2_K_W, area, coefficient_source.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);arrangement=r.choice('arrangement',('countercurrent','cocurrent'));hot=r.q('hot_inlet_temperature','temperature',positive=True);cold=r.q('cold_inlet_temperature','temperature',positive=True)
    mh=r.q('hot_mass_flow','mass_flow',positive=True);mc=r.q('cold_mass_flow','mass_flow',positive=True);cph=r.q('hot_heat_capacity','heat_capacity',positive=True);cpc=r.q('cold_heat_capacity','heat_capacity',positive=True)
    clean=r.q('clean_overall_coefficient','heat_transfer_coefficient',positive=True);rf=r.number('total_fouling_resistance_m2_K_W',nonnegative=True);area=r.q('area','area',positive=True);source=r.text('coefficient_source')
    if hot<=cold:raise DesignError('고온측 입구 온도가 저온측보다 높아야 합니다.')
    ch=product(mh,cph);cc=product(mc,cpc);cmin=min(ch,cc);cmax=max(ch,cc);ratio=cmin/cmax;dirty=1/(1/clean+rf);ntu=product(dirty,area,denominators=(cmin,))
    if arrangement=='cocurrent':effectiveness=-math.expm1(-ntu*(1+ratio))/(1+ratio)
    elif abs(1-ratio)<1e-10:effectiveness=ntu/(1+ntu)
    else:
        exp=math.exp(-ntu*(1-ratio));effectiveness=-math.expm1(-ntu*(1-ratio))/(1-ratio*exp)
    duty=product(effectiveness,cmin,hot-cold);hout=hot-duty/ch;cout=cold+duty/cc
    terminal=min(hot-cout,hout-cold) if arrangement=='countercurrent' else min(hot-cold,hout-cout)
    entropy=product(ch,math.log(hout/hot))+product(cc,math.log(cout/cold))
    return r.result(dict(heat_duty=duty,hot_outlet_temperature=hout,cold_outlet_temperature=cout,effectiveness=effectiveness,NTU=ntu,dirty_overall_coefficient=dirty,
        minimum_terminal_approach=terminal,entropy_generation=entropy,energy_residual=ch*(hot-hout)-cc*(cout-cold)),
        dict(heat_duty='W',hot_outlet_temperature='K',cold_outlet_temperature='K',effectiveness='1',NTU='1',dirty_overall_coefficient='W/(m2*K)',minimum_terminal_approach='delta_K',entropy_generation='W/K',energy_residual='W'),
        checks={'nonnegative_entropy':entropy>=-1e-9*max(ch,cc)},assumptions=['향류/병류 두 유체 ε-NTU; 일정 CP·무상변화·무외부 열손실','1/Udirty=1/Uclean+Rf; Rf는 동일 면적 기준의 총 오염저항','압력손실·관/쉘 상세 구조·2상·비등온 물성 변화는 별도'])


def nonisothermal(data):
    """Model: 비등온 PFR·배치 반응·냉각 연성 (reactor.nonisothermal).
    
    Operating scope: 단일 power-law·Arrhenius·일정 밀도/CP·적응 RK4; 강성 다중반응 제외
    Equations / numerical basis: dC/dt=-k(T) C^n; rhoCp*dT/dt=-deltaH*r-UAvol*(T-Tc)
    Required inputs: reactor_type, inlet_concentration_mol_m3, inlet_temperature, reference_temperature, reference_rate_constant_SI, activation_energy_J_mol, reaction_order, reaction_enthalpy_J_mol, volumetric_heat_capacity_J_m3_K, volumetric_heat_transfer_W_m3_K, coolant_temperature, kinetics_and_heat_transfer_source, minimum_valid_temperature, maximum_valid_temperature, active_volume.
    Optional inputs: volume_flow, reaction_time, relative_tolerance, maximum_steps.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);kind=r.choice('reactor_type',('PFR','batch'));c0=r.number('inlet_concentration_mol_m3',positive=True);t0=r.q('inlet_temperature','temperature',positive=True)
    tref=r.q('reference_temperature','temperature',positive=True);kref=r.number('reference_rate_constant_SI',positive=True);ea=r.number('activation_energy_J_mol',nonnegative=True);order=r.number('reaction_order',positive=True)
    dh=r.number('reaction_enthalpy_J_mol');rhocp=r.number('volumetric_heat_capacity_J_m3_K',positive=True);ua=r.number('volumetric_heat_transfer_W_m3_K',nonnegative=True);coolant=r.q('coolant_temperature','temperature',positive=True)
    source=r.text('kinetics_and_heat_transfer_source');low=r.q('minimum_valid_temperature','temperature',positive=True);high=r.q('maximum_valid_temperature','temperature',positive=True)
    rtol=r.number('relative_tolerance',1e-7,positive=True);max_steps=r.integer('maximum_steps',20000,minimum=20)
    if not low<=t0<=high or not low<=tref<=high or low>=high or not 1<=order<=3 or not 1e-10<=rtol<=1e-3 or max_steps>50000:raise DesignError('물성/속도식 온도 범위·차수 1~3·수치 허용오차·반복 한계를 확인하세요.')
    volume=r.q('active_volume','volume',positive=True)
    if kind=='PFR':flow=r.q('volume_flow','volume_flow',positive=True);duration=volume/flow;scale=flow;unit='W'
    else:duration=r.q('reaction_time','time',positive=True);scale=volume;unit='J'
    def derivative(y):
        c,t,heat=y
        if c<0 or not low<=t<=high:raise DesignError('반응기 적분 중 농도/속도식 유효 온도 범위를 벗어났습니다.',code='outside_validity_range')
        k=positive_exp(math.log(kref)+ea/8.314462618*(1/tref-1/t));rate=product(k,positive_exp(order*math.log(c))) if c else 0
        removal=product(ua,t-coolant)
        return (-rate,(-dh*rate-removal)/rhocp,removal)
    def step(y,h):
        k1=derivative(y);k2=derivative([a+h*b/2 for a,b in zip(y,k1)]);k3=derivative([a+h*b/2 for a,b in zip(y,k2)]);k4=derivative([a+h*b for a,b in zip(y,k3)])
        return [a+h*(b+2*c+2*d+e)/6 for a,b,c,d,e in zip(y,k1,k2,k3,k4)]
    y=[c0,t0,0.0];time=0;h=duration/20;accepted=0;attempts=0;maximum_error=0;profile=[dict(time_s=0,concentration_mol_m3=c0,temperature_K=t0)]
    while time<duration:
        attempts+=1
        if attempts>max_steps or h<duration*1e-13:raise DesignError('적분이 지정 한계 안에서 수렴하지 않았습니다. 강성 반응/유효범위를 확인하세요.',code='numerical_nonconvergence')
        h=min(h,duration-time)
        try:
            full=step(y,h);half=step(step(y,h/2),h/2)
            if half[0]<0 or not low<=half[1]<=high:raise DesignError('계산 상태 범위 초과')
            scales=[c0,t0,max(abs(dh*c0),1)];error=max(abs(a-b)/(15*(1e-10*s+rtol*max(abs(a),abs(old)))) for a,b,old,s in zip(full,half,y,scales))
        except (DesignError,OverflowError,ValueError):h/=2;continue
        if not math.isfinite(error):raise DesignError('적분 오차가 유한하지 않습니다.',code='numeric_range_error')
        if error<=1:
            y=half;time+=h;accepted+=1;maximum_error=max(maximum_error,error)
            point=dict(time_s=time,concentration_mol_m3=y[0],temperature_K=y[1])
            if len(profile)<1000:profile.append(point)
            else:profile[-1]=point
        h*=min(2,max(.2,.9*error**(-.2))) if error else 2
    converted=c0-y[0];released=product(-dh,converted,scale);removed=product(y[2],scale);sensible=product(rhocp,y[1]-t0,scale)
    return r.result(dict(outlet_concentration_mol_m3=y[0],outlet_temperature=y[1],conversion=converted/c0,residence_or_reaction_time=duration,reaction_heat_released=released,external_heat_removed=removed,sensible_heat=sensible,
        energy_residual=released-removed-sensible,accepted_steps=accepted,attempts=attempts,maximum_scaled_step_error=maximum_error,profile=profile),
        dict(outlet_concentration_mol_m3='mol/m3',outlet_temperature='K',conversion='1',residence_or_reaction_time='s',reaction_heat_released=unit,external_heat_removed=unit,sensible_heat=unit,energy_residual=unit),
        assumptions=['단일 비가역 power-law·Arrhenius·일정 밀도/부피 열용량; PFR 체류좌표 또는 정용적 배치','RK4 두 반간격/한 전체간격 오차 제어; 지정 유효 온도 범위·단계 한계에서 실패 시 결과 미반환','양의 제거열은 냉각, 음수는 외부 가열; 강성 다중반응·안전 폭주 인증은 별도'])


def path_value(obj,path,value=None,write=False):
    tokens=path.split('.')
    if not tokens or any(not t or t.startswith('_') for t in tokens):raise DesignError('명시한 딕셔너리 입력 경로가 필요합니다.')
    current=obj
    try:
        for t in tokens[:-1]:current=current[int(t)] if isinstance(current,list) else current[t]
        key=int(tokens[-1]) if isinstance(current,list) else tokens[-1]
        if write:
            current[key]  # Reject new/unknown paths.
            current[key]=value;return
        return current[key]
    except (KeyError,IndexError,TypeError,ValueError):raise DesignError('입력/결과 경로를 찾을 수 없습니다: '+path) from None


def multivariable(data):
    """Model: 다변수 제약 조합 탐색 (design.multivariable).
    
    Operating scope: 1~4변수·2500개 유한 조합 내 최선; 연속 전역 최적성 보장 없음
    Equations / numerical basis: feasible Cartesian grid argmin/argmax
    Required inputs: method, base_inputs, variables, objective, direction.
    Optional inputs: constraints.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);slug=r.text('method');base=r.mapping('base_inputs');variables=r.mapping('variables');objective=r.text('objective');direction=r.choice('direction',('min','max'));constraints=r.mapping('constraints',{})
    if slug in ('design.optimize','design.multivariable','assessment.risk','economics.uncertainty') or not 1<=len(variables)<=4:raise DesignError('중첩 탐색 제외·1~4개 입력 변수가 필요합니다.')
    count=1
    for path,values in variables.items():
        if not isinstance(values,list) or not 1<=len(values)<=100:raise DesignError('변수마다 1~100개 후보값을 지정하세요.')
        path_value(base,path);count*=len(values)
    if count>2500:raise DesignError('전체 조합은 2500개 이하여야 합니다.')
    for path,spec in constraints.items():
        c=Inputs(spec);lo=c.number('minimum') if c.has('minimum') else -math.inf;hi=c.number('maximum') if c.has('maximum') else math.inf;c.finish()
        if lo>hi:raise DesignError('제약 하한이 상한보다 큽니다.')
    from ..registry import calculate
    results=[]
    for values in itertools.product(*variables.values()):
        candidate=copy.deepcopy(base);assignment=dict(zip(variables,values))
        for path,value in assignment.items():path_value(candidate,path,value,True)
        try:
            result=calculate(slug,candidate)['values'];value=path_value(result,objective);value=Inputs({'v':value}).number('v');failures=[]
            for path,spec in constraints.items():
                actual=Inputs({'v':path_value(result,path)}).number('v')
                if not spec.get('minimum',-math.inf)<=actual<=spec.get('maximum',math.inf):failures.append(path)
            results.append(dict(inputs=assignment,objective=value,feasible=not failures,violations=failures))
        except DesignError as ex:results.append(dict(inputs=assignment,feasible=False,error=ex.as_dict()))
    feasible=[v for v in results if v['feasible']];best=(min if direction=='min' else max)(feasible,key=lambda v:v['objective']) if feasible else None
    return r.result(dict(best=best,evaluations=results,feasible_count=len(feasible),evaluated_count=count),{},assumptions=['유한 후보 조합 전수 탐색·제약 검사; 연속/전역 최적성 보장 없음','입력값·단위·각 계산기의 물리 유효범위를 유지하며 실패 조합을 별도 기록'])


RISK_PATHS=('feed_price_per_kg.value','electricity_price_per_kWh.value','steam_price_per_kg.value','hot_water_price_per_GJ.value',
    'product_price_per_kg.LIQUID.value','product_price_per_kg.GAS.value','emission_factors.electricity.value','emission_factors.steam.value',
    'installed_cost_factor','discount_rate','carbon_price_per_tonne.value','annual_fixed_operating_cost.value')


def correlated_risk(data):
    """Model: 상관 단가·배출계수 경제환경 불확실성 (assessment.risk).
    
    Operating scope: 고정 공정량·Gaussian copula·일양/삼각 분포; 20~500표본
    Equations / numerical basis: PSD Cholesky; inverse marginal CDF; coupled NPV/CO2e quantiles
    Required inputs: process_metrics, basis, process_source, distributions, latent_correlation, samples, seed, uncertainty_source.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    from .assessment import process
    r=Inputs(data);metrics=r.mapping('process_metrics');basis=r.mapping('basis');origin=r.text('process_source');specifications=r.mapping('distributions');correlation=r.array('latent_correlation');count=r.integer('samples',minimum=20);seed=r.integer('seed');source=r.text('uncertainty_source')
    if not 1<=len(specifications)<=8 or count>500 or set(specifications)-set(RISK_PATHS):raise DesignError('지원하는 평가 기준의 1~8개 분포·20~500회 표본이 필요합니다.')
    n=len(specifications);specs=[]
    for path,raw in specifications.items():
        path_value(basis,path);s=Inputs(raw);kind=s.choice('distribution',('uniform','triangular'));low=s.number('minimum');high=s.number('maximum');mode=s.number('mode') if kind=='triangular' else None;s.finish()
        if high<=low or (mode is not None and not low<=mode<=high) or (low<=-1 if path=='discount_rate' else low<0) or (path=='installed_cost_factor' and low<=0):raise DesignError('분포의 가격/계수·최소/최빈/최대 범위를 확인하세요.')
        specs.append((path,kind,low,high,mode))
    if len(correlation)!=n or any(not isinstance(row,list) or len(row)!=n for row in correlation):raise DesignError('상관행렬 크기는 분포 수와 같아야 합니다.')
    matrix=[[Inputs({'v':v}).number('v') for v in row] for row in correlation];factor=[[0.0]*n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if abs(matrix[i][j])>1 or abs(matrix[i][j]-matrix[j][i])>1e-10 or (i==j and abs(matrix[i][j]-1)>1e-10):raise DesignError('대칭·대각 1·[-1,1] 상관행렬이 필요합니다.')
        for j in range(i+1):
            residual=matrix[i][j]-sum(factor[i][k]*factor[j][k] for k in range(j))
            if i==j:
                if residual< -1e-10:raise DesignError('상관행렬이 양의 준정부호가 아닙니다.')
                factor[i][j]=math.sqrt(max(0,residual))
            elif factor[j][j]>1e-12:factor[i][j]=residual/factor[j][j]
            elif abs(residual)>1e-10:raise DesignError('상관행렬의 종속 열이 일치하지 않습니다.')
    process(dict(process_metrics=metrics,basis=basis,process_source=origin))
    rng=random.Random(seed);normal=NormalDist();outcomes=[];input_samples=[]
    for _ in range(count):
        independent=[rng.gauss(0,1) for _ in range(n)];sample_basis=copy.deepcopy(basis);sample={}
        for i,(path,kind,low,high,mode) in enumerate(specs):
            z=sum(factor[i][j]*independent[j] for j in range(i+1));u=min(1-1e-12,max(1e-12,normal.cdf(z)))
            if kind=='uniform':value=low+(high-low)*u
            elif u<=(mode-low)/(high-low):value=low+math.sqrt(u*(high-low)*(mode-low))
            else:value=high-math.sqrt((1-u)*(high-low)*(high-mode))
            path_value(sample_basis,path,value,True);sample[path]=value
        value=process(dict(process_metrics=metrics,basis=sample_basis,process_source=origin))['values']
        outcomes.append(dict(npv=value['npv'],annual_CO2e=value['annual_CO2e'],annual_operating_cost=value['annual_operating_cost']));input_samples.append(sample)
    def stats(key):
        values=sorted(row[key] for row in outcomes)
        def q(p):
            pos=(count-1)*p;index=int(pos);return values[index]+(values[min(index+1,count-1)]-values[index])*(pos-index)
        return dict(mean=math.fsum(values)/count,p05=q(.05),p50=q(.5),p95=q(.95))
    npv=stats('npv');co2=stats('annual_CO2e');opex=stats('annual_operating_cost')
    return r.result(dict(npv_mean=npv['mean'],npv_p05=npv['p05'],npv_p50=npv['p50'],npv_p95=npv['p95'],probability_positive_npv=sum(row['npv']>0 for row in outcomes)/count,
        annual_CO2e_mean=co2['mean'],annual_CO2e_p05=co2['p05'],annual_CO2e_p95=co2['p95'],operating_cost_statistics=opex,samples=count,seed=seed,latent_correlation=matrix,
        distribution_order=list(specifications),input_samples=input_samples,outcomes=outcomes,process_source=origin,uncertainty_source=source),
        {**{k:basis['currency'] for k in ('npv_mean','npv_p05','npv_p50','npv_p95')},**{k:'kg CO2e/year' for k in ('annual_CO2e_mean','annual_CO2e_p05','annual_CO2e_p95')},'probability_positive_npv':'1'},
        assumptions=['고정한 공정 스냅샷에서 평가 단가/배출계수만 확률화; 운전조건 변화에 대한 DWSIM 재수렴은 수행하지 않음','상관행렬은 Gaussian copula의 잠재 정규 상관이며 변환한 단가의 Pearson 상관과 동일하지 않을 수 있음','준정부호 Cholesky·일양/삼각 주변분포·고정 seed; 동일 seed는 공정 대안에 공통 난수 사용','분포·상관·표본 분위수는 사용자 가정; 실제 시장/배출 예측이나 수익 보장 아님'])
