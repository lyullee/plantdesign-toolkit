"""Remove only DWSIM's nonphysical Settings/FilePath before distributing model XML."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

def clear_file_path(path):
    path=Path(path);text=path.read_text(encoding='utf-8');root=ET.fromstring(text)
    field=root.find('./Settings/FilePath')
    if field is None or not field.text:return False
    if not re.search(r'(?i)[a-z]:[/\\]Users[/\\]',field.text):return False
    changed,count=re.subn(r'<FilePath>[^<]*</FilePath>','<FilePath />',text,count=1)
    if count!=1:raise ValueError('Expected one serialized Settings/FilePath')
    cleaned=ET.fromstring(changed);field.text=None
    if ET.tostring(root)!=ET.tostring(cleaned):raise ValueError('Unexpected change outside Settings/FilePath')
    path.write_text(changed,encoding='utf-8');return True

if __name__=='__main__':
    for p in (Path(__file__).resolve().parents[1]/'plantdesign/models').glob('*.dwxml'):
        print(p.name,clear_file_path(p))
