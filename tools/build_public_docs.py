"""Generate visible README I/O tables from executable assumed examples, without a DB."""
import ast
import inspect
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from plantdesign import __version__
from plantdesign.registry import METHODS, calculate
from plantdesign.units import SI_UNITS


def title(key):
    return key.replace('_',' ').replace('kg CO2e','kg CO2e').strip().capitalize()


def kind(value):
    if isinstance(value,bool):return 'boolean'
    if isinstance(value,dict):return 'object'
    if isinstance(value,list):return 'array'
    if isinstance(value,str):return 'string'
    if value is None:return 'null / conditional'
    return 'integer' if isinstance(value,int) else 'number'


def hints(handler):
    found={}
    for node in ast.walk(ast.parse(inspect.getsource(handler))):
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and node.args and isinstance(node.args[0],ast.Constant) and isinstance(node.args[0].value,str):
            field=node.args[0].value;typ=node.func.attr
            unit=None;detail=''
            if typ=='q' and len(node.args)>1 and isinstance(node.args[1],ast.Constant):unit=SI_UNITS.get(node.args[1].value);detail=str(node.args[1].value)
            if typ=='fraction':unit='1';detail='fraction, 0–1 unless a stricter method condition applies'
            if typ=='choice' and len(node.args)>1:
                try:detail='choices: '+str(ast.literal_eval(node.args[1]))
                except (ValueError,TypeError):detail='conditional choices; see model scope'
            if typ in ('q','fraction','number','integer','text','choice','boolean','mapping','array','money','raw'):
                found[field]=dict(reader=typ,unit=unit,detail=detail)
    return found


def main():
    samples=json.loads((ROOT/'plantdesign/api_examples.json').read_text(encoding='utf-8'))['methods']
    docs=ROOT/'docs';examples=docs/'module_examples';examples.mkdir(parents=True,exist_ok=True)
    records=[];contracts={};sections=[]
    escape=lambda x:str(x).replace('|','\\|').replace('\n',' ')
    for index,(slug,method) in enumerate(METHODS.items(),1):
        data=samples[slug];result=calculate(slug,data);v=result['values'];h=hints(method.handler)
        inputs=[]
        for key in method.required_inputs+method.optional_inputs:
            hint=h.get(key,{});value=data.get(key,result['normalized_inputs'].get(key));unit=result['input_units'].get(key) or hint.get('unit')
            typ=kind(value) if value is not None else hint.get('reader','conditional')
            if hint.get('reader')=='q':typ='quantity {value, unit} or SI number'
            inputs.append(dict(name=key,required=key in method.required_inputs,type=typ,
                               unit=unit or 'declared in object / not applicable',description=title(key),
                               condition=hint.get('detail',''),example=value))
        outputs=[dict(name=key,type=kind(value),unit=result['units'].get(key,'nested structure / not applicable'),
                      description=title(key)) for key,value in v.items()]
        record={**method.metadata(),'example_inputs':data,'input_contract':inputs,'output_contract':outputs,
                'example_result':result,'contract_basis':'Executable assumed example plus registry and input readers; conditional branches may return additional nested fields.'}
        records.append(record);contracts[slug]={'input_contract':inputs,'output_contract':outputs}
        filename=slug.replace('.','_')
        for suffix,payload in [('input',data),('result',result)]:
            (examples/(filename+'.'+suffix+'.json')).write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        lines=[f'### {index:02d}. `{slug}` — {method.name}','',f'**Purpose / operating model:** {method.scope}',
               '', '**Equations / algorithm:** '+ '; '.join('`'+e+'`' for e in method.equations),
               '', '**Input parameters** (required means the top-level key is mandatory; conditional requirements are also checked by the calculator):','',
               '| Parameter | Required | Type | SI unit / convention | Meaning / condition |','|---|---|---|---|---|']
        for field in inputs:
            lines.append('| '+' | '.join(escape(x) for x in [f"`{field['name']}`",'yes' if field['required'] else 'optional / conditional',field['type'],field['unit'],field['description']+('; '+field['condition'] if field['condition'] else '')])+' |')
        lines+=['','**Complete assumed input example:**','','```json',json.dumps(data,ensure_ascii=False,indent=2),'```','',
                '**Output parameters** (`result["values"]`; units are returned separately in `result["units"]`):','',
                '| Output | Type | Unit | Meaning |','|---|---|---|---|']
        for field in outputs:lines.append('| '+' | '.join(escape(x) for x in [f"`{field['name']}`",field['type'],field['unit'],field['description']])+' |')
        lines+=['',f'Full structured result, including nested rows, assumptions, warnings and checks: [result JSON](docs/module_examples/{filename}.result.json).',
                f'Implementation: [{method.handler.__module__}](plantdesign/calculations/{method.handler.__module__.split(".")[-1]}.py).' if method.handler.__module__!='plantdesign.registry' else 'Implementation: [registry.py](plantdesign/registry.py).','',
                '**Example assumptions:** '+'; '.join(result['assumptions'] or ['Explicit assumed example; the input and unit contract still applies.']),'']
        sections.append('\n'.join(lines))
    catalog={'version':__version__,'method_count':len(records),'methods':records}
    (docs/'module_api.json').write_text(json.dumps(catalog,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (ROOT/'plantdesign/method_contracts.json').write_text(json.dumps({'version':__version__,'methods':contracts},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    guide=(docs/'README_GUIDE.md').read_text(encoding='utf-8').replace('{{VERSION}}',__version__)
    overview=['| Method | Purpose / model |','|---|---|']
    overview += ['| `'+m.slug+'` | '+escape(m.name+' — '+m.scope)+' |' for m in METHODS.values()]
    body=guide+'\n\n## All 67 calculation methods at a glance\n\n'+'\n'.join(overview)+'\n\n## Complete module input and output reference\n\n'+'\n'.join(sections)
    (ROOT/'README.md').write_text(body,encoding='utf-8')
    (docs/'MODULES.md').write_text('# Module directory\n\nThe complete visible parameter reference is in the [README](../README.md#complete-module-input-and-output-reference). Machine-readable contracts and full outputs: [module_api.json](module_api.json).\n\n'+'\n'.join(overview)+'\n',encoding='utf-8')
    print('Documented',len(records),'methods;',sum(len(r['input_contract']) for r in records),'inputs;',sum(len(r['output_contract']) for r in records),'outputs.')


if __name__=='__main__':main()
