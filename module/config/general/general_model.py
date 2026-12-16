import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

LITERAL_Diagnostics_OutputOrder = t.Literal['Clock', 'Interval', 'Name']


class Diagnostics(a.GroupBase):
    Details: bool = False
    IntervalMinutes: e.Annotated[int, m.Meta(ge=1, le=1440)] = 15
    OutputOrder: t.Tuple[LITERAL_Diagnostics_OutputOrder, ...] = ('Clock', 'Interval', 'Name')


LITERAL_ResourcePolicy_RefillOrder = t.Literal['Mail', 'Friend', 'Crystal']
LITERAL_ResourcePolicy_CrystalRefillTier = t.Literal['I', 'II', 'III', 'IV']


class ResourcePolicy(a.GroupBase):
    ManaPercent: e.Annotated[int, m.Meta(ge=0, le=100)] = 20
    AllowRefill: bool = False
    AllowCrystalRefill: bool = False
    CrystalRefillBudget: a.T_INT_GE0 = 0
    SellOwnBatch: bool = False
    ClearOnFull: bool = False
    AllowQualityWarning: bool = False
    HandleCommonPopups: bool = False
    RefillOrder: t.Tuple[LITERAL_ResourcePolicy_RefillOrder, ...] = ('Mail', 'Friend', 'Crystal')
    AllowMailRefill: bool = True
    AllowFriendRefill: bool = False
    FriendRefillBudget: a.T_INT_GE0 = 0
    CrystalRefillTier: LITERAL_ResourcePolicy_CrystalRefillTier = 'IV'
    ForegroundReserve: a.T_INT_GE0 = 0


LITERAL_GameDevice_DeviceChange = t.Literal['ChooseProfile', 'KeepCurrent']


class GameDevice(a.GroupBase):
    Serial: str = 'auto'
    AdbPath: str = ''
    DeviceChange: LITERAL_GameDevice_DeviceChange = 'ChooseProfile'
