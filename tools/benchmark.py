"""Bounded local performance measurements; uses an isolated DB, never the operating DB."""
import argparse
import cProfile
import hashlib
import html
import io
import json
import math
import os
import platform
import pstats
import statistics
import subprocess
import sys
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from plantdesign import __version__
from plantdesign.database import Database
from plantdesign.service import DesignService
from plantdesign.integration import IntegrationService
from plantdesign.registry import METHODS, calculate
from tests.test_e2e import running_server


class MeasuredDB(Database):
    opened=0
    @contextmanager
    def connection(self):
        if self._active_connection.get() is None and self._session_connection.get() is None:
            self.opened+=1
        with super().connection() as con:
            yield con


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--rounds',type=int,default=5)
    args=parser.parse_args()
    if not 3<=args.rounds<=10:
        parser.error('rounds must be 3..10')
    folder=ROOT/'output/performance'/datetime.now(timezone(timedelta(hours=9))).strftime('%Y%m%d_%H%M%S')
    folder.mkdir(parents=True,exist_ok=False)
    rows=[]
    def measure(name,fn,count=None):
        samples=[]; cpus=[]; value=None
        for _ in range(count or args.rounds):
            cpu=time.process_time(); start=time.perf_counter(); value=fn()
            samples.append((time.perf_counter()-start)*1000); cpus.append((time.process_time()-cpu)*1000)
            if isinstance(value,dict) and 'status' in value and value['status']!='succeeded':
                raise RuntimeError(str(value.get('error',value['status'])))
        ordered=sorted(samples)
        rows.append(dict(name=name,n=len(samples),median_ms=statistics.median(samples),p95_observed_ms=ordered[math.ceil(.95*len(samples))-1],
                         min_ms=min(samples),max_ms=max(samples),median_cpu_ms=statistics.median(cpus),samples_ms=samples))
        return value
    def size():
        return sum(p.stat().st_size for p in folder.glob('benchmark.sqlite3*'))
    db=MeasuredDB(folder/'benchmark.sqlite3')
    measure('DB initialize new',db.initialize,1)
    measure('DB initialize existing',db.initialize)
    service=DesignService(db); integration=IntegrationService(service)
    blueprint=json.loads((ROOT/'examples/integrated_project.json').read_text(encoding='utf-8'))
    imported=measure('Import closed-loop project',lambda:integration.import_blueprint(blueprint),1)
    plan_id=imported['plan_id']
    first=measure('14-step first run',lambda:integration.run(plan_id),1)
    initial_size=size()
    # Interleave forced and cached runs to reduce ordering bias.
    paired=[]
    for _ in range(args.rounds):
        pair={}
        for mode,options in [('force',{'force':True}),('reuse',{})]:
            start=time.perf_counter(); result=integration.run(plan_id,options)
            pair[mode]=(time.perf_counter()-start)*1000
            assert result['status']=='succeeded'
            assert result['summary']['reused_count']==(14 if mode=='reuse' else 0)
        paired.append(pair)
    for mode in ('force','reuse'):
        samples=[p[mode] for p in paired]
        rows.append(dict(name='14-step '+mode,n=len(samples),median_ms=statistics.median(samples),p95_observed_ms=max(samples),min_ms=min(samples),max_ms=max(samples),samples_ms=samples))
    reuse_growth=(size()-initial_size)/(2*args.rounds)
    measure('Preview 14-step',lambda:integration.preview(plan_id))
    def changed():
        integration.run(plan_id)
        return integration.run(plan_id,{'parameters':{'head_margin':.2}})
    # Baseline reset is measured separately, outside the changed-run timing.
    change_samples=[]
    for _ in range(args.rounds):
        integration.run(plan_id)
        t=time.perf_counter(); changed_run=integration.run(plan_id,{'parameters':{'head_margin':.2}})
        change_samples.append((time.perf_counter()-t)*1000)
        assert changed_run['status']=='succeeded'
    rows.append(dict(name='14-step changed head margin',n=args.rounds,median_ms=statistics.median(change_samples),p95_observed_ms=max(change_samples),min_ms=min(change_samples),max_ms=max(change_samples),samples_ms=change_samples))
    scenarios=json.loads((ROOT/'examples/integrated_scenarios.json').read_text(encoding='utf-8'))
    measure('3 scenarios plus baseline',lambda:integration.scenarios(plan_id,scenarios),3)
    whole=integration.import_blueprint(json.loads((ROOT/'examples/integrated_all_modules.json').read_text(encoding='utf-8')))
    measure('37-method forced plan',lambda:integration.run(whole['plan_id'],{'force':True}),3)
    measure('37-method reused plan',lambda:integration.run(whole['plan_id']),3)
    for n in (1,16,64):
        plan=integration.create_plan(dict(case_id=imported['case_id'],name=f'Synthetic independent tanks {n}',
            steps=[dict(id=f't{i}',method='tank.size',inputs=dict(required_liquid_volume=8,working_fraction=.8)) for i in range(n)],
            outputs=dict(volume={'$ref':f't{n-1}#/values/total_gross_volume'})))
        measure(f'Synthetic {n}-step force',lambda:integration.run(plan['id'],{'force':True}),3)
        measure(f'Synthetic {n}-step reuse',lambda:integration.run(plan['id']),3)
    cases=json.loads((ROOT/'examples/stage2_inputs.json').read_text(encoding='utf-8'))
    cases.update({'thermal.circulation':json.loads((ROOT/'examples/circulation.json').read_text(encoding='utf-8'))})
    # Obtain effective SI inputs for every registered method from the successful 37-method plan.
    all_run=integration.run(whole['plan_id'])
    effective={r['method_slug']:r['result']['normalized_inputs'] for r in all_run['workflow']['runs']}
    # normalized inputs can contain optional normalization-only keys, so use the resolved stored inputs instead.
    effective={r['method_slug']:service.resolve_inputs(r['inputs'],[]) for r in all_run['workflow']['runs']}
    kernels=[]
    for slug,data in effective.items():
        for _ in range(3): calculate(slug,data)
        start=time.perf_counter()
        for _ in range(50): calculate(slug,data)
        kernels.append(dict(method=slug,mean_ms=(time.perf_counter()-start)*1000/50,repetitions=50))
    profile=cProfile.Profile(); before=db.opened
    profile.runcall(integration.run,plan_id,{'force':True})
    force_connections=db.opened-before
    profile.dump_stats(str(folder/'forced_run.prof'))
    buf=io.StringIO();pstats.Stats(profile,stream=buf).strip_dirs().sort_stats('cumulative').print_stats(35)
    (folder/'profile.txt').write_text(buf.getvalue(),encoding='utf-8')
    before=db.opened
    integration.run(plan_id)
    reuse_connections=db.opened-before
    tracemalloc.start(); integration.run(plan_id,{'force':True}); current,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    package=measure('Export new 14-step package',lambda:integration.export_package(first['id'],folder/'packages'),1)
    measure('Verify existing package',lambda:integration.export_package(first['id'],folder/'packages'))
    result_bytes=len(json.dumps(first,ensure_ascii=False).encode('utf-8'))
    package_bytes=sum(p.stat().st_size for p in Path(package['files']['directory']).iterdir())
    command=[sys.executable,'-m','plantdesign','--db',str(db.path),'design','preview',plan_id]
    def cli():
        process=subprocess.run(command,cwd=ROOT,capture_output=True,timeout=60)
        if process.returncode: raise RuntimeError(process.stderr.decode('utf-8'))
    measure('CLI preview including startup and init',cli,3)
    concurrency=[]
    with running_server(service) as server:
        base=f'http://127.0.0.1:{server.server_port}'
        def request(path,data=None):
            req=Request(base+path,json.dumps(data).encode() if data is not None else None,headers={'Content-Type':'application/json'})
            with urlopen(req,timeout=60) as response:
                return json.loads(response.read())
        measure('HTTP health',lambda:request('/health'))
        measure('HTTP get full 14-step result',lambda:request('/api/plan-runs/'+first['id']))
        measure('HTTP preview',lambda:request('/api/plans/'+plan_id+'/preview',{}))
        for workers in (1,4):
            def timed_get(_):
                start=time.perf_counter();request('/api/plan-runs/'+first['id']);return (time.perf_counter()-start)*1000
            start=time.perf_counter()
            with ThreadPoolExecutor(max_workers=workers) as pool: samples=list(pool.map(timed_get,range(12)))
            elapsed=time.perf_counter()-start
            concurrency.append(dict(kind='full-result reads',workers=workers,requests=12,elapsed_seconds=elapsed,requests_per_second=12/elapsed,median_ms=statistics.median(samples),max_ms=max(samples)))
        def write(_):
            start=time.perf_counter(); r=request('/api/plans/'+plan_id+'/run',{});assert r['status']=='succeeded';return (time.perf_counter()-start)*1000
        start=time.perf_counter()
        with ThreadPoolExecutor(max_workers=4) as pool: samples=list(pool.map(write,range(4)))
        concurrency.append(dict(kind='reused-plan writes',workers=4,requests=4,elapsed_seconds=time.perf_counter()-start,median_ms=statistics.median(samples),max_ms=max(samples)))
    with db.connection() as con:
        counts={table:con.execute('SELECT count(*) FROM '+table).fetchone()[0] for table in ('calculation_run','plan_run','workflow_run')}
    physics=json.loads((ROOT/'output/verification/physical_closed_loop_final/closed_loop_audits.json').read_text(encoding='utf-8'))
    report=dict(version=__version__,generated_at=datetime.now(timezone(timedelta(hours=9))).isoformat(),environment=dict(python=sys.version,platform=platform.platform(),processor=platform.processor(),logical_cpus=os.cpu_count()),
        measurements=rows,kernels=sorted(kernels,key=lambda x:x['mean_ms'],reverse=True),concurrency=concurrency,
        instrumentation=dict(forced_14step_connections=force_connections,reused_14step_connections=reuse_connections,forced_14step_python_allocation_peak_bytes=peak),
        storage=dict(db_and_wal_bytes=size(),mean_bytes_per_paired_run=reuse_growth,full_14step_result_json_bytes=result_bytes,package_bytes=package_bytes,record_counts=counts),
        cache=dict(paired_samples=paired,changed_computed=changed_run['summary']['computed_count'],changed_reused=changed_run['summary']['reused_count']),physical_operating_points=physics,
        limits=['ローカルPCの小規模測定。cold OS cache未制御、同時実行負荷未制御。','p95は少数サンプルの観測値でありSLA推定ではない。','Synthetic scaling uses independent tank calculations; it is not a 64-equipment physical flowsheet.','Memory is peak additional Python allocations under tracemalloc, not total process RAM.','Concurrent requests use one process, one local SQLite DB; this is not a sustained load capacity test.'],
        source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [*sorted((ROOT/'plantdesign').rglob('*.py')),Path(__file__),ROOT/'examples/integrated_project.json']})
    report['limits'][0]='로컬 PC 소규모 측정. OS 파일 캐시와 다른 프로그램의 부하는 통제하지 않음.'
    report['limits'][1]='p95는 소수 표본의 관측값이며 SLA나 장시간 부하 성능을 추정하지 않음.'
    (folder/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    esc=lambda x:html.escape(str(x))
    body='<html lang="ko"><meta charset="utf-8"><title>공장설계 성능 분석</title><style>body{font:15px/1.6 sans-serif;max-width:1150px;margin:30px auto}table{border-collapse:collapse;width:100%}td,th{border:1px solid #bbb;padding:8px}pre{white-space:pre-wrap}</style><h1>공장설계 성능 분석</h1>'
    body+='<p>'+esc(report['generated_at'])+' · '+esc(__version__)+'</p><h2>실행 시간</h2><table><tr><th>측정</th><th>표본</th><th>중앙값 ms</th><th>관측 p95 ms</th></tr>'+''.join(f'<tr><td>{esc(r["name"])}</td><td>{r["n"]}</td><td>{r["median_ms"]:.3f}</td><td>{r["p95_observed_ms"]:.3f}</td></tr>' for r in rows)+'</table>'
    for title,data in [('환경',report['environment']),('DB·메모리',report['instrumentation']),('저장량',report['storage']),('동시 요청',concurrency),('계산 커널',report['kernels']),('설계 부하 변화',physics),('측정 한계',report['limits'])]:
        body+='<h2>'+esc(title)+'</h2><pre>'+esc(json.dumps(data,ensure_ascii=False,indent=2))+'</pre>'
    body+='<p><a href="results.json">원시 측정값·소스 해시</a> · <a href="profile.txt">호출 병목 프로파일</a></p></html>'
    (folder/'performance_report.html').write_text(body,encoding='utf-8')
    print(json.dumps(dict(folder=str(folder),measurements=len(rows),instrumentation=report['instrumentation'],storage=report['storage'],kernels=report['kernels'][:5]),ensure_ascii=True,indent=2))


if __name__=='__main__': main()
