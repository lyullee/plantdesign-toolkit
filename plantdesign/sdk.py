"""Public Python interface. Pure calculations do not open or initialize a database."""
import copy
import json
from functools import lru_cache
from pathlib import Path

from .errors import NotFound
from .registry import METHODS, calculate, get_method

__all__ = ['calculate', 'methods', 'example', 'describe', 'catalog', 'open_service']
ROOT = Path(__file__).resolve().parent


def methods(module_id=None):
    """List calculation contracts, optionally filtered by a source module ID."""
    if module_id is not None:
        modules = json.loads((ROOT/'module_catalog.json').read_text(encoding='utf-8'))['modules']
        if module_id not in {m['id'] for m in modules}:
            raise NotFound('모듈 ID를 찾을 수 없습니다: '+str(module_id))
    return [m.metadata() for m in METHODS.values() if module_id is None or module_id in m.module_ids]


def example(method):
    """Return an independent assumed input, never a mutable shared template."""
    get_method(method)
    samples = json.loads((ROOT/'api_examples.json').read_text(encoding='utf-8'))['methods']
    return copy.deepcopy(samples[method])


def describe(method):
    """Return required/optional fields, scope, equations, and a complete example."""
    return {**get_method(method).metadata(), 'example_inputs': example(method),
            **copy.deepcopy(_contracts().get(method, {}))}


@lru_cache(maxsize=1)
def _contracts():
    """Cache bundled documentation only; never cache user inputs or calculation results."""
    path=ROOT/'method_contracts.json'
    return json.loads(path.read_text(encoding='utf-8'))['methods'] if path.is_file() else {}


def catalog():
    """Group methods by the 44 original module families, including foundations."""
    from . import __version__
    modules = json.loads((ROOT/'module_catalog.json').read_text(encoding='utf-8'))['modules']
    return {'version': __version__, 'module_count': len(modules), 'method_count': len(METHODS),
            'modules': [{**module, 'methods': [m.metadata() for m in METHODS.values() if module['id'] in m.module_ids]} for module in modules],
            'methods': [describe(slug) for slug in METHODS]}


def open_service(db_path=None):
    """Explicitly initialize/open SQLite for persisted calculations and resources.

    Use service.calculate(method, inputs, case_id=None) to record a run.
    Pure calculate() raises DesignError; persisted calculate() records failed runs.
    """
    from .database import Database
    from .service import DesignService
    db = Database() if db_path is None else Database(db_path)
    db.initialize()
    return DesignService(db)
