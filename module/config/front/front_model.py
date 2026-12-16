import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

class HarvestPlan(a.GroupBase):
    CollectEnergy: bool = True
    CollectMana: bool = True
    CollectCrystal: bool = True


LITERAL_RivalPlan_RivalOrder = t.Literal['N1', 'N2', 'N3', 'N4', 'N5', 'N6', 'N7', 'N8', 'N9']


class RivalPlan(a.GroupBase):
    RivalOrder: t.Tuple[LITERAL_RivalPlan_RivalOrder, ...] = ('N1', 'N2', 'N3', 'N4', 'N5', 'N6', 'N7', 'N8', 'N9')
    AllowN1: bool = True
    AllowN2: bool = True
    AllowN3: bool = True
    AllowN4: bool = True
    AllowN5: bool = True
    AllowN6: bool = True
    AllowN7: bool = True
    AllowN8: bool = True
    AllowN9: bool = True
    WingReserve: a.T_INT_GE0 = 0
    MaxFights: e.Annotated[int, m.Meta(ge=0, le=9)] = 0


class FreePlan(a.GroupBase):
    Wish: bool = True
    Gift: bool = True
    Rift: bool = True
    Friends: bool = True
    FriendLimit: e.Annotated[int, m.Meta(ge=1, le=50)] = 5
    Guild: bool = True
    Rewards: bool = True


LITERAL_BossPlan_Mode = t.Literal['single', 'triple']


class BossPlan(a.GroupBase):
    Mode: LITERAL_BossPlan_Mode = 'single'
    FillEmpty: bool = False


LITERAL_MazePlan_UnsafeRoom = t.Literal['stop', 'skip']
LITERAL_MazePlan_ChestPolicy = t.Literal['manual', 'order']
LITERAL_MazePlan_RuneOrder = t.Literal['violent', 'swift', 'will', 'left', 'middle', 'right']


class MazePlan(a.GroupBase):
    DailyLamps: e.Annotated[int, m.Meta(ge=0, le=5)] = 0
    ReservePerLamp: a.T_INT_GE0 = 5
    AllowSpeed: bool = False
    AllowDelay: bool = False
    UnsafeRoom: LITERAL_MazePlan_UnsafeRoom = 'stop'
    ChestPolicy: LITERAL_MazePlan_ChestPolicy = 'manual'
    RuneOrder: t.Tuple[LITERAL_MazePlan_RuneOrder, ...] = ('violent', 'swift', 'will')
    ClaimCycle: bool = False


class MissionPlan(a.GroupBase):
    ClaimRows: bool = True
    ClaimTiers: bool = True
    SummonUnknown: bool = False
    EnhanceRune: bool = False
