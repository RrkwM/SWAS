"""Independent host entries. No front task calls another task."""

from alasio.base.scheduler.task_entry import alasio_task

from sw_core import arena, boss, freebies, harvest, maze, mission


class ForegroundTasks:
    def __init__(self, config, device):
        self.config = config

    @alasio_task("IslandHarvest")
    def harvest(self):
        p = self.config.Harvest
        self.config.inspect_front(
            "harvest",
            harvest.visit,
            harvest.Options(
                extractor_hours=p.ExtractorHours,
                extractor_offset=p.ExtractorOffset,
                fountain_hours=p.FountainHours,
                fountain_offset=p.FountainOffset,
                ancient_hours=p.AncientHours,
                ancient_offset=p.AncientOffset,
                forest_hours=p.ForestHours,
                forest_offset=p.ForestOffset,
                mine_hours=p.MineHours,
                mine_offset=p.MineOffset,
                giant_hours=p.GiantHours,
                giant_offset=p.GiantOffset,
                dragon_hours=p.DragonHours,
                dragon_offset=p.DragonOffset,
            ),
        )

    @alasio_task("DailyFreebies")
    def freebies(self):
        p = self.config.Free
        self.config.inspect_front(
            "freebies",
            freebies.visit,
            freebies.Options(
                wish=p.Wish,
                gift=p.Gift,
                rift=p.Rift,
                friends=p.Friends,
                guild=p.Guild,
                rewards=p.Rewards,
                friend_limit=p.FriendLimit,
            ),
        )

    @alasio_task("ArenaNPC")
    def arena(self):
        p = self.config.Rival
        targets = ",".join(key for key in p.RivalOrder if getattr(p, "Allow" + key) is True)
        self.config.inspect_front("arena", arena.visit, arena.Options(targets, p.WingReserve, p.MaxFights))

    @alasio_task("WorldBoss")
    def boss(self):
        p = self.config.Boss
        self.config.inspect_front("boss", boss.visit, boss.Options(p.Mode, p.FillEmpty))

    @alasio_task("GuildMaze")
    def maze(self):
        p = self.config.Maze
        rules = ",".join(
            name for name, enabled in (("speed", p.AllowSpeed), ("delay", p.AllowDelay)) if enabled
        )
        self.config.inspect_front(
            "maze",
            maze.visit,
            maze.Options(p.DailyLamps, rules, p.UnsafeRoom, p.RuneOrder, p.ClaimCycle, p.ReservePerLamp),
        )

    @alasio_task("DailyMission")
    def mission(self):
        p = self.config.Mission
        self.config.inspect_front(
            "mission",
            mission.visit,
            mission.Options(p.ClaimRows, p.ClaimTiers, p.SummonUnknown, p.EnhanceRune),
        )
