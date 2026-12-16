import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

class HarvestPlan(a.GroupBase):
    ExtractorHours: e.Annotated[int, m.Meta(ge=0, le=24)] = 0
    ExtractorOffset: str = ''
    FountainHours: e.Annotated[int, m.Meta(ge=0, le=24)] = 0
    FountainOffset: str = ''
    AncientHours: e.Annotated[int, m.Meta(ge=0, le=24)] = 0
    AncientOffset: str = ''
    ForestHours: e.Annotated[int, m.Meta(ge=0, le=24)] = 0
    ForestOffset: str = ''
    MineHours: e.Annotated[int, m.Meta(ge=0, le=24)] = 0
    MineOffset: str = ''
    GiantHours: e.Annotated[int, m.Meta(ge=0, le=24)] = 0
    GiantOffset: str = ''
    DragonHours: e.Annotated[int, m.Meta(ge=0, le=24)] = 0
    DragonOffset: str = ''


LITERAL_RivalPlan_RivalOrder = t.Literal['N1', 'N2', 'N3', 'N4', 'N5', 'N6', 'N7', 'N8', 'N9']


class RivalPlan(a.GroupBase):
    RivalOrder: t.Tuple[LITERAL_RivalPlan_RivalOrder, ...] = ('N1', 'N2', 'N3', 'N4', 'N5', 'N6', 'N7', 'N8', 'N9')
    AllowN1: bool = False
    AllowN2: bool = False
    AllowN3: bool = False
    AllowN4: bool = False
    AllowN5: bool = False
    AllowN6: bool = False
    AllowN7: bool = False
    AllowN8: bool = False
    AllowN9: bool = False
    WingReserve: a.T_INT_GE0 = 0
    MaxFights: e.Annotated[int, m.Meta(ge=1, le=9)] = 1


class FreePlan(a.GroupBase):
    Wish: bool = False
    Gift: bool = False
    Rift: bool = False
    Friends: bool = False
    FriendLimit: e.Annotated[int, m.Meta(ge=1, le=50)] = 5
    Guild: bool = False
    Rewards: bool = False


LITERAL_BossPlan_Mode = t.Literal['single', 'triple']


class BossPlan(a.GroupBase):
    Mode: LITERAL_BossPlan_Mode = 'single'
    FillEmpty: bool = False


LITERAL_MazePlan_UnsafeRoom = t.Literal['stop', 'skip']


class MazePlan(a.GroupBase):
    DailyLamps: e.Annotated[int, m.Meta(ge=0, le=5)] = 0
    ReservePerLamp: a.T_INT_GE0 = 5
    AllowSpeed: bool = False
    AllowDelay: bool = False
    UnsafeRoom: LITERAL_MazePlan_UnsafeRoom = 'stop'
    RuneOrder: str = ''
    ClaimCycle: bool = False


class MissionPlan(a.GroupBase):
    ClaimRows: bool = False
    ClaimTiers: bool = False
    SummonUnknown: bool = False
    EnhanceRune: bool = False
