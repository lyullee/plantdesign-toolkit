"""Trace every original source-catalog family to code, public routes, and explicit scope."""
import hashlib
import html
import json
from pathlib import Path
import re
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from plantdesign.registry import METHODS

FOUNDATIONS={
 'F01':['service.py: projects/cases, basis/revisions, audit; integration.py: case snapshots'],
 'F03':['service.py: chemicals/properties, dataset_version, provenance; properties.interpolate; DWSIM property packages'],
 'F04':['registry.py: method equations/units/scope/version; reference-data calculation_rule/cost_correlation; source provenance'],
 'F05':['service.py: equipment/streams/connections; workflow.py DAG; dwsim_process.py native topology/ports'],
 'S07':['reports.py: HTML calculation reports; design_packages.py: input/result/source manifests; document revisions']}
LIMITATIONS={
 'F03':'자체 범용 EOS 개발·전체 물성 DB 검증은 아님. 사용자 물성/보간 및 선택한 DWSIM 패키지 연결.',
 'P01':'단일 반응물 선형 재순환 해석해와 전환율 반응 수지. 범용 비선형 재순환망 자동 합성은 제외.',
 'P03':'제공 K값과 선택한 DWSIM 열역학 모델. 모든 유체계의 실험적 물성 검증은 제외.',
 'P05':'일정 CP 및 구간별 CP·등온 잠열의 목표·복합곡선·캐스케이드 구현. 유틸리티 온도별 공급 제약과 열교환망 상세 합성/면적 최적화는 별도.',
 'P07':'사전 정의 대안의 제약·점수·Pareto 비교. 범용 공정 자동 합성 제외.',
 'E01':'정상 단상 비압축성 압손과 제공 설치비 후보의 경제 관경. 압축성·2상 제외.',
 'E02':'제공 단조 Q-H 곡선과 시스템 교점. 곡선 외삽·제조사 모델 자동 선정 제외.',
 'E06':'문헌 박육 내압 원통/2:1 타원 헤드·중량 예비 계산. 입력 코드/판본은 근거 기록이며 최신 규격 전체의 구현·적합 판정·인증 아님. 외압/지지/노즐/피로/좌굴 등 별도.',
 'E07':'지정 U·LMTD 면적 및 오염저항·향류/병류 ε-NTU 출구온도/부하/엔트로피, DWSIM UA 성능. 상변화 ε-NTU·쉘/튜브 상세 구조·압손 연성은 별도.',
 'E09':'등온 CSTR/PFR/배치 및 Arrhenius·반응열·냉각의 단일 반응 비등온 PFR/배치 적응 적분. 다중 반응/촉매/강성·안전 폭주 인증은 별도.',
 'E11':'비포밍·지정 Souders-Brown 계수 또는 Stokes 액적; 실제 내장물/형상/동반비 검증 별도.',
 'E15':'단일 용질 Langmuir, 지정 투과도/배제율 막, 지정 등가 작업용량 수지. 경쟁 흡착·오염·파과·재생 실험 별도.',
 'E19':'무수 순수 결정·평형 용해도·용매만 증발. 수화물·입도 분포·결정화 동역학 제외.',
 'C01':'사용자 기준 견적·용량지수·적용 범위. 교재의 과거 가격을 현재 시장가로 사용하지 않음.',
 'C05':'OAT·독립 분포 및 Gaussian copula 잠재 상관의 단가/배출계수 경제환경 연성 표본 분석. 고정 공정 스냅샷이며 시장 분포/상관 실측 검증·운전조건별 물리 재수렴은 별도.',
 'C06':'단일변수 및 1~4변수·2500개 유한 조합의 제약 탐색. 연속/다변수 전역 최적성 증명은 제외.',
 'S03':'사용자 HAZOP/FMEA 기록·조치·담당·종결 근거·RPN. 자동 위험 발견·SIL·허용 위험 판정 제외.',
 'S04':'사용자 부하·계수의 단상 오리피스 면적. 코드별 인증 용량/최종 선정, 2상/반응폭주 제외.',
 'S05':'처분별 질량·오염부하·활동량 배출계수·용수·처리단계·완전혼합 수질/열·점음원 소음·지정 영향계수. 전과정 데이터 완비·확산/생태·법적 허가·ISO LCA 인증 별도.',
 'S06':'지정 기준의 입지 점수·2D 이격/배관거리. 3D CAD·구조/소방/법정 배치 승인 제외.'}


