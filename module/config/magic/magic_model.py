import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

class MagicPlan(a.GroupBase):
    ManaBudget: a.T_INT_GE0 = 0
    QuantityUnknownScroll: a.T_INT_GE0 = 0


class MagicGuildPlan(MagicPlan):
    pass
