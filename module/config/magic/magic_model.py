import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

LITERAL_MagicPlan_ItemOrder = t.Literal['UnknownScroll', 'MysticalScroll', 'EngravedScroll', 'AccuracyGem']


class MagicPlan(a.GroupBase):
    ManaBudget: a.T_INT_GE0 = 0
    ItemOrder: t.Tuple[LITERAL_MagicPlan_ItemOrder, ...] = (
        'UnknownScroll', 'MysticalScroll', 'EngravedScroll', 'AccuracyGem',
    )
    QuantityUnknownScroll: a.T_INT_GE0 = 0
    QuantityMysticalScroll: a.T_INT_GE0 = 0
    QuantityEngravedScroll: a.T_INT_GE0 = 0
    QuantityAccuracyGem: a.T_INT_GE0 = 0


class MagicGuildPlan(MagicPlan):
    pass
