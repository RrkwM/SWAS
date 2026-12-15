import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

class Probe(a.GroupBase):
    LogNextRun: bool = True


class ProbeSecond(Probe):
    pass
