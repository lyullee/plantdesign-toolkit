"""Build a single native DWSIM methanol/water process from the packaged source-derived column.
Run with the optional pythonnet environment. No source DWSIM samples are modified.
"""
import sys,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from plantdesign.dwsim_worker import load_engine
from plantdesign.dwsim import installation
e,h=load_engine(installation());f=e.LoadFlowsheet(str(ROOT/'plantdesign/models/methanol_column.dwxml'))
from DWSIM.Interfaces.Enums.GraphicObjects import ObjectType
from System import Array,Double,Enum
objects={str(o.GraphicObject.Tag):o.GetAsObject() for o in f.SimulationObjects.Values}
colfeed=objects['preheated feed'];composition=colfeed.GetOverallComposition();print('COMPOSITION',list(composition))
for old,new,x,y in [('preheated feed','COL-FEED',650,180),('distillation column','T-101',750,180),('distillate','DISTILLATE',850,140),('bottoms','BOTTOMS',850,290)]:
 o=objects[old];o.GraphicObject.Tag=new;o.GraphicObject.X=x;o.GraphicObject.Y=y
pp=list(f.PropertyPackages.Values)[0]
from DWSIM.Interfaces.Enums import FlashSetting
for package in f.PropertyPackages.Values:
 package_object=package.GetAsObject()
 package_object.FlashCalculationApproach=Enum.Parse(package_object.GetType().GetProperty('FlashCalculationApproach').PropertyType,'InsideOut')
 settings=package_object.FlashSettings
 for name in ['PHFlash_External_Loop_Tolerance','PHFlash_Internal_Loop_Tolerance','PTFlash_External_Loop_Tolerance','PTFlash_Internal_Loop_Tolerance']:
  settings[getattr(FlashSetting,name)]='1E-09'
 for name in ['IO_FastMode','NL_FastMode']:
  settings[getattr(FlashSetting,name)]='False'
def add(kind,tag,x,y):
 o=f.AddObject(kind,x,y,tag).GetAsObject();o.PropertyPackage=pp;return o
def connect(a,b,i=0,j=0):f.ConnectObjects(a.GraphicObject,b.GraphicObject,i,j)
feed=add(ObjectType.MaterialStream,'FEED',10,180);feed.SetOverallComposition(composition)
for p,v in [('PROP_MS_0',293.15),('PROP_MS_1',101325.0),('PROP_MS_2',1.3838832)]:assert feed.SetPropertyValue(p,v,None)
pump=add(ObjectType.Pump,'P-101',100,180);pump.SetPropertyValue('PROP_PU_0',200000.0,None);pump.SetPropertyValue('PROP_PU_1',75.0,None)
pumped=add(ObjectType.MaterialStream,'PUMP-OUT',200,180);power=add(ObjectType.EnergyStream,'POWER',100,300)
hx=add(ObjectType.HeatExchanger,'E-101',330,180);hx.OverallCoefficient=500.0;hx.Area=5.0;hx.HotSidePressureDrop=10000.0;hx.ColdSidePressureDrop=20000.0
hxout=add(ObjectType.MaterialStream,'HX-OUT',440,180)
hot=add(ObjectType.MaterialStream,'HOT-IN',210,70);hot.SetOverallComposition(Array[Double]([0.0,1.0]))
for p,v in [('PROP_MS_0',368.15),('PROP_MS_1',300000.0),('PROP_MS_2',2.0)]:assert hot.SetPropertyValue(p,v,None)
hotout=add(ObjectType.MaterialStream,'HOT-OUT',440,70)
valve=add(ObjectType.Valve,'V-101',550,180);valve.CalcMode=Enum.Parse(valve.GetType().GetProperty('CalcMode').PropertyType,'OutletPressure');valve.OutletPressure=101325.0
flash=add(ObjectType.Valve,'V-102',950,140);flash.CalcMode=Enum.Parse(flash.GetType().GetProperty('CalcMode').PropertyType,'OutletPressure');flash.OutletPressure=70000.0
flashfeed=add(ObjectType.MaterialStream,'FLASH-FEED',1050,140)
sep=add(ObjectType.Vessel,'S-101',1150,140);sep.CalculationMode=Enum.Parse(sep.GetType().GetProperty('CalculationMode').PropertyType,'Adiabatic')
gas=add(ObjectType.MaterialStream,'GAS',1280,80);liquid=add(ObjectType.MaterialStream,'LIQUID',1280,230)
connect(feed,pump);connect(pump,pumped);connect(power,pump,0,1);connect(pumped,hx,0,1);connect(hot,hx,0,0);connect(hx,hotout,0,0);connect(hx,hxout,1,0);connect(hxout,valve);connect(valve,colfeed);connect(objects['distillate'],flash);connect(flash,flashfeed);connect(flashfeed,sep);connect(sep,gas,0,0);connect(sep,liquid,1,0)
errors=list(e.CalculateFlowsheet4(f));print('SOLVED',f.Solved,[str(x) for x in errors])
if not f.Solved or errors:raise RuntimeError('Connected process did not converge: '+str(errors))
if f.Solved:
 target=ROOT/'plantdesign/models/integrated_process.dwxml';e.SaveFlowsheet(f,str(target),False)
 from tools.remove_local_model_paths import clear_file_path
 clear_file_path(target);print('SAVED',target)
e.ReleaseResources()
