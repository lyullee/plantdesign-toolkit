"""Fail closed on private/proprietary artifacts and obvious credential/path leaks in public source."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from prepare_public_release import public_files


def audit(source):
    expected={p.relative_to(source).as_posix() for p in public_files(source)}
    expected.add('docs/public_source_manifest.json')
    excluded={'.git','__pycache__','output','tmp','build','dist','.venv','venv','.pytest_cache'}
    files=[];problems=[]
    for base,dirs,names in os.walk(source):
        dirs[:]=[d for d in dirs if d not in excluded and not d.endswith('.egg-info')]
        for name in names:
            p=Path(base)/name;relative=p.relative_to(source).as_posix()
            if p.suffix in ('.pyc','.pyo'):continue
            if relative not in expected:problems.append(dict(file=relative,reason='not on public source allowlist'));continue
            if not p.is_file() or p.is_symlink():problems.append(dict(file=relative,reason='nonregular file'));continue
            text=p.read_text(encoding='utf-8')
            if re.search(r'(?i)[a-z]:[/\\]Users[/\\][a-z0-9_]',text):problems.append(dict(file=relative,reason='local user path'))
            if re.search(r'(?:ghp_|github_pat_|pypi-)[A-Za-z0-9_-]{24,}',text):problems.append(dict(file=relative,reason='possible credential'))
            if ('PDF'+'Drive.com') in text:problems.append(dict(file=relative,reason='private reference filename'))
            files.append(relative)
    missing=[p for p in expected if not (source/p).is_file()]
    problems.extend(dict(file=p,reason='missing public file') for p in missing)
    required=['README.md','LICENSE','THIRD_PARTY_NOTICES.md','plantdesign/method_contracts.json']
    for p in required:
        if not (source/p).is_file():problems.append(dict(file=p,reason='required public documentation missing'))
    return dict(status='passed' if not problems else 'failed',checked_files=len(files),problems=problems,
                boundaries='PDFs, extracts, external installations, databases, private history, paths and obvious tokens excluded; lexical audit is not legal clearance.')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--source',type=Path,required=True);parser.add_argument('--report',type=Path)
    args=parser.parse_args();result=audit(args.source.resolve())
    if args.report:
        args.report.parent.mkdir(parents=True,exist_ok=True);args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,ensure_ascii=True));return 0 if result['status']=='passed' else 1


if __name__=='__main__':raise SystemExit(main())
