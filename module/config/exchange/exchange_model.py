import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

LITERAL_WeeklyCraftPlan_Order = t.Literal['Reappraisal', 'AncientReappraisal']


class WeeklyCraftPlan(a.GroupBase):
    Order: t.Tuple[LITERAL_WeeklyCraftPlan_Order, ...] = ('Reappraisal', 'AncientReappraisal')
    BudgetMana: a.T_INT_GE0 = 0
    QuantityReappraisal: a.T_INT_GE0 = 0
    QuantityAncientReappraisal: a.T_INT_GE0 = 0


LITERAL_WeeklyExchangePlan_Order = t.Literal[
    'HonorDevil', 'HonorScroll', 'MedalScroll', 'GuildRainbow', 'GuildEngraved',
]


class WeeklyExchangePlan(a.GroupBase):
    Order: t.Tuple[LITERAL_WeeklyExchangePlan_Order, ...] = (
        'HonorDevil', 'HonorScroll', 'MedalScroll', 'GuildRainbow', 'GuildEngraved',
    )
    QuantityHonorDevil: a.T_INT_GE0 = 0
    QuantityHonorScroll: a.T_INT_GE0 = 0
    QuantityMedalScroll: a.T_INT_GE0 = 0
    QuantityGuildRainbow: a.T_INT_GE0 = 0
    QuantityGuildEngraved: a.T_INT_GE0 = 0
    BudgetHonor: a.T_INT_GE0 = 0
    BudgetMedal: a.T_INT_GE0 = 0
    BudgetGuild: a.T_INT_GE0 = 0


LITERAL_MonthlyExchangePlan_Order = t.Literal['HonorRelic', 'AncientRelic', 'CoinPieces']


class MonthlyExchangePlan(a.GroupBase):
    Order: t.Tuple[LITERAL_MonthlyExchangePlan_Order, ...] = ('HonorRelic', 'AncientRelic', 'CoinPieces')
    QuantityHonorRelic: a.T_INT_GE0 = 0
    QuantityAncientRelic: a.T_INT_GE0 = 0
    QuantityCoinPieces: a.T_INT_GE0 = 0
    BudgetHonor: a.T_INT_GE0 = 0
    BudgetCrystal: a.T_INT_GE0 = 0
    BudgetCoin: a.T_INT_GE0 = 0
