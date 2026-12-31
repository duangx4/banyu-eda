"""Conditional linear-regulator power balance, not a device or board rating."""
from pydantic import BaseModel, ConfigDict, Field, StrictFloat

from ..knowledge.operating import losses


class LdoScenario(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False, str_strip_whitespace=True)
    ref: str = Field(min_length=1, max_length=128)
    vin_max_v: StrictFloat = Field(gt=0, le=1e4)
    vout_min_v: StrictFloat = Field(gt=0, le=1e4)
    external_ma: StrictFloat = Field(ge=0, le=1e6)
    onboard_output_ma: StrictFloat = Field(ge=0, le=1e6)
    ground_ma: StrictFloat = Field(ge=0, le=1e6)
    ambient_c: StrictFloat = Field(ge=-273.15, le=1e3)
    theta_ja_c_w: StrictFloat = Field(gt=0, le=1e6)
    screen_c: StrictFloat = Field(gt=-273.15, le=1e3)


def thermal(board, scenario):
    info = dict(assumptions=scenario.model_dump(), sourceAuthenticated=False, boardRating='unknown',
                scope='仅按给定线性稳压假设试算；只核位号存在，不验证器件拓扑、负载、热阻出处或实物温升')
    if scenario.ref not in board.parts or scenario.vin_max_v <= scenario.vout_min_v:
        return dict(info, status='unchecked', reason='需已绑定器件位号和高于输出的输入电压')
    current = scenario.external_ma + scenario.onboard_output_ma
    facts = losses(scenario.vin_max_v, current, scenario.ground_ma, scenario.ambient_c,
                   scenario.theta_ja_c_w, scenario.vout_min_v)
    power, temp = facts['loss_W'], facts['scenarioTj_C']
    return dict(info, status='scenario_only', outputMa=current, dissipationW=power,
                junctionC=temp, headroomC=scenario.screen_c-temp,
                thetaBudgetC_W=(scenario.screen_c-scenario.ambient_c)/power if power else None,
                formula='P=(Vin-Vout)*(Iexternal+Ionboard)/1000+Vin*Ignd/1000; Tj=Ta+P*thetaJA')
