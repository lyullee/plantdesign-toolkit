"""Build a wheel and test it in a new venv outside the source import path, offline."""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parents[1]

INSTALLED_CHECK=r'''
import io,json,sys,threading,hashlib
from pathlib import Path
from urllib.request import Request,urlopen
from wsgiref.simple_server import make_server,WSGIRequestHandler
import plantdesign
from plantdesign import sdk
from plantdesign.api import Application,ThreadedServer
from plantdesign.integration import IntegrationService
from plantdesign.dwsim_process import process_preset
root=Path(plantdesign.__file__).resolve().parent
assert root.is_relative_to(Path(sys.prefix).resolve()),str(root)
assert not (root/'web').exists() and not (root/'ui.py').exists()
assert len(sdk.catalog()['methods'])==67
samples={m['slug']:sdk.example(m['slug']) for m in sdk.methods()}
for slug,inputs in samples.items():assert sdk.calculate(slug,inputs)['values']
service=sdk.open_service('installed.sqlite3');integration=IntegrationService(service)
examples=json.loads((root/'api_examples.json').read_text(encoding='utf-8'))
created=integration.import_blueprint(examples['integrated'])
first=integration.run(created['plan_id'],{});assert first['status']=='succeeded'
second=integration.run(created['plan_id'],{});assert second['summary']['reused_count']==14
preset=process_preset();assert preset['id']=='integrated_process'
model_hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (root/'models').iterdir() if p.is_file()}
class Quiet(WSGIRequestHandler):
 def log_message(self,*args):pass
with make_server('127.0.0.1',0,Application(service),server_class=ThreadedServer,handler_class=Quiet) as server:
 thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
 base='http://127.0.0.1:'+str(server.server_port)
 try:
  for slug,inputs in samples.items():
   req=Request(base+'/api/calculations',json.dumps(dict(method=slug,inputs=inputs)).encode(),headers={'Content-Type':'application/json'})
   with urlopen(req,timeout=30) as response:
    run=json.load(response);assert response.status==201 and run['status']=='succeeded'
   with urlopen(base+'/api/runs/'+run['id'],timeout=30) as response:assert json.load(response)['id']==run['id']
  with urlopen(base+'/api/dwsim/presets',timeout=30) as response:assert any(p['id']=='integrated_process' for p in json.load(response)['items'])
 finally:
  server.shutdown();thread.join(5);assert not thread.is_alive()
print(json.dumps(dict(status='passed',version=plantdesign.__version__,import_path=str(root),
 pure_calculations=67,http_calculations=67,http_readbacks=67,integrated_steps=14,reused_steps=14,
 packaged_model_hashes=model_hashes,frontend_absent=True,preset_topology_loaded=True)))
'''


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--label',default='api_package_release');args=parser.parse_args()
    if not args.label.replace('_','').replace('-','').isalnum():parser.error('invalid label')
    folder=ROOT/'output/verification'/args.label
    folder.mkdir(parents=True,exist_ok=False)
    staging=folder/'source';staging.mkdir()
    shutil.copytree(ROOT/'plantdesign',staging/'plantdesign',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    for name in ('pyproject.toml','README.md','LICENSE','THIRD_PARTY_NOTICES.md'):
        shutil.copy2(ROOT/name,staging/name)
    logs=[]
    def run(command,cwd=folder):
        done=subprocess.run([str(x) for x in command],cwd=cwd,capture_output=True,encoding='utf-8',errors='replace',timeout=120)
        logs.append(dict(command=[str(x) for x in command],returncode=done.returncode,stdout=done.stdout,stderr=done.stderr))
        (folder/'commands.json').write_text(json.dumps(logs,ensure_ascii=False,indent=2),encoding='utf-8')
        if done.returncode:raise RuntimeError(done.stdout+'\n'+done.stderr)
        return done.stdout
    run([sys.executable,'-m','pip','wheel','--no-deps','--no-build-isolation','--no-index','--wheel-dir',folder/'wheel',staging])
    wheels=list((folder/'wheel').glob('*.whl'));assert len(wheels)==1
    wheel=wheels[0];environment=folder/'venv'
    run([sys.executable,'-m','venv','--without-pip',environment])
    executable=environment/('Scripts/python.exe' if sys.platform=='win32' else 'bin/python')
    run([sys.executable,'-m','pip','--python',executable,'install','--no-index','--no-deps',wheel])
    # -I suppresses PYTHONPATH and the current directory; no source-tree import is possible.
    result=json.loads(run([executable,'-I','-c',INSTALLED_CHECK]))
    expected={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'plantdesign/models').iterdir() if p.is_file()}
    assert result['packaged_model_hashes']==expected
    result.update(wheel=str(wheel),wheel_sha256=hashlib.sha256(wheel.read_bytes()).hexdigest(),
                  generated_at_utc=datetime.now(timezone.utc).isoformat(),model_hashes_match_source=True)
    (folder/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=True))


if __name__=='__main__':main()
