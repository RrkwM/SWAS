import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

LITERAL_ScoutPlan_Target = t.Literal['Unset', 'Giant', 'Steel']
LITERAL_ScoutPlan_Hours = t.Literal[2, 4, 8]


class ScoutPlan(a.GroupBase):
    Target: LITERAL_ScoutPlan_Target = 'Unset'
    Hours: LITERAL_ScoutPlan_Hours = 2
    QuoteOnly: bool = True
    OverrideLuck: bool = False
    EnergyBudget: a.T_INT_GE0 = 0


LITERAL_SpecialPlan_Target = t.Literal['Unset', 'Hero', 'Event', 'Secret']


class SpecialPlan(a.GroupBase):
    Target: LITERAL_SpecialPlan_Target = 'Unset'
    QuoteOnly: bool = True
    EnergyBudget: a.T_INT_GE0 = 0
    Battles: a.T_INT_GE0 = 0
    Fragments: a.T_INT_GE0 = 0
