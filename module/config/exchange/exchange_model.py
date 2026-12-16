import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

LITERAL_WeeklyCraftPlan_Order = t.Literal['Reappraisal', 'AncientReappraisal']


class WeeklyCraftPlan(a.GroupBase):
    Order: t.Tuple[LITERAL_WeeklyCraftPlan_Order, ...] = ('Reappraisal', 'AncientReappraisal')
    Spend: bool = False
    BudgetMana: a.T_INT_GE0 = 0
    AllowReappraisal: bool = False
    LimitReappraisal: e.Annotated[int, m.Meta(ge=1)] = 1
    AllowAncientReappraisal: bool = False
    LimitAncientReappraisal: e.Annotated[int, m.Meta(ge=1)] = 1


LITERAL_WeeklyExchangePlan_Order = t.Literal[
    'HonorDevil', 'HonorScroll', 'MedalScroll', 'GuildRainbow', 'GuildEngraved',
]


class WeeklyExchangePlan(a.GroupBase):
    Order: t.Tuple[LITERAL_WeeklyExchangePlan_Order, ...] = (
        'HonorDevil', 'HonorScroll', 'MedalScroll', 'GuildRainbow', 'GuildEngraved',
    )
    Spend: bool = False
    AllowHonorDevil: bool = False
    LimitHonorDevil: e.Annotated[int, m.Meta(ge=1)] = 1
    AllowHonorScroll: bool = False
    LimitHonorScroll: e.Annotated[int, m.Meta(ge=1)] = 1
    AllowMedalScroll: bool = False
    LimitMedalScroll: e.Annotated[int, m.Meta(ge=1)] = 1
    AllowGuildRainbow: bool = False
    LimitGuildRainbow: e.Annotated[int, m.Meta(ge=1)] = 1
    AllowGuildEngraved: bool = False
    LimitGuildEngraved: e.Annotated[int, m.Meta(ge=1)] = 1
    BudgetHonor: a.T_INT_GE0 = 0
    BudgetMedal: a.T_INT_GE0 = 0
    BudgetGuild: a.T_INT_GE0 = 0


LITERAL_MonthlyExchangePlan_Order = t.Literal['HonorRelic', 'AncientRelic', 'CoinPieces']


class MonthlyExchangePlan(a.GroupBase):
    Order: t.Tuple[LITERAL_MonthlyExchangePlan_Order, ...] = ('HonorRelic', 'AncientRelic', 'CoinPieces')
    Spend: bool = False
    AllowHonorRelic: bool = False
    LimitHonorRelic: e.Annotated[int, m.Meta(ge=1)] = 1
    AllowAncientRelic: bool = False
    LimitAncientRelic: e.Annotated[int, m.Meta(ge=1)] = 1
    AllowCoinPieces: bool = False
    LimitCoinPieces: e.Annotated[int, m.Meta(ge=1)] = 1
    BudgetHonor: a.T_INT_GE0 = 0
    BudgetCrystal: a.T_INT_GE0 = 0
    BudgetCoin: a.T_INT_GE0 = 0
