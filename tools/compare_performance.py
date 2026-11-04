"""Compare archived benchmark measurements and independently compare their first design results."""
import argparse
import html
import json
import sqlite3
from contextlib import closing
from pathlib import Path


def main():
    p=argparse.ArgumentParser()
    p.add_argument('before',type=Path)
    p.add_argument('after',type=Path)
    args=p.parse_args()
    before=args.before.resolve(); after=args.after.resolve()
    a=json.loads((before/'results.json').read_text(encoding='utf-8'))
    b=json.loads((after/'results.json').read_text(encoding='utf-8'))
    for item in (a,b):
        item['source_sha256']={key.replace('\\','/'):value for key,value in item['source_sha256'].items()}
    old={x['name']:x for x in a['measurements']}
    rows=[]
    for current in b['measurements']:
        previous=old[current['name']]
        rows.append(dict(name=current['name'],before_ms=previous['median_ms'],after_ms=current['median_ms'],
            reduction_percent=(1-current['median_ms']/previous['median_ms'])*100,speedup=previous['median_ms']/current['median_ms'],
            before_n=previous['n'],after_n=current['n']))
    def initial_results(folder):
        with closing(sqlite3.connect(f'file:{(folder/"benchmark.sqlite3").as_posix()}?mode=ro',uri=True)) as con:
            workflow=con.execute('SELECT workflow_id FROM plan_run ORDER BY created_at,id LIMIT 1').fetchone()[0]
            records=con.execute('SELECT step_id,method_slug,result_json FROM calculation_run WHERE workflow_id=?',(workflow,)).fetchall()
        return {key:dict(method=method,**{field:json.loads(result)[field] for field in ('values','units','normalized_inputs','checks','warnings')}) for key,method,result in records}
    initial_a=initial_results(before); initial_b=initial_results(after)
    assert initial_a==initial_b, 'Calculated results differ between the two measured versions'
    numerical_sources=[k for k in a['source_sha256'] if k.replace('\\','/').startswith('plantdesign/calculations/')]
    unchanged_formulas=all(a['source_sha256'][k]==b['source_sha256'].get(k) for k in numerical_sources)
    unchanged_input=a['source_sha256']['examples/integrated_project.json']==b['source_sha256']['examples/integrated_project.json']
    assert unchanged_formulas and unchanged_input
    report=dict(before_version=a['version'],after_version=b['version'],before_folder=str(before),after_folder=str(after),measurements=rows,
        connections=dict(before=a['instrumentation'],after=b['instrumentation']),concurrency=dict(before=a['concurrency'],after=b['concurrency']),
        correctness=dict(identical_initial_step_results=len(initial_a),compared_fields=['method','values','units','normalized_inputs','checks','warnings'],
            calculation_source_files_identical=unchanged_formulas,example_input_identical=unchanged_input),
        notes=['동일 PC·Python·예제·반복 횟수의 두 실행 비교. 측정 시각이 다르고 OS 캐시·다른 프로그램 부하는 통제하지 않음.',
               '연결 계측은 실제 새 연결만 집계하도록 세션 지원에 맞췄으며 시간 측정 작업량은 동일함.',
               '일반 단계 이력·결과·출처 저장과 결과 해시 검증은 유지. 결과의 중복 저장 제거 또는 스키마 변경은 하지 않음.',
               '14단계는 계산/재사용 모두 약 50ms로 비슷함. 37개 방법은 재사용이 약 73ms, 강제 계산 약 133ms.',
               '초기화·CLI·읽기 API 등 모든 경로의 성능이 개선된 것은 아님. 소수 표본의 차이를 일반화하지 않음.'])
    (after/'comparison.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    esc=lambda x:html.escape(str(x))
    body='<html lang="ko"><meta charset="utf-8"><title>DB·결과 재사용 성능 개선 비교</title><style>body{font:15px/1.65 sans-serif;max-width:1150px;margin:30px auto;padding:0 20px;color:#172536}table{border-collapse:collapse;width:100%}th,td{border:1px solid #bbb;padding:8px;text-align:left}h1,h2{color:#143e68}pre{white-space:pre-wrap}</style><h1>DB·결과 재사용 성능 개선 비교</h1>'
    body+=f'<p>v{esc(a["version"])} → v{esc(b["version"])}. 14단계 최초 실행의 수치·단위·정규화 입력·판정·경고가 모두 일치합니다.</p>'
    body+='<p>작업별 연결 재사용(ContextVar), 단계별 짧은 트랜잭션, 캐시 결과의 완료 이력 단일 INSERT를 적용했습니다. 캐시의 케이스·방법·버전·계산 지문·결과 해시 검사와 새 실행 ID·선행 실행 ID 기록을 유지합니다.</p>'
    body+='<h2>중앙값 비교</h2><table><tr><th>항목</th><th>이전 ms</th><th>개선 후 ms</th><th>감소율 %</th><th>배속</th></tr>'+''.join(f'<tr><td>{esc(x["name"])}</td><td>{x["before_ms"]:.3f}</td><td>{x["after_ms"]:.3f}</td><td>{x["reduction_percent"]:.1f}</td><td>{x["speedup"]:.2f}</td></tr>' for x in rows)+'</table>'
    for title,data in [('DB 연결·Python 할당량',report['connections']),('제한된 동시 요청',report['concurrency']),('결과 일치 검사',report['correctness']),('측정 조건·남은 한계',report['notes'])]:
        body+='<h2>'+esc(title)+'</h2><pre>'+esc(json.dumps(data,ensure_ascii=False,indent=2))+'</pre>'
    body+='<p><a href="results.json">개선 후 원시 측정값</a> · <a href="comparison.json">비교 JSON</a> · <a href="profile.txt">개선 후 호출 프로파일</a></p></html>'
    (after/'comparison_report.html').write_text(body,encoding='utf-8')
    print(json.dumps(dict(report=str(after/'comparison_report.html'),correctness=report['correctness'],key_measurements=[x for x in rows if x['name'] in ('14-step force','14-step reuse','37-method forced plan','37-method reused plan','3 scenarios plus baseline')]),ensure_ascii=True,indent=2))


if __name__=='__main__': main()
