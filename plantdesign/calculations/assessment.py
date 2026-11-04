"""Mass-disposition environmental inventory and coupled process economic assessment."""
import math

from ..errors import DesignError
from ..inputs import Inputs
from ..numeric import product
from ..units import to_si
from .advanced import rows, unique
from .costs import currency, equipment
from .economics2 import project


def treatment(data):
    """Model: 대기·폐수·폐기물 처리단계 부하 비교 (environment.treatment).
    
    Operating scope: 제공 물질별 제거율·직렬 처리 단계; 제거=소멸 아님
    Equations / numerical basis: outlet=inlet*product(1-removal_fraction)
    Required inputs: annual_operating_hours, inlet_pollutant_mass_flows, performance_source, stages.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);hours=r.number('annual_operating_hours',positive=True);pollutants=r.mapping('inlet_pollutant_mass_flows');source=r.text('performance_source')
    if hours>8784 or not pollutants:raise DesignError('연간 시간 범위와 오염물질 입력을 확인하세요.')
    inlet={name:to_si(q,'mass_flow',name) for name,q in pollutants.items()}
    if any(q<0 for q in inlet.values()):raise DesignError('오염 부하는 음수일 수 없습니다.')
    remaining=dict(inlet);records=[];total_power=0
    for raw in rows(r,'stages',100):
        s=Inputs(raw);name=s.text('name');removal=s.mapping('removal_fractions');power=s.q('electric_power','power',nonnegative=True);reference=s.text('coefficient_source');s.finish()
        if set(removal)!=set(inlet):raise DesignError('단계마다 모든 오염물질의 제거율을 지정하세요.')
        fractions=Inputs(removal);captured={}
        for key in inlet:
            fraction=fractions.fraction(key);captured[key]=remaining[key]*fraction;remaining[key]-=captured[key]
        fractions.finish();records.append(dict(name=name,removed_kg_s=captured,remaining_kg_s=dict(remaining),source=reference));total_power+=power
    unique([v['name'] for v in records]);annual={key:product(q,hours,3600) for key,q in remaining.items()}
    return r.result(dict(outlet_pollutant_mass_flows=remaining,annual_outlet_pollutant_mass=annual,removed_loads={k:inlet[k]-remaining[k] for k in inlet},electric_power=total_power,annual_electricity=total_power*hours/1000,stages=records,performance_source=source),
        dict(outlet_pollutant_mass_flows='kg/s',annual_outlet_pollutant_mass='kg/year',removed_loads='kg/s',electric_power='W',annual_electricity='kWh/year'),assumptions=['제공 제거율의 직렬 처리단계 대안 모델; 물질별 제거 부하를 별도로 기록','제거량은 소멸을 의미하지 않으며 포집물·슬러지·전환 생성물의 후속 수지는 별도','대기 확산·독성·수질 기준·허가 적합 판정 별도'])


def receiving_water(data):
    """Model: 방류 수질·열오염 완전혼합 수지 (environment.receiving_water).
    
    Operating scope: 단순 완전혼합·열부하; 방류 허가 모델 아님
    Equations / numerical basis: Cmix=sum(Q*C)/sum(Q); heat=Q*rho*Cp*dT
    Required inputs: receiving_volume_flow, effluent_volume_flow, receiving_temperature, effluent_temperature, density, heat_capacity, mixing_basis, receiving_concentrations_kg_m3, effluent_concentrations_kg_m3.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);river=r.q('receiving_volume_flow','volume_flow',positive=True);effluent=r.q('effluent_volume_flow','volume_flow',positive=True)
    ambient=r.q('receiving_temperature','temperature',positive=True);hot=r.q('effluent_temperature','temperature',positive=True)
    rho=r.q('density','density',positive=True);cp=r.q('heat_capacity','heat_capacity',positive=True);source=r.text('mixing_basis')
    background=r.mapping('receiving_concentrations_kg_m3');discharge=r.mapping('effluent_concentrations_kg_m3')
    if set(background)!=set(discharge):raise DesignError('상류·방류수의 오염물질 목록이 같아야 합니다.')
    a=Inputs(background);b=Inputs(discharge);concentrations={}
    for key in background:concentrations[key]=(river*a.number(key,nonnegative=True)+effluent*b.number(key,nonnegative=True))/(river+effluent)
    a.finish();b.finish();temperature=(river*ambient+effluent*hot)/(river+effluent)
    return r.result(dict(mixed_temperature=temperature,mixed_concentrations_kg_m3=concentrations,thermal_discharge=product(effluent,rho,cp,hot-ambient),mixing_basis=source),dict(mixed_temperature='K',mixed_concentrations_kg_m3='kg/m3',thermal_discharge='W'),assumptions=['정상 완전 혼합·동일 밀도/비열·무반응·외부 열교환 없음','열오염 예비 부하와 희석 수지이며 혼합대·수생태 영향·방류 허가 모델 아님'])


