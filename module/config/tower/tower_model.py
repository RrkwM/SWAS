import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

LITERAL_TowerPlan_TowerOrder = t.Literal['Normal', 'Hard']
LITERAL_TowerPlan_Strategy = t.Literal['single', 'adaptive']


class TowerPlan(a.GroupBase):
    NormalTarget: a.T_INT_GE0 = 0
    HardTarget: a.T_INT_GE0 = 0
    TowerOrder: t.Tuple[LITERAL_TowerPlan_TowerOrder, ...] = ('Normal', 'Hard')
    Strategy: LITERAL_TowerPlan_Strategy = 'single'


LITERAL_GuildRivalPlan_Mode = t.Literal['window', 'preview', 'battle']


class GuildRivalPlan(a.GroupBase):
    Mode: LITERAL_GuildRivalPlan_Mode = 'window'
    Targets: str = ''
    DailyLimit: e.Annotated[int, m.Meta(ge=0, le=3)] = 0


LITERAL_SubjugationPlan_Mode = t.Literal['window', 'battle']


class SubjugationPlan(a.GroupBase):
    Mode: LITERAL_SubjugationPlan_Mode = 'window'
