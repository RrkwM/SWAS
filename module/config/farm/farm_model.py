import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

LITERAL_EnergyPlan_Target = t.Literal['Unset', 'Giant', 'Dragon', 'Necropolis', 'Spirit', 'Steel', 'Judgment']
LITERAL_EnergyPlan_BatchSize = t.Literal[10, 30]
LITERAL_EnergyPlan_StopAt = t.Literal['empty', 'rounds', 'energy', 'budget']


class EnergyPlan(a.GroupBase):
    Target: LITERAL_EnergyPlan_Target = 'Unset'
    BatchSize: LITERAL_EnergyPlan_BatchSize = 10
    StopAt: LITERAL_EnergyPlan_StopAt = 'empty'
    Limit: a.T_INT_GE0 = 0
    Deadline: str = ''


LITERAL_LuckyPlan_Tail = t.Literal['until_zero', 'strict_full_round']


class LuckyPlan(EnergyPlan):
    Tail: LITERAL_LuckyPlan_Tail = 'until_zero'


LITERAL_DimensionPlan_Target = t.Literal['Unset', 'Dimension', 'Awakening', 'DimensionRaid']
LITERAL_DimensionPlan_StopAt = t.Literal['empty', 'rounds', 'energy']


class DimensionPlan(EnergyPlan):
    Target: LITERAL_DimensionPlan_Target = 'Unset'
    StopAt: LITERAL_DimensionPlan_StopAt = 'empty'


LITERAL_GapPlan_StoryTarget = t.Literal['Unset', 'GarenOutskirts']
LITERAL_GapPlan_GapOrder = t.Literal['Essence', 'Story']


class GapPlan(a.GroupBase):
    Essence: bool = False
    Story: bool = False
    StoryTarget: LITERAL_GapPlan_StoryTarget = 'Unset'
    GapOrder: t.Tuple[LITERAL_GapPlan_GapOrder, ...] = ('Essence', 'Story')
    Deadline: str = ''
