"""Bundle valid independent examples for every calculator without runtime test dependencies."""
import json
import sys
import tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from plantdesign.database import Database
from plantdesign.service import DesignService
from plantdesign.integration import IntegrationService
from plantdesign.registry import METHODS


def main():
    examples=ROOT/'examples'
    with tempfile.TemporaryDirectory(dir=ROOT/'tmp') as directory:
        db=Database(Path(directory)/'examples.sqlite3');db.initialize()
        service=DesignService(db);integration=IntegrationService(service)
        imported=integration.import_blueprint(json.loads((examples/'integrated_all_modules.json').read_text(encoding='utf-8')))
        run=integration.run(imported['plan_id'])
        if run['status']!='succeeded': raise RuntimeError(run['error'])
        samples={row['method_slug']:service.resolve_inputs(row['inputs'],[]) for row in run['workflow']['runs']}
        assert set(samples)==set(METHODS)
    data=dict(methods=samples,integrated=json.loads((examples/'integrated_project.json').read_text(encoding='utf-8')),
              scenarios=json.loads((examples/'integrated_scenarios.json').read_text(encoding='utf-8')))
    (ROOT/'plantdesign/api_examples.json').write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')


if __name__=='__main__':main()
