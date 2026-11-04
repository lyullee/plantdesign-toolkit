import math

from ..errors import DesignError
from ..inputs import Inputs
from ..numeric import positive_exp, product


def tank(data):
    """Model: 수직 원통 탱크 용량 (tank.size).
    
    Operating scope: 직접 요구체적 또는 유량*저장시간 입력; 원통부 용량
    Equations / numerical basis: Vgross=(Vliquid+Vdead)/working_fraction; V=pi*D^2*H/4
    Required inputs: working_fraction.
    Optional inputs: required_liquid_volume, volume_flow, storage_time, dead_volume, tank_count, height_to_diameter_ratio.
    Quantities accept explicit units or documented SI numbers; result contains units, assumptions and checks.
    Input/output contracts and reproducible assumed examples: README.md and docs/module_api.json.
    This independently written implementation does not reproduce textbook prose, figures or proprietary tables.
    Review the returned assumptions and source-qualified coefficients before interpreting a design case.
    """
    r = Inputs(data)
    if r.has("required_liquid_volume"):
        if r.has("volume_flow") or r.has("storage_time"):
            raise DesignError("required_liquid_volume과 volume_flow/storage_time을 동시에 지정하지 마세요.")
        liquid_volume = r.q("required_liquid_volume", "volume", positive=True)
    else:
        flow = r.q("volume_flow", "volume_flow", positive=True)
        duration = r.q("storage_time", "time", positive=True)
        liquid_volume = product(flow, duration)
    fraction = r.fraction("working_fraction", allow_zero=False)
    dead_volume = r.q("dead_volume", "volume", 0, nonnegative=True)
    count = r.integer("tank_count", 1, minimum=1)
    aspect = r.number("height_to_diameter_ratio", 1, positive=True)
    total_volume = product(math.fsum((liquid_volume, dead_volume)), denominators=(fraction,))
    per_tank = product(total_volume, denominators=(count,))
    diameter = positive_exp((math.log(per_tank) + math.log(4/math.pi) - math.log(aspect)) / 3)
    height = product(aspect, diameter)
    return r.result({"required_liquid_volume": liquid_volume, "total_gross_volume": total_volume,
                     "per_tank_gross_volume": per_tank, "tank_count": count,
                     "internal_diameter": diameter, "cylindrical_height": height},
                    {"required_liquid_volume": "m3", "total_gross_volume": "m3", "per_tank_gross_volume": "m3",
                     "tank_count": "1", "internal_diameter": "m", "cylindrical_height": "m"},
                    assumptions=["동일 크기의 수직 원통형 탱크", "헤드 형상·노즐·내부구조·기계설계는 별도", "dead_volume은 전체 탱크군의 추가 사공간 요구량"])
