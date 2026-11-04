"""Run in the optional DWSIM Python environment to rebuild the packaged sample models."""
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from plantdesign.dwsim import installation
from plantdesign.dwsim_worker import load_engine


def main():
    engine,handles=load_engine(installation())
    try:
        from DWSIM.Interfaces.Enums.GraphicObjects import ObjectType
        from System import Array,Double
        directory=ROOT/'plantdesign/models';directory.mkdir(parents=True,exist_ok=True)
        flow=engine.CreateFlowsheet();flow.AddCompound('Water')
        package=flow.CreateAndAddPropertyPackage('Steam Tables (IAPWS-IF97)')
        feed=flow.AddObject(ObjectType.MaterialStream,50,50,'FEED').GetAsObject()
        pump=flow.AddObject(ObjectType.Pump,150,50,'P-101').GetAsObject()
        product=flow.AddObject(ObjectType.MaterialStream,250,50,'PRODUCT').GetAsObject()
        power=flow.AddObject(ObjectType.EnergyStream,150,150,'POWER').GetAsObject()
        for obj in (feed,pump,product):obj.PropertyPackage=package
        feed.SetOverallComposition(Array[Double]([1.0]))
        for prop,value in [('PROP_MS_0',293.15),('PROP_MS_1',101325.0),('PROP_MS_2',10.0)]:
            assert feed.SetPropertyValue(prop,value,None)
        assert pump.SetPropertyValue('PROP_PU_0',300000.0,None)
        assert pump.SetPropertyValue('PROP_PU_1',75.0,None)
        flow.ConnectObjects(feed.GraphicObject,pump.GraphicObject,0,0)
        flow.ConnectObjects(pump.GraphicObject,product.GraphicObject,0,0)
        flow.ConnectObjects(power.GraphicObject,pump.GraphicObject,0,1)
        errors=list(engine.CalculateFlowsheet4(flow))
        if errors or not flow.Solved:raise RuntimeError(str(errors))
        engine.SaveFlowsheet(flow,str(directory/'water_pump.dwxml'),False)
        source=Path(installation()['directory'])/'tests/MethanolDistillation.dwxmz'
        column=engine.LoadFlowsheet(str(source))
        keep={'preheated feed','distillate','bottoms','distillation column'}
        for obj in list(column.SimulationObjects.Values):
            if str(obj.GraphicObject.Tag) not in keep:
                column.DeleteSelectedObject(None,None,obj.GraphicObject,False,False)
        errors=list(engine.CalculateFlowsheet4(column))
        if errors or not column.Solved:raise RuntimeError(str(errors))
        engine.SaveFlowsheet(column,str(directory/'methanol_column.dwxml'),False)
        from tools.remove_local_model_paths import clear_file_path
        for name in ('water_pump.dwxml','methanol_column.dwxml'):
            clear_file_path(directory/name)
        print('Rebuilt solved water pump and source-derived ideal methanol column sample models.')
    finally:
        engine.ReleaseResources()


if __name__=='__main__':main()
