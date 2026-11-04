"""Stage public source from an explicit allowlist, never by uploading the PDF workspace."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FILES=['README.md','pyproject.toml','LICENSE','THIRD_PARTY_NOTICES.md','CONTRIBUTING.md',
       'CITATION.cff','MANIFEST.in','.gitignore','.gitattributes','.zenodo.json','run.ps1','start-api.ps1',
       'analysis/module_catalog.json','analysis/source_coverage.json','analysis/source_coverage.html']
SUFFIXES={'plantdesign':{'.py','.json','.sql','.html','.dwxml','.txt'},'tests':{'.py','.json'},
          'examples':{'.json'},'tools':{'.py'},'docs':{'.md','.json'},'.github':{'.yml','.yaml'}}

def public_files(root=ROOT):
    files=[root/p for p in FILES]
    for directory,suffixes in SUFFIXES.items():
        files += [p for p in (root/directory).rglob('*') if p.is_file() and p.suffix in suffixes
                  and '__pycache__' not in p.parts and 'history' not in p.relative_to(root).parts
                  and p.relative_to(root).as_posix()!='docs/public_source_manifest.json']
    return sorted(set(files))

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=ROOT/'output/public_release/plantdesign-toolkit')
    args=parser.parse_args();target=args.output.resolve()
    if target==ROOT or ROOT.is_relative_to(target):parser.error('output must be separate from the source root or its parents')
    if target.exists():parser.error('use a new output directory; existing release trees are never overwritten')
    target.mkdir(parents=True);manifest={}
    for source in public_files():
        relative=source.relative_to(ROOT);destination=target/relative;destination.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(source,destination);manifest[relative.as_posix()]=hashlib.sha256(source.read_bytes()).hexdigest()
    (target/'docs/public_source_manifest.json').write_text(json.dumps({'algorithm':'sha256','files':manifest},indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'public_source':str(target),'files':len(manifest)},ensure_ascii=True))

if __name__=='__main__':main()