def main():
    catalog=json.loads((ROOT/'analysis/module_catalog.json').read_text(encoding='utf-8'));records=[]
    for module in catalog['modules']:
        methods=[m for m in METHODS.values() if module['id'] in m.module_ids]
        implemented=bool(methods) or module['id'] in FOUNDATIONS
        item=dict(id=module['id'],name=module['name'],initial_scope=module['initial_scope'],sources=module['sources'],
                  status='initial_scope_implemented' if implemented else 'missing',methods=[m.slug for m in methods],
                  code=[str(Path('plantdesign/calculations')/(m.handler.__module__.split('.')[-1]+'.py')) for m in methods],
                  foundation=FOUNDATIONS.get(module['id'],[]),implemented_scope=[m.scope for m in methods],
                  limits=LIMITATIONS.get(module['id'],'제공 데이터와 등록된 계산 방법의 scope·가정·적용 한계 내 예비설계. 실측/업체 자료 검증·전체 상세설계는 별도.'))
        records.append(item);module['implementation_scope']=dict(methods=item['methods'],foundation=item['foundation'],limits=item['limits'])
    assert not any(r['status']=='missing' for r in records)
    catalog['status']='44개 후보의 명시 초기 범위에 대한 구현 연결표 포함; 교재의 모든 상세식·코드/현장 검증 완료를 뜻하지 않음'
    for path in [ROOT/'analysis/module_catalog.json',ROOT/'plantdesign/module_catalog.json']:path.write_text(json.dumps(catalog,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    previous=json.loads((ROOT/'plantdesign/source_coverage.json').read_text(encoding='utf-8'))
    reviewed=previous.get('reviewed_pages',{}).copy()
    for name in ['source_gap_pages.txt','source_gap_supplement.txt','source_B_contents.txt','source_B_gap_pages.txt','stage4_source_notes.txt']:
        private=ROOT/'analysis'/name
        if private.is_file():
            text=private.read_text(encoding='utf-8');reviewed[name]=[int(p) for p in re.findall(r'=== (?:[AB] )?PDF PAGE (\d+) ===',text)]
    report=dict(scope='기존 두 원본의 44개 개발 후보 초기 범위와 주요 장·절 재대조. 0.9에서 잠열 핀치·ε-NTU·비등온 반응·다변수 탐색·상관 불확실성 추가. 모든 상세식/도표의 구현·검증 전수조사는 아님.',families=44,methods=len(METHODS),new_methods=len(METHODS)-37,
                documents={key:dict(title=value['title'],availability='Bibliographic reference only; original document not distributed.',sha256=previous['documents'][key].get('sha256')) for key,value in catalog['documents'].items()},
                reviewed_pages=reviewed,modules=records,supplemental_primary_sources=['https://www.epa.gov/climateleadership/ghg-emission-factors-hub','https://natural-resources.canada.ca/energy-efficiency/pinch-analysis','https://www.asme.org/certification-accreditation/boiler-and-pressure-vessel-certification','https://www.cantera.org/stable/reference/reactors/pfr.html','https://idaes-pse.readthedocs.io/en/stable/reference_guides/model_libraries/generic/unit_models/heat_exchanger_ntu.html'])
    for path in [ROOT/'analysis/source_coverage.json',ROOT/'plantdesign/source_coverage.json']:path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    esc=lambda v:html.escape(str(v));body='<!doctype html><html lang="ko"><meta charset="utf-8"><title>원본 대비 구현 범위</title><style>body{font:15px/1.7 sans-serif;max-width:1250px;margin:32px auto;padding:0 24px}table{border-collapse:collapse;width:100%}td,th{padding:10px;border:1px solid #ccc;vertical-align:top}td{overflow-wrap:anywhere}button{padding:10px}@media print{button{display:none}}</style><button onclick="window.print()">인쇄 / PDF 저장</button><h1>원본 대비 구현 범위</h1><p>'+esc(report['scope'])+'</p><p>44개 후보군 · '+str(len(METHODS))+'개 계산 방법 · 0.8 신규 25개와 0.9 고도화 5개. 관리 기능 5개는 계산 함수가 아닌 기존 DB/API/보고서 구현과 연결합니다. 표의 제한 범위를 함께 확인하세요.</p><table><tr><th>후보</th><th>원본 초기 범위/근거</th><th>실제 연결</th><th>한계</th></tr>'
    for row in records:body+='<tr><td>'+esc(row['id']+' '+row['name'])+'</td><td>'+esc(row['initial_scope'])+'<br>'+esc(json.dumps(row['sources'],ensure_ascii=False))+'</td><td>'+esc(', '.join(row['methods']+row['foundation']))+'</td><td>'+esc(row['limits'])+'</td></tr>'
    body+='</table><h2>보조 공식 자료</h2>'+''.join('<p><a href="'+html.escape(u)+'">'+html.escape(u)+'</a></p>' for u in report['supplemental_primary_sources'])+'</html>'
    for path in [ROOT/'analysis/source_coverage.html',ROOT/'plantdesign/source_coverage.html']:path.write_text(body,encoding='utf-8')
    print('Source coverage:',len(records),'families,',len(METHODS),'methods, missing: 0 (initial scope only)')


if __name__=='__main__':main()
