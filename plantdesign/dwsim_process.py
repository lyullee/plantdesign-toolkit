"""One connected native DWSIM flowsheet, its topology, and independent balance audit."""
import copy
import html
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from .errors import DesignError
from .units import finite_number, to_si

PACKAGE=Path(__file__).parent
STREAMS=[('FEED','feed'),('PUMP-OUT','pumped'),('HX-OUT','heated'),('COL-FEED','column_feed'),
         ('DISTILLATE','distillate'),('FLASH-FEED','flash_feed'),('GAS','gas'),('LIQUID','liquid'),
         ('BOTTOMS','bottoms'),('HOT-IN','hot_in'),('HOT-OUT','hot_out')]
CONNECTIONS=[('FEED','P-101'),('P-101','PUMP-OUT'),('POWER','P-101'),('PUMP-OUT','E-101'),
    ('HOT-IN','E-101'),('E-101','HOT-OUT'),('E-101','HX-OUT'),('HX-OUT','V-101'),
    ('V-101','COL-FEED'),('COL-FEED','T-101'),('T-101','DISTILLATE'),('T-101','BOTTOMS'),
    ('DISTILLATE','V-102'),('V-102','FLASH-FEED'),('FLASH-FEED','S-101'),('S-101','GAS'),('S-101','LIQUID')]
CRITICAL_PORTS={('POWER','P-101'):(0,1),('PUMP-OUT','E-101'):(0,1),('HOT-IN','E-101'):(0,0),
                ('E-101','HOT-OUT'):(0,0),('E-101','HX-OUT'):(1,0),('S-101','GAS'):(0,0),('S-101','LIQUID'):(1,0)}


def read_topology(path):
    root=ET.parse(path).getroot()
    names={o.findtext('Name') for o in root.findall('./SimulationObjects/SimulationObject')}
    graphics=[o for o in root.findall('./GraphicObjects/GraphicObject') if o.findtext('Name') in names]
    mapping={o.findtext('Name'):o.findtext('Tag') for o in graphics}
    if len(set(mapping.values()))!=len(graphics):raise DesignError('공정 객체 태그가 중복되었습니다.')
    nodes=[{'id':o.findtext('Tag'),'object_id':o.findtext('Name'),'kind':o.findtext('ObjectType'),
            'x':float(o.findtext('X','0')),'y':float(o.findtext('Y','0')),'calculated':False} for o in graphics]
    edges=[]
    for obj in graphics:
        for port,connector in enumerate(obj.findall('./InputConnectors/Connector')):
            if connector.get('IsAttached')=='true':
                source=connector.get('AttachedFromObjID')
                if source not in mapping:raise DesignError('공정 연결의 출발 객체를 찾을 수 없습니다.')
                edges.append({'from':mapping[source],'to':obj.findtext('Tag'),
                              'from_port':int(connector.get('AttachedFromConnIndex','0')),'to_port':port})
    return {'nodes':nodes,'edges':edges,'mode':'saved_model'}


def validate_topology(graph, *, solved=False):
    validate_graph_shape(graph)
    nodes={n['id']:n for n in graph['nodes']}
    actual={(e['from'],e['to']) for e in graph['edges']}
    missing=set(CONNECTIONS)-actual
    if missing or len(nodes)!=18 or len(graph['edges'])!=17:
        raise DesignError('통합 공정의 연결이 정의와 일치하지 않습니다.',details={'missing_connections':sorted(missing)})
    for edge in graph['edges']:
        expected=CRITICAL_PORTS.get((edge['from'],edge['to']))
        if expected is not None and (edge['from_port'],edge['to_port'])!=expected:
            raise DesignError('열교환기·분리기·에너지 연결 포트가 일치하지 않습니다.',details=edge)
    if solved and any(not n.get('calculated') or n.get('error') for n in nodes.values()):
        raise DesignError('모든 공정 객체의 계산 완료를 확인하지 못했습니다.')
    return graph