def noise(data):
    """Model: 복수 음원 예비 소음 합산 (environment.noise).
    
    Operating scope: 독립 점음원 자유음장·지정 감쇠; 법적 적합 판정 별도
    Equations / numerical basis: Lp=Lw+10log(Qdirectivity/(4pi*r^2)); total=10log(sum(10^(Lp/10)))
    Required inputs: acoustic_basis, sources.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);source=r.text('acoustic_basis');energies=[];records=[]
    for raw in rows(r,'sources',100):
        s=Inputs(raw);name=s.text('name');power=s.number('sound_power_dBA');distance=s.q('distance','length',positive=True);directivity=s.number('directivity_factor',positive=True);attenuation=s.number('additional_attenuation_dB',nonnegative=True);s.finish()
        level=power+10*math.log10(directivity)-20*math.log10(distance)-10*math.log10(4*math.pi)-attenuation
        records.append(dict(name=name,receiver_dBA=level));energies.append(level)
    unique([v['name'] for v in records]);peak=max(energies);combined=peak+10*math.log10(sum(10**((v-peak)/10) for v in energies))
    return r.result(dict(receiver_level_dBA=combined,sources=records,acoustic_basis=source),dict(receiver_level_dBA='dBA'),assumptions=['독립 점음원·자유음장 기하 감쇠와 지정 지향성/추가 감쇠; 대수 합산','A 가중 음향파워 입력; 반사·회절·기상·주파수별 전파·법적 소음 적합 판정 별도'])


def impacts(data):
    """Model: 인벤토리 영향범주 특성화 (environment.impacts).
    
    Operating scope: 사용자 방법/연도별 특성화계수·범주별 합산; LCA 인증 아님
    Equations / numerical basis: impact_category=sum(inventory*characterization_factor)
    Required inputs: inventory, characterization_source, characterization_factors.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);inventory=r.mapping('inventory');source=r.text('characterization_source');totals={};terms=[]
    for raw in rows(r,'characterization_factors'):
        s=Inputs(raw);flow=s.text('flow');category=s.text('category');denominator=s.text('inventory_unit');unit=s.text('impact_unit');factor=s.number('factor',nonnegative=True);s.finish()
        if flow not in inventory:raise DesignError('특성화 대상 인벤토리 항목이 없습니다.')
        q=Inputs(inventory[flow]);amount=q.number('value',nonnegative=True);actual=q.text('unit');q.finish()
        if actual!=denominator:raise DesignError('인벤토리와 특성화계수 분모 단위가 다릅니다.')
        if category in totals and totals[category]['unit']!=unit:raise DesignError('동일 영향 범주의 결과 단위가 다릅니다.')
        impact=product(amount,factor);totals.setdefault(category,dict(value=0,unit=unit))['value']+=impact;terms.append(dict(flow=flow,category=category,impact=impact,unit=unit))
    unique([(t['flow'],t['category']) for t in terms])
    return r.result(dict(impacts=totals,contributions=terms,characterization_source=source),{},assumptions=['사용자 인벤토리×방법/연도별 특성화계수; 영향 범주별 합산','서로 다른 범주를 임의 합산/가중하지 않음; 누락 인벤토리·시스템 경계·공급망 데이터와 ISO LCA 검토 별도'])


