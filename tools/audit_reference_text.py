"""Optional local-only 12-word overlap audit; never redistribute original reference PDFs."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path


def words(text):return re.findall(r'[a-z]+(?:\d+)?',text.lower())
def key(tokens):return hashlib.blake2b(' '.join(tokens).encode(),digest_size=12).digest()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--reference-pdf',type=Path,nargs='+',required=True);parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    from pypdf import PdfReader
    n=12;index={}
    # Bibliography titles identify the reference, rather than reproduce explanatory prose.
    citations=[words('Chemical Engineering Design Principles Practice and Economics of Plant and Process Design'),
               words('Plant Design and Economics for Chemical Engineers')]
    exempt={key(tokens[i:i+n]) for tokens in citations for i in range(len(tokens)-n+1)}
    source=args.source.resolve()
    for p in source.rglob('*'):
        relative=p.relative_to(source)
        if not p.is_file() or '.git' in relative.parts or p.suffix not in ('.py','.md','.json','.html','.toml','.yml','.yaml','.txt'):continue
        if p.name in ('LICENSE','DWSIM-license.txt') or relative.parts[:2]==('plantdesign','models'):continue
        tokens=words(p.read_text(encoding='utf-8'))
        for i in range(len(tokens)-n+1):
            k=key(tokens[i:i+n])
            if k not in exempt:index.setdefault(k,relative.as_posix())
    matches={};documents=[]
    for ordinal,p in enumerate(args.reference_pdf,1):
        reader=PdfReader(p);documents.append(dict(id=ordinal,pages=len(reader.pages),sha256=hashlib.sha256(p.read_bytes()).hexdigest()))
        for page_index,page in enumerate(reader.pages,1):
            tokens=words(page.extract_text() or '')
            for i in range(len(tokens)-n+1):
                k=key(tokens[i:i+n])
                if k in index:
                    entry=(index[k],ordinal,page_index);matches[entry]=matches.get(entry,0)+1
            if page_index%150==0:print(json.dumps(dict(document=ordinal,pages_reviewed=page_index)),flush=True)
    result=dict(status='no_nonbibliographic_12_word_matches' if not matches else 'review_required',word_window=n,
                documents=documents,matches=[dict(file=f,document=d,page=p,windows=count) for (f,d,p),count in sorted(matches.items())],
                limits='Normalized English word-window screen; excludes mandatory license text and bundled GPL model files; not a legal originality determination or image/table comparison.')
    args.report.parent.mkdir(parents=True,exist_ok=True);args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(dict(status=result['status'],match_locations=len(matches)),ensure_ascii=True))
    return 0 if not matches else 1


if __name__=='__main__':raise SystemExit(main())