def validate_graph_shape(graph):
    if not isinstance(graph,dict) or set(graph)!={'nodes','edges','mode'} or graph['mode'] not in ('saved_model','solved'):
        raise DesignError('공정 연결 정보 형식을 확인하세요.')
    if not isinstance(graph['nodes'],list) or not 1<=len(graph['nodes'])<=200 or not isinstance(graph['edges'],list) or len(graph['edges'])>400:
        raise DesignError('공정 객체·연결 개수를 확인하세요.')
    ids=set();objects=set()
    for node in graph['nodes']:
        if not isinstance(node,dict) or set(node)-{'id','object_id','kind','x','y','calculated','error'} or not {'id','object_id','kind','x','y','calculated'}<=set(node):
            raise DesignError('공정 객체 형식을 확인하세요.')
        for key in ('id','object_id','kind'):
            if not isinstance(node[key],str) or not node[key].strip():raise DesignError('공정 객체 식별정보가 필요합니다.')
        if node['id'] in ids or node['object_id'] in objects:raise DesignError('공정 객체 식별정보가 중복되었습니다.')
        ids.add(node['id']);objects.add(node['object_id'])
        finite_number(node['x']);finite_number(node['y'])
        if not isinstance(node['calculated'],bool) or ('error' in node and not isinstance(node['error'],str)):
            raise DesignError('공정 객체 계산 상태를 확인하세요.')
    seen=set()
    for edge in graph['edges']:
        if not isinstance(edge,dict) or set(edge)!={'from','to','from_port','to_port'}:
            raise DesignError('공정 연결 형식을 확인하세요.')
        if not isinstance(edge['from'],str) or not isinstance(edge['to'],str) or edge['from'] not in ids or edge['to'] not in ids:
            raise DesignError('공정 연결 객체를 찾을 수 없습니다.')
        for key in ('from_port','to_port'):
            if isinstance(edge[key],bool) or not isinstance(edge[key],int) or not 0<=edge[key]<=64:raise DesignError('공정 연결 포트가 잘못되었습니다.')
        identity=(edge['from'],edge['to'],edge['from_port'],edge['to_port'])
        if identity in seen:raise DesignError('공정 연결이 중복되었습니다.')
        seen.add(identity)
    return graph


def process_preset():
    preset=json.loads((PACKAGE/'dwsim_process.json').read_text(encoding='utf-8'))
    preset['topology']=validate_topology(read_topology(PACKAGE/preset['model']))
    return preset