def environment(data):
    """Model: 온실가스·폐수·폐기물·용수 부하 (environment.inventory).
    
    Operating scope: 명시 경계·출처별 활동량; 전과정 LCA·허가 판정 별도
    Equations / numerical basis: emission=activity*factor; waste=stream*disposition
    Required inputs: annual_operating_hours, boundary, inventory_source, streams, activities, water_withdrawal_flow, water_consumption_fraction.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);hours=r.number('annual_operating_hours',positive=True);basis=r.text('boundary');source=r.text('inventory_source')
    if hours>8784:raise DesignError('연간 운전시간은 8784시간 이하여야 합니다.')
    totals={key:0.0 for key in ('product','air','wastewater','solid','recycle')};stream_rows=[];pollutants={}
    for raw in rows(r,'streams'):
        s=Inputs(raw);tag=s.text('tag');flow=s.q('mass_flow','mass_flow',nonnegative=True);fractions=s.mapping('disposition');species=s.mapping('pollutant_mass_fractions',{})
        if set(fractions)!=set(totals):raise DesignError('제품·대기·폐수·고형폐기물·회수의 5개 처분 비율을 지정하세요.')
        f=Inputs(fractions);fractions={key:f.fraction(key) for key in totals};f.finish()
        if abs(math.fsum(fractions.values())-1)>1e-9:raise DesignError('스트림별 처분 비율의 합은 1이어야 합니다.')
        sp=Inputs(species);species={key:sp.fraction(key) for key in species};sp.finish()
        if math.fsum(species.values())>1+1e-9:raise DesignError('오염물질 질량분율 합은 1 이하여야 합니다.')
        s.finish();annual=product(flow,hours,3600)
        for key,fraction in fractions.items():totals[key]+=product(annual,fraction)
        for name,fraction in species.items():
            for destination in ('air','wastewater','solid'):
                key=destination+'/'+name;pollutants[key]=pollutants.get(key,0)+product(annual,fractions[destination],fraction)
        stream_rows.append(dict(tag=tag,annual_mass_kg=annual,disposition=fractions))
    unique([s['tag'] for s in stream_rows]);emissions=[];scopes={k:0.0 for k in ('scope1','scope2','scope3')}
    for raw in rows(r,'activities'):
        s=Inputs(raw);name=s.text('name');scope=s.choice('scope',tuple(scopes));quantity=s.number('annual_quantity',nonnegative=True);unit=s.text('activity_unit');factor=s.number('kg_CO2e_per_unit',nonnegative=True);reference=s.text('factor_source');s.finish()
        kg=product(quantity,factor);scopes[scope]+=kg;emissions.append(dict(name=name,scope=scope,quantity=quantity,activity_unit=unit,factor=factor,kg_CO2e=kg,source=reference))
    unique([e['name'] for e in emissions]);withdrawal=r.q('water_withdrawal_flow','volume_flow',nonnegative=True);consume=r.fraction('water_consumption_fraction')
    water=product(withdrawal,hours,3600);co2=math.fsum(scopes.values());production=totals['product']
    return r.result(dict(annual_disposition_kg=totals,annual_pollutants_kg=pollutants,annual_scope_CO2e_kg=scopes,annual_CO2e=co2,annual_water_withdrawal=water,annual_water_consumption=water*consume,
                         CO2e_per_kg_product=co2/production if production else None,streams=stream_rows,emission_activities=emissions,boundary=basis,inventory_source=source),
                    dict(annual_CO2e='kg CO2e/year',annual_water_withdrawal='m3/year',annual_water_consumption='m3/year',CO2e_per_kg_product='kg CO2e/kg'),
                    assumptions=['사용자 활동량×동일 단위 기준의 배출계수; 지정 경계만 포함',
                                 '기체 제품은 자동 대기 배출로 간주하지 않음; 처분 비율로 구분','계수·GWP·연도·지역·공급원은 factor_source에 명시; 법적 배출 적합 판정이나 전과정 LCA 인증 아님','냉각수 순환량과 취수·소비량을 구분; 대기/폐수의 오염물질 부하는 처리 후 환경 유입 예측과 구분'])


def process(data):
    """Model: 공정 연계 경제성·환경성 종합 평가 (assessment.process).
    
    Operating scope: 명시 견적·단가·처분·배출계수·경계; 가정 예비 평가
    Equations / numerical basis: process -> utilities -> CAPEX/OPEX/revenue -> NPV/IRR + inventory
    Required inputs: process_metrics, basis, process_source.
    Optional inputs: none.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r=Inputs(data);metrics=r.mapping('process_metrics');basis=r.mapping('basis');origin=r.text('process_source')
    b=Inputs(basis);code=currency(b);hours=b.number('annual_operating_hours',positive=True);years=b.integer('project_years',minimum=1)
    discount=b.number('discount_rate');tax=b.fraction('tax_rate');source=b.text('cost_and_factor_source');date=b.text('basis_date')
    if hours>8784:raise DesignError('연간 운전시간 범위 초과')
    def metric(key,dimension):
        if key not in metrics:raise DesignError('공정 결과가 누락되었습니다: '+key)
        value=to_si(metrics[key],dimension,key)
        if value<0:raise DesignError('평가에 사용하는 공정량은 음수일 수 없습니다: '+key)
        return value
    latent=b.q('steam_specific_energy','specific_energy',positive=True);cp=b.q('cooling_water_heat_capacity','heat_capacity',positive=True);rise=b.q('cooling_water_temperature_rise','temperature_difference',positive=True)
    heat=metric('reboiler_duty','power');cold=metric('condenser_duty','power');hot=metric('hot_water_duty','power');electric=metric('electric_power','power')
    auxiliary=b.q('auxiliary_electric_power','power',nonnegative=True);makeup=b.fraction('cooling_water_makeup_fraction');water_density=b.q('water_density','density',positive=True)
    consumption=b.fraction('water_consumption_fraction');steam=heat/latent;cooling=cold/(cp*rise);water=product(cooling,makeup,denominators=(water_density,))
    steam_kg=product(steam,hours,3600);hot_gj=product(hot,hours,3600/1e9);electric_kwh=product(electric+auxiliary,hours,1/1000);water_m3=product(water,hours,3600)
    steam_price=b.money('steam_price_per_kg',code+'/kg',nonnegative=True);electric_price=b.money('electricity_price_per_kWh',code+'/kWh',nonnegative=True)
    hot_price=b.money('hot_water_price_per_GJ',code+'/GJ',nonnegative=True);water_price=b.money('makeup_water_price_per_m3',code+'/m3',nonnegative=True)
    feed_price=b.money('feed_price_per_kg',code+'/kg',nonnegative=True);waste_price=b.money('waste_treatment_price_per_kg',code+'/kg',nonnegative=True)
    fixed=b.money('annual_fixed_operating_cost',code+'/year',nonnegative=True);working=b.money('working_capital',code,nonnegative=True)
    installation=b.number('installed_cost_factor',positive=True);contingency=b.fraction('contingency_fraction');carbon_price=b.money('carbon_price_per_tonne',code+'/tCO2e',nonnegative=True)
    quotes=rows(b,'equipment_costs',50);equipment_rows=[]
    for raw in quotes:
        s=Inputs(raw);tag=s.text('tag');key=s.text('capacity_metric');dimension=s.choice('capacity_dimension',('area','volume','power','mass_flow','volume_flow','mass','length'))
        capacity=metrics.get(key)
        if capacity is None:raise DesignError('장치 비용 용량 지표가 없습니다: '+key)
        reference=s.raw('reference_capacity');cost=s.money('reference_cost',code,positive=True);exponent=s.number('scaling_exponent',positive=True);quote_source=s.text('quote_source');s.finish()
        result=equipment(dict(capacity_dimension=dimension,capacity=capacity,reference_capacity=reference,scaling_exponent=exponent,base_currency=code,base_cost=cost,target_currency=code,basis_date=date,target_date=date,basis_note=quote_source))
        equipment_rows.append(dict(tag=tag,capacity_metric=key,purchase_cost=result['values']['total_purchase_cost'],quote_source=quote_source))
    unique([e['tag'] for e in equipment_rows]);purchase=math.fsum(e['purchase_cost'] for e in equipment_rows);capex=product(purchase,installation,1+contingency)
    dispositions=b.mapping('stream_disposition');prices=b.mapping('product_price_per_kg');minimum_purity=b.mapping('minimum_methanol_mass_fraction');stream_rows=[];revenue=0;quality=[]
    if set(dispositions)!={'GAS','LIQUID','BOTTOMS'} or set(prices)!=set(dispositions) or set(minimum_purity)!=set(dispositions):raise DesignError('GAS·LIQUID·BOTTOMS 각각 처분·판매가·판매 순도 기준이 필요합니다.')
    for tag,prefix in [('GAS','gas'),('LIQUID','liquid'),('BOTTOMS','bottoms')]:
        flow=metric(prefix+'_mass','mass_flow');purity=metric(prefix+'_methanol_mass_fraction','dimensionless')
        if purity>1:raise DesignError('공정 조성 범위 오류')
        f=Inputs(dispositions[tag]);fractions={k:f.fraction(k) for k in ('product','air','wastewater','solid','recycle')};f.finish()
        if abs(sum(fractions.values())-1)>1e-9:raise DesignError('처분 비율 합이 1이어야 합니다.')
        price_reader=Inputs({'price':prices[tag]});price=price_reader.money('price',code+'/kg',nonnegative=True)
        spec_reader=Inputs({'purity':minimum_purity[tag]});spec=spec_reader.fraction('purity');on_spec=purity>=spec
        if fractions['product'] and not on_spec:quality.append(tag+' 판매 순도 기준 미달: 해당 판매 수입 0')
        revenue+=product(flow,hours,3600,fractions['product'],price) if on_spec else 0
        stream_rows.append(dict(tag=tag,mass_flow={'value':flow,'unit':'kg/s'},disposition=fractions,pollutant_mass_fractions={'methanol':purity}))
    factors=b.mapping('emission_factors');activities=[]
    amounts={'electricity':(electric_kwh,'kWh','scope2'),'steam':(steam_kg,'kg','scope2'),'hot_water':(hot_gj,'GJ','scope2')}
    if set(factors)!=set(amounts):raise DesignError('전력·스팀·온수 배출계수와 출처가 필요합니다.')
    for key,(amount,unit,scope) in amounts.items():
        f=Inputs(factors[key]);factor=f.number('value',nonnegative=True);declared=f.text('unit');reference=f.text('source');f.finish()
        if declared!='kgCO2e/'+unit:raise DesignError(key+': 배출계수 단위가 다릅니다.')
        activities.append(dict(name=key,scope=scope,annual_quantity=amount,activity_unit=unit,kg_CO2e_per_unit=factor,factor_source=reference))
    extra=b.array('additional_emission_activities',[],nonempty=False);activities+=extra
    env=environment(dict(annual_operating_hours=hours,boundary='공정 출구 처분과 구매 전력·스팀·온수 및 명시한 추가 활동; 공급망 전체 LCA 별도',inventory_source=source,streams=stream_rows,activities=activities,water_withdrawal_flow={'value':water,'unit':'m3/s'},water_consumption_fraction=consumption))
    e=env['values'];waste=e['annual_disposition_kg']['wastewater']+e['annual_disposition_kg']['solid']
    costs=dict(feed=product(metric('feed_mass','mass_flow'),hours,3600,feed_price),steam=product(steam_kg,steam_price),electricity=product(electric_kwh,electric_price),hot_water=product(hot_gj,hot_price),makeup_water=product(water_m3,water_price),waste_treatment=product(waste,waste_price),fixed=fixed,carbon=product(e['annual_CO2e'],carbon_price,1/1000))
    opex=math.fsum(costs.values());finance=project(dict(currency=code,project_years=years,initial_capital=capex,working_capital=working,annual_revenue=revenue,annual_operating_cost=opex,discount_rate=discount,tax_rate=tax))
    b.finish();f=finance['values'];production=e['annual_disposition_kg']['product']
    values=dict(purchase_cost=purchase,initial_capital=capex,annual_operating_cost=opex,annual_revenue=revenue,annual_operating_margin=revenue-opex,npv=f['npv'],irr=f['irr'],payback_years=f['payback_years'],annual_CO2e=e['annual_CO2e'],CO2e_per_kg_product=e['CO2e_per_kg_product'],annual_water_withdrawal=water_m3,annual_water_consumption=e['annual_water_consumption'],annual_waste_mass=waste,annual_air_mass=e['annual_disposition_kg']['air'],annual_product_mass=production,operating_cost_per_kg_product=opex/production if production else None,annual_cost_breakdown=costs,equipment_costs=equipment_rows,environmental_inventory=e,cash_flow_schedule=f['schedule'],project_cash_flows=f['project_cash_flows'],basis_source=source,process_source=origin,basis_date=date)
    units={k:code for k in ('purchase_cost','initial_capital','npv')};units.update({k:code+'/year' for k in ('annual_operating_cost','annual_revenue','annual_operating_margin')});units.update(irr='1',payback_years='year',annual_CO2e='kg CO2e/year',CO2e_per_kg_product='kg CO2e/kg',annual_water_withdrawal='m3/year',annual_water_consumption='m3/year',annual_waste_mass='kg/year',annual_air_mass='kg/year',annual_product_mass='kg/year',operating_cost_per_kg_product=code+'/kg')
    return r.result(values,units,warnings=quality+finance['warnings'],checks={'product_quality_met':not quality},assumptions=['공급원별 비용/배출계수·설비 견적·설치계수는 사용자 입력; 현재 시장 가격 자동 조회 없음','계산된 스팀·온수 공급 열과 펌프 및 지정 보조 전력 포함; 장치 견적 목록의 범위는 입력 책임','냉각수 순환량×지정 보충률로 취수 산정; 배관/밸브 등 투자비는 설치계수 또는 견적에 포함해야 함','처분/판매 비율과 순도 기준 명시; 회수 제품의 재순환 공정은 자동 재수렴하지 않음','구매 에너지는 scope2로 분류; 현장 보일러는 추가 활동 및 경계 변경이 필요','가정 시나리오 경제성·환경성 평가이며 투자 수익·배출 허가·실제 성능 인증 아님'])
