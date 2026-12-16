import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

LITERAL_LuckyPlan_Target = t.Literal['Unset', 'Giant', 'Dragon', 'Necropolis', 'Spirit', 'Steel', 'Judgment']
LITERAL_LuckyPlan_BatchSize = t.Literal[10, 30]
LITERAL_LuckyPlan_Tail = t.Literal['until_zero', 'strict_full_round']
LITERAL_LuckyPlan_StopAt = t.Literal['empty', 'rounds', 'energy', 'budget']


class LuckyPlan(a.GroupBase):
    Target: LITERAL_LuckyPlan_Target = 'Unset'
    BatchSize: LITERAL_LuckyPlan_BatchSize = 10
    Tail: LITERAL_LuckyPlan_Tail = 'until_zero'
    StopAt: LITERAL_LuckyPlan_StopAt = 'empty'
    Limit: a.T_INT_GE0 = 0
    Deadline: str = ''
    SecondsPerRun: e.Annotated[int, m.Meta(ge=1, le=3600)] = 60


LITERAL_DimensionPlan_Target = t.Literal['Unset', 'Dimension', 'Awakening', 'DimensionRaid']
LITERAL_DimensionPlan_StopAt = t.Literal['empty', 'rounds', 'energy']
LITERAL_DimensionPlan_Tail = t.Literal['until_zero']


class DimensionPlan(LuckyPlan):
    Target: LITERAL_DimensionPlan_Target = 'Unset'
    StopAt: LITERAL_DimensionPlan_StopAt = 'empty'
    Tail: LITERAL_DimensionPlan_Tail = 'until_zero'


class EnergyPlan(LuckyPlan):
    Tail: LITERAL_DimensionPlan_Tail = 'until_zero'


LITERAL_GapPlan_StoryTarget = t.Literal['Unset', 'GarenOutskirts']
LITERAL_GapPlan_GapOrder = t.Literal['Essence', 'Story']


class GapPlan(a.GroupBase):
    Essence: bool = False
    Story: bool = False
    StoryTarget: LITERAL_GapPlan_StoryTarget = 'Unset'
    GapOrder: t.Tuple[LITERAL_GapPlan_GapOrder, ...] = ('Essence', 'Story')
    Deadline: str = ''
    SecondsPerRun: e.Annotated[int, m.Meta(ge=1, le=3600)] = 60
