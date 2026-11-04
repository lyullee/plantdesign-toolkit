"""API examples, workspaces, source coverage, and verified report-package downloads."""
import io
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from .errors import NotFound
from .inputs import Inputs
from .database import decode

ROOT = Path(__file__).resolve().parent
PACKAGE_FILES = {'index.html','calculations.html','definition.json','inputs.json','results.json','manifest.json'}


def route(application, verb, parts, environ):
    if verb=='GET' and parts==['api','source-coverage']:
        return 200,json.loads((ROOT/'source_coverage.json').read_text(encoding='utf-8')),'application/json'
    if verb=='POST' and parts==['api','workspaces','quick']:
        Inputs(application.body(environ)).finish()
        service=application.service
        with service.db.transaction() as con:
            projects=[decode(row) for row in con.execute('SELECT * FROM project WHERE name=? ORDER BY created_at,id',('빠른 계산',)).fetchall()]
            project=next((row for row in projects if row['metadata'].get('ui_quick_calculations') is True),None)
            created=project is None
            if project is None:
                project=service.create_resource('projects',{'name':'빠른 계산','metadata':{'ui_quick_calculations':True}})
            cases=[decode(row) for row in con.execute('SELECT * FROM design_case WHERE project_id=? ORDER BY created_at,id',(project['id'],)).fetchall()]
            case=next((row for row in cases if row['basis'].get('ui_quick_calculations') is True),None)
            if case is None:
                created=True
                case=service.create_resource('cases',{'project_id':project['id'],'name':'개별 모듈 계산','basis':{'ui_quick_calculations':True}})
        return (201 if created else 200),{'project':project,'case':case},'application/json'
    if verb=='POST' and parts==['api','workspaces']:
        r=Inputs(application.body(environ))
        name=r.text('name');case_name=r.text('case_name');r.finish()
        with application.service.db.transaction():
            project=application.service.create_resource('projects',{'name':name})
            case=application.service.create_resource('cases',{'project_id':project['id'],'name':case_name})
        return 201,{'project':project,'case':case},'application/json'
    if verb != 'GET':
        return None
    if len(parts)==3 and parts[:2]==['api','examples']:
        examples=json.loads((ROOT/'api_examples.json').read_text(encoding='utf-8'))
        if parts[2] not in examples:
            raise NotFound('입력 예제를 찾을 수 없습니다.')
        return 200,examples[parts[2]],'application/json'
    if len(parts)==3 and parts[:2]==['api','samples']:
        examples=json.loads((ROOT/'api_examples.json').read_text(encoding='utf-8'))
        if parts[2] not in examples['methods']:
            raise NotFound('계산 방법 예제가 없습니다.')
        return 200,examples['methods'][parts[2]],'application/json'
    package_request=(len(parts)==4 and parts[0:2]==['api','plan-runs'] and parts[3]=='package-download')
    file_request=(len(parts)==5 and parts[0:2]==['api','plan-runs'] and parts[3]=='package-files' and parts[4] in PACKAGE_FILES)
    if package_request or file_request:
        records=application.service.db.list('design_package',{'plan_run_id':parts[2]},1)
        if not records:
            raise NotFound('먼저 설계 패키지를 생성하세요.')
        # Rechecks DB-anchored manifest and every file before serving. No arbitrary path access.
        package=application.integration.export_package(parts[2])
        directory=Path(package['files']['directory'])
        if file_request:
            name=parts[4]
            return 200,(directory/name).read_bytes(),'text/html' if name.endswith('.html') else 'application/json'
        stream=io.BytesIO()
        with ZipFile(stream,'w',ZIP_DEFLATED) as archive:
            for name in sorted(PACKAGE_FILES):
                archive.writestr(name,(directory/name).read_bytes())
        return 200,stream.getvalue(),'application/zip'
    return None
