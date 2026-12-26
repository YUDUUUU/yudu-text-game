"""QQ 文游的内测数值，改动后重启生效。"""

CHECKIN_WORKERS = (150, 300)
CHECKIN_BASE_WORKERS = 126
CHECKIN_BASE_OIL = 177
CHECKIN_BASE_STEEL = 99
CHECKIN_BASE_MONEY_CENTS = 7723
CITY_RECRUIT_LIMIT = 500
CHECKIN_BONUS_DAYS = 3
CHECKIN_BONUS_MONEY = 100
WELFARE_WORKERS = 2000
WELFARE_SUPPLIES = 6000
WELFARE_OIL = 2000
WELFARE_STEEL = 100
WELFARE_MONEY = 1000
TRACER_GUNS = 10
MILITARY_AP_MAX = 120
MILITARY_AP_START = 12
MILITARY_AP_PER_HOUR = 2
MILITARY_AP_UNIT_COST = 100
AIRSTRIKE_BASE_AP = {"飞机": 3, "隐形飞机": 4}
AIRSTRIKE_AP_BATCH = 10
ARTILLERY_DAMAGE = (10, 30)
CREWS = {
    "重炮": 20,
    "火箭炮": 30,
    "飞机": 40,
    "战斗机": 40,
    "隐形飞机": 60,
    "侦察机": 10,
    "预警机": 30,
    "小型运输机": 6,
    "大型运输机": 20,
}
SALVAGE_LIMIT = 20
SALVAGE_FUEL = 50
OIL_YIELD = 100
IRON_ORE_YIELD = 16
SALVAGE_ONLY = ("战斗机", "隐形飞机")
# 每艘船独立抽取一项。配置为万分比权重、最少数量、最多数量。
SALVAGE_REWARDS = {
    "生产资料": (2500, 120, 240),
    "石油": (1900, 40, 120),
    "铁矿石": (1700, 10, 22),
    "钢铁": (1200, 4, 10),
    "世界货币": (900, 15, 60),
    "曳光弹": (700, 1, 3),
    "防空弹药": (500, 100, 400),
    "火箭弹": (200, 1, 4),
    "铁穹弹药": (150, 1, 3),
    "侦察机": (80, 1, 1),
    "小型运输机": (70, 1, 1),
    "重炮": (60, 1, 1),
    "隐形飞机": (30, 1, 1),
    "战斗机": (10, 1, 1),
}
BUILD_COST = 100  # 公共项目每完成 100% 共花 100 份生产资料
REVOLUTION_AP = 3
REVOLUTION_STABILITY = 5
REVOLUTION_LIMIT = 20
CARGO = {"小型运输机": 20, "大型运输机": 200}
FUEL = {
    "飞机": 15,
    "战斗机": 15,
    "隐形飞机": 40,
    "小型运输机": 10,
    "大型运输机": 40,
    "侦察机": 8,
    "预警机": 20,
}
LINE_COST = {
    "石油": 10,
    "铁矿石": 10,
    "飞机": 15,
    "陆军": 15,
    "高科技": 20,
    "基建": 40,
    "海军": 40,
    "机械": 30,
    "维护": 35,
}
RESOURCES = ("生产资料", "铁矿石", "钢铁", "石油")
AIR_TRANSPORTABLE = (*RESOURCES, "防空弹药", "火箭弹", "铁穹弹药")
WORKER_POWER = 10
PRODUCTION_PER_HOUR = 3
MIN_PRODUCTION_STABILITY = 20
SUPPLIES_POWER = 20
MINING_POWER = 2_000
STEEL_POWER = 200
ORE_PER_STEEL = 2
GROUND_AA_AMMO_CAP = 50_000
UNDERGROUND_RECON_SECONDS = 2 * 3600
# 最低科技、单位生产力、适用生产线
RECIPES = {
    "飞机": (10, 20000, "飞机"),
    "小型运输机": (4, 6000, "飞机"),
    "大型运输机": (10, 18000, "飞机"),
    "侦察机": (9, 12000, "飞机"),
    "预警机": (24, 80000, "高科技"),
    "重炮": (12, 60000, "陆军"),
    "火箭炮": (18, 75000, "陆军"),
    "火箭弹": (10, 2000, "陆军"),
    "防空弹药": (6, 200, "飞机"),
    "铁穹": (26, 100000, "高科技"),
    "铁穹弹药": (20, 4000, ""),
    "地下工厂": (20, 64000, ""),
    "地下机库": (18, 56000, ""),
    "弹药库": (8, 14000, ""),
    "打捞船": (8, 12000, "海军"),
}
REQUIRED_RECIPE_LINE = "海军"


def recipe_power(base, line, active_lines):
    if line in ("飞机", "陆军", "高科技") and line in active_lines:
        return base // 2
    return base


BUILDINGS = ("炼钢厂", "机场", "学校", "铁路", "公路", "港口", "运河", "剧院", "军事基地")
UNDERGROUND_CONTENTS = {
    "地下工厂": ("工人",),
    "地下机库": tuple(FUEL),
    "弹药库": ("防空弹药",),
}
ITEM_ALIAS = {
    "运输机": "小型运输机",
    "普通飞机": "飞机",
    "隐形轰炸机": "隐形飞机",
    "火箭弹药": "火箭弹",
    "火箭炮弹": "火箭弹",
    "生活资料": "生产资料",
    "工厂": "厂房",
    "油库": "石油",
    "地下弹药库": "弹药库",
}
STEALTH_DAMAGE_PERCENT = 80
UNDERGROUND_HANGAR_DAMAGE = 2
DAMAGE = {
    "军队": 120,
    "工人": 10,
    "石油": 40,
    "生产资料": 100,
    "铁矿石": 6,
    "钢铁": 4,
    "防空弹药": 40,
    "火箭弹": 2,
    "铁穹弹药": 2,
}
