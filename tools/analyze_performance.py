"""Create an interpreted report from a completed isolated benchmark; no product edits."""
import argparse
import html
import json
import pstats
from pathlib import Path


def main():
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    args=p.parse_args()
    folder=args.folder.resolve()
    r=json.loads((folder/'results.json').read_text(encoding='utf-8'))
    m={x['name']:x for x in r['measurements']}
    force=m['14-step force']['median_ms']; reuse=m['14-step reuse']['median_ms']
    stats=pstats.Stats(str(folder/'forced_run.prof'))
    db_self=sum(v[2] for key,v in stats.stats.items() if any(name in key[2] for name in ("method 'execute' of 'sqlite3.Connection'", "method 'close' of 'sqlite3.Connection'", "method '__exit__' of 'sqlite3.Connection'", '_sqlite3.connect')))
    findings=[
        dict(priority='판정',title='현재 규모의 로컬 설계 검토에는 사용 가능한 응답시간',detail=f'14단계 강제 계산 중앙값 {force/1000:.3f}초, 37개 방법 강제 실행 {m["37-method forced plan"]["median_ms"]/1000:.3f}초, 3개 시나리오+기준 {m["3 scenarios plus baseline"]["median_ms"]/1000:.3f}초. 목표 SLA는 미지정이며 적합성은 작업 흐름 기준의 해석이다.'),
        dict(priority='높음',title='계산 결과 재사용이 현재 예제의 실행 시간을 줄이지 못함',detail=f'재사용 중앙값 {reuse/1000:.3f}초로 강제 계산보다 {(reuse/force-1)*100:.1f}% 길었다. 5회씩 force→reuse를 교대로 측정했으며 순서 편향을 완전히 제거한 실험은 아니다. 캐시는 계산 호출을 생략하지만 새 실행·근거 저장과 검증은 계속 수행한다.'),
        dict(priority='높음',title='SQLite 연결·SQL·커밋·닫기가 주요 병목',detail=f'14단계 프로파일 {stats.total_tt:.3f}초 중 SQLite 원시 호출의 자기 시간 합계 {db_self:.3f}초({100*db_self/stats.total_tt:.1f}%). 누적시간 중첩 합산을 피한 값이다. 강제 실행 연결 {r["instrumentation"]["forced_14step_connections"]}회, 재사용 {r["instrumentation"]["reused_14step_connections"]}회. 우선 작업 단위 연결 재사용과 짧은 저장 트랜잭션 묶음을 검토하되 스냅샷·실패 복구·감사 이력은 유지해야 한다.'),
        dict(priority='중간',title='재사용 검증·저장 구조와 변경 영향 추적의 개선 여지',detail=f'양정 여유 변경은 14개 중 {r["cache"]["changed_computed"]}개 계산·{r["cache"]["changed_reused"]}개 재사용, 중앙값 {m["14-step changed head margin"]["median_ms"]/1000:.3f}초. 현재는 선행 지문 변경이 후속 지문으로 전파되어 실제 숫자가 같은 출력도 보수적으로 재계산할 수 있다. 결과 값/단위/필수 근거 기준 변경 추적과 불변 결과의 중복 저장 절감을 검토할 수 있다.'),
        dict(priority='중간',title='동시 요청은 처리량과 지연을 함께 평가해야 함',detail='전체 결과 읽기 12건은 1·4개 작업자로, 재사용 실행 쓰기는 4건을 동시에 측정했다. 동시 쓰기의 지연이 늘어났다. 단일 프로세스·SQLite·짧은 표본이므로 최대 사용자 수나 지속 가능한 처리량으로 해석하지 않는다. 작업 큐와 비동기 실행 상태 조회가 향후 검토 대상이다.'),
        dict(priority='중간',title='CLI 반복 호출에는 시작 비용이 큼',detail=f'CLI preview(프로세스 시작·DB 초기화 포함) {m["CLI preview including startup and init"]["median_ms"]:.1f}ms에 비해 같은 기능의 실행 중 HTTP preview는 {m["HTTP preview"]["median_ms"]:.1f}ms. 구현 경로·직렬화량이 완전히 같지는 않지만 반복 자동화에는 상주 API나 한 프로세스 안에서의 일괄 호출이 유리하다.'),
        dict(priority='중간',title='이력 저장량은 재사용해도 증가함',detail=f'강제/재사용 10회에서 평균 약 {r["storage"]["mean_bytes_per_paired_run"]/1024:.1f}KiB/회 DB 파일 증가를 관측했다. 고정 14단계 기록량이 유지된다고 가정하면 1만 회에 약 {r["storage"]["mean_bytes_per_paired_run"]*10000/1024**3:.2f}GiB 추가라는 단순 외삽이며, 대규모 이력 부하는 실제 측정하지 않았다. 결과 공유·보존/보관 정책 검토가 필요하다.'),
        dict(priority='낮음',title='계산식 최적화는 DB 병목 다음 순위',detail=f'37개 방법의 샘플 중 가장 느린 것은 {r["kernels"][0]["method"]}, 평균 {r["kernels"][0]["mean_ms"]:.2f}ms였다. 입력 크기는 방법마다 다르며 각각 50회 반복했다. 민감도는 여러 경제성 계산을 포함하므로 단일 장치 계산과 같은 작업량이 아니다. 이 프로파일만으로 계산식 병렬화가 우선이라고 판단할 근거는 없다.'),
        dict(priority='운전 성능',title='유량 증가 시 펌프 부하가 유량보다 빠르게 증가',detail='가정한 순환계에서 유량 28.8/36/43.2 m3/h의 펌프 축동력은 약 0.153/0.291/0.494 kW, 냉각부하는 672.153/840.291/1008.494 kW, 냉각기 면적은 100.36/125.45/150.56 m2였다. 기준 대비 유량 +20%에서 축동력은 약 +69.8%다. 이는 고정 물성·저항의 예제 설계 부하이며 실제 장치 성능곡선이나 설치 설비의 운전 가능 범위를 입증하지 않는다.'),
        dict(priority='평가 한계',title='공장 전체 에너지 효율·실설비 성능은 현재 자료로 판정 불가',detail='가열 840kW와 펌프 축동력 약 0.291kW를 냉각으로 제거하는 폐회로 시험이다. 외부 10°C 냉각수와 90°C 온수/스팀 생산원의 에너지·동력, 실제 펌프 곡선과 U값이 없어 전체 소비전력·효율·경제성을 확정할 수 없다. 잉여 열 회수 가능성도 수요처·온도·시간대 자료가 있어야 평가할 수 있다.')]
    hardware=json.loads((folder/'hardware.json').read_text(encoding='utf-8-sig')) if (folder/'hardware.json').is_file() else r['environment']
    output=dict(findings=findings,cache_reuse_to_force_ratio=reuse/force,profile_sqlite_self_seconds=db_self,profile_total_seconds=stats.total_tt,
                limits=dict(max_steps_per_plan=64,max_scenarios_per_batch=20,max_http_request_bytes=1048576,max_list_page_size=1000,measured_db_record_counts=r['storage']['record_counts']),
                hardware_observed=hardware,
                evidence='results.json, profile.txt, forced_run.prof; hardware read through Win32_Processor/Win32_ComputerSystem')
    (folder/'analysis.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
    esc=lambda value:html.escape(str(value))
    body='<html lang="ko"><meta charset="utf-8"><title>공장설계 종합 성능 분석</title><style>body{font:15px/1.7 sans-serif;max-width:1100px;margin:30px auto;padding:0 20px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #bbb;padding:8px}pre{white-space:pre-wrap}h1,h2{color:#143e68}</style><h1>공장설계 종합 성능 분석</h1>'
    body+='<p>'+esc(r['generated_at'])+' · v'+esc(r['version'])+' · Python '+esc(r['environment']['python'].split()[0])+'</p><pre>'+esc(json.dumps(hardware,ensure_ascii=False,indent=2))+'</pre>'
    body+='<p>측정용 DB만 사용했으며 운영 코드의 최적화는 수행하지 않았습니다. 아래 시간은 이 PC와 예제 입력에 대한 관측값입니다.</p>'
    for item in findings:
        body+='<h2>'+esc(item['priority'])+' · '+esc(item['title'])+'</h2><p>'+esc(item['detail'])+'</p>'
    body+='<h2>시간 측정</h2><table><tr><th>항목</th><th>표본 수</th><th>중앙값 ms</th><th>최댓값 ms</th></tr>'+''.join(f'<tr><td>{esc(x["name"])}</td><td>{x["n"]}</td><td>{x["median_ms"]:.3f}</td><td>{x["max_ms"]:.3f}</td></tr>' for x in r['measurements'])+'</table>'
    for title,data in [('동시 요청',r['concurrency']),('저장량',r['storage']),('할당 메모리와 연결 수',r['instrumentation']),('측정 한계',r['limits']),('구현 상한과 시험 데이터 규모',output['limits'])]:
        body+='<h2>'+esc(title)+'</h2><pre>'+esc(json.dumps(data,ensure_ascii=False,indent=2))+'</pre>'
    body+='<p>메모리는 tracemalloc으로 별도 계측한 Python 추가 할당의 최고치입니다. 프로세스 전체 RAM 또는 누수 여부 측정값은 아닙니다. 표본 3~5회의 p95는 장시간 지연 분포를 대표하지 않습니다.</p><p><a href="performance_report.html">전체 원시 성능 보고서</a> · <a href="results.json">측정값·소스 해시</a> · <a href="profile.txt">호출 프로파일</a> · <a href="analysis.json">분석 JSON</a></p></html>'
    (folder/'analysis_report.html').write_text(body,encoding='utf-8')
    print(json.dumps({'report':str(folder/'analysis_report.html'),'reuse_ratio':reuse/force,'sqlite_profile_fraction':db_self/stats.total_tt},ensure_ascii=True))


if __name__=='__main__': main()