def enrich_process(snapshot,preset):
    result=copy.deepcopy(snapshot);validate_topology(result.get('flowsheet'),solved=True)
    v=result['values'];checks=[]
    def q(key,dim):return to_si(v[key],dim,key)
    def m(s):return q(s+'_mass','mass_flow')
    def h(s):return q(s+'_enthalpy','specific_energy')
    def power(s):return m(s)*h(s)
    def add(key,value,unit):v[key]={'value':finite_number(value,key),'unit':unit}
    def check(name,residual,scale,unit,tolerance=1e-5):
        relative=abs(residual)/max(abs(scale),1e-12)
        checks.append({'name':name,'residual':finite_number(residual),'unit':unit,
                       'relative_residual':relative,'relative_tolerance':tolerance,'passed':relative<=tolerance})
    reb=abs(q('reboiler_raw','power'));cond=abs(q('condenser_raw','power'));shaft=q('shaft_power','power')
    add('reboiler_duty',reb,'W');add('condenser_duty',cond,'W');add('electric_power',shaft/.9,'W')
    add('hot_water_duty',power('hot_in')-power('hot_out'),'W')
    residual=m('feed')-m('bottoms')-m('gas')-m('liquid')
    add('mass_balance_residual',residual,'kg/s');check('전체 공정 질량',residual,m('feed'),'kg/s')
    for compound in ('methanol','water'):
        def component(s):return m(s)*q(s+'_'+compound+'_mass_fraction','dimensionless')
        residual=component('feed')-component('bottoms')-component('gas')-component('liquid')
        add(compound+'_balance_residual',residual,'kg/s');check(compound+' 성분 질량',residual,component('feed'),'kg/s')
    energy=power('feed')+power('hot_in')+shaft+reb-cond-power('bottoms')-power('gas')-power('liquid')-power('hot_out')
    add('energy_balance_residual',energy,'W');check('전체 공정 에너지 (온수 경계 포함)',energy,max(reb,cond),'W')
    for name,source,targets,work in [('펌프','feed',['pumped'],shaft),('예열기 공정측','pumped',['heated'],None),
        ('공급 감압밸브','heated',['column_feed'],0),('증류탑','column_feed',['distillate','bottoms'],reb-cond),
        ('제품 감압밸브','distillate',['flash_feed'],0),('기액 분리기','flash_feed',['gas','liquid'],0)]:
        check(name+' 질량',m(source)-sum(m(s) for s in targets),m(source),'kg/s')
        if work is not None:
            residual=power(source)+work-sum(power(s) for s in targets)
            scale=abs(work) if name=='펌프' else max(abs(power(source)),abs(work),1)
            check(name+' 에너지',residual,scale,'W')
    check('예열기 양측 에너지',power('hot_in')+power('pumped')-power('hot_out')-power('heated'),
          max(abs(q('heat_duty','power')),1),'W')
    check('온수 질량',m('hot_in')-m('hot_out'),m('hot_in'),'kg/s')
    result.setdefault('configuration',{})['process_audit']={'checks':checks,'assumptions':preset['assumptions'],
        'boundary':'FEED + HOT-IN + pump shaft + reboiler heat = BOTTOMS + GAS + LIQUID + HOT-OUT + condenser heat',
        'passed':all(c['passed'] for c in checks)}
    result['configuration']['adapter']={'preset_id':preset['id'],'assumptions':preset['assumptions']}
    result['warnings']=list(result.get('warnings',[]))+preset['assumptions']
    if not all(c['passed'] for c in checks):
        raise DesignError('통합 공정의 물질·에너지 수지 허용오차를 초과했습니다.',code='process_balance_failed',
                          details={'checks':checks})
    return result


def report_section(item,preset):
    snapshot=item['snapshot'];graph=validate_topology(snapshot['flowsheet'],solved=True)
    esc=lambda value:html.escape(str(value))
    out='<h3>하나의 DWSIM 공정 · 실제 연결</h3><p>18개 객체 · 17개 연결. 펌프 → 온수 예열 → 공급 감압 → 증류 → 제품 감압 → 기액 분리.</p>'
    out+='<table><tr><th>출발</th><th>출발 포트</th><th>도착</th><th>도착 포트</th></tr>'
    out+=''.join('<tr>'+''.join('<td>'+esc(edge[k])+'</td>' for k in ('from','from_port','to','to_port'))+'</tr>' for edge in graph['edges'])+'</table>'
    out+='<h3>전체 스트림 상태</h3><table><tr><th>태그</th><th>kg/s</th><th>K</th><th>Pa</th><th>비엔탈피·단위</th></tr>'
    for stream in preset['streams']:
        values=snapshot['values'];prefix=stream['prefix']
        cells=[stream['tag'],values[prefix+'_mass']['value'],values[prefix+'_temperature']['value'],
               values[prefix+'_pressure']['value'],str(values[prefix+'_enthalpy']['value'])+' '+values[prefix+'_enthalpy']['unit']]
        out+='<tr>'+''.join('<td>'+esc(c)+'</td>' for c in cells)+'</tr>'
    out+='</table><h3>성분·전체·장치별 수지 검증</h3><table><tr><th>검사</th><th>잔차</th><th>단위</th><th>상대 잔차</th><th>허용오차</th><th>판정</th></tr>'
    for check in snapshot['configuration']['process_audit']['checks']:
        out+='<tr>'+''.join('<td>'+esc(check[k])+'</td>' for k in ('name','residual','unit','relative_residual','relative_tolerance','passed'))+'</tr>'
    return out+'</table><details><summary>원본 엔진·파생 결과와 출처</summary><pre>'+esc(json.dumps(item,ensure_ascii=False,indent=2))+'</pre></details>'
