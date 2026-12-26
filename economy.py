import math
from datetime import timedelta
from random import randint

import rules
from engine import (
    active,
    add,
    available_troops,
    capacity,
    command,
    item,
    number,
    power,
    quantity,
    receive,
    require,
    require_troops,
    split_item_quantity,
    split_leading_number,
)


def used(p, turn):
    return p.get("production_count", 0) if p["production_hour"] == turn.hour else 0


def effective_power(p):
    boost = p.get("boost", 0) if "机械" in p["lines"] else 0
    return power(p) + boost


def use_production(p, turn):
    count = used(p, turn)
    require(count < rules.PRODUCTION_PER_HOUR, "本小时生产机会已用完，下个北京时间整点刷新。")
    p.update(production_hour=turn.hour, production_count=count + 1)
    return rules.PRODUCTION_PER_HOUR - count - 1


def produce(turn, needed):
    p = turn.player()
    use_production(p, turn)
    require(
        p["stable"] >= rules.MIN_PRODUCTION_STABILITY,
        f"稳定度不足 {rules.MIN_PRODUCTION_STABILITY}，请安排休假或观看演出。",
    )
    available = effective_power(p)
    require(
        active(p) > 0 and available >= needed, f"需要 {needed:,} 生产力，当前可用 {available:,}。"
    )
    wage = ((active(p) + 99) // 100) * p["wage"]
    add(p["stock"], "生产资料", -wage)
    p["boost"] = 0
    p["stable"] = min(100, max(0, p["stable"] + (1 if p["wage"] >= 10 else -2)))
    return wage


@command("入门", "签到")
def checkin(t, args):
    require(not args, "用法：签到。")
    p = t.player(create=True)
    require(p["checked"] != t.day, "今天已经签到。")
    yesterday = (t.now.date() - timedelta(days=1)).isoformat()
    streak = max(1, p["checkin_streak"]) + 1 if p["checked"] == yesterday else 1
    p["checked"] = t.day
    p["checkin_streak"] = streak
    workers = randint(*rules.CHECKIN_WORKERS)
    base = rules.CHECKIN_BASE_WORKERS
    oil = (workers * rules.CHECKIN_BASE_OIL + base // 2) // base
    steel = (workers * rules.CHECKIN_BASE_STEEL + base // 2) // base
    money = (workers * rules.CHECKIN_BASE_MONEY_CENTS + base * 50) // (base * 100)
    p["workers"] += workers
    receive(p, "石油", oil)
    receive(p, "钢铁", steel)
    p["money"] += money
    p["name"] = t.name
    remaining = rules.CHECKIN_BONUS_DAYS - streak % rules.CHECKIN_BONUS_DAYS
    details = [
        f"增加工人：{workers:,}",
        f"获得石油：{oil:,}",
        f"获得钢铁：{steel:,}",
        f"签到世界货币：+{money:,}",
        f"连续签到：{streak} 天（再签 {remaining} 天拿 {rules.CHECKIN_BONUS_MONEY:,} 世界货币）",
    ]
    if remaining == rules.CHECKIN_BONUS_DAYS:
        p["money"] += rules.CHECKIN_BONUS_MONEY
        details.append(f"连续签到奖励：+{rules.CHECKIN_BONUS_MONEY:,} 世界货币")
    return "\n".join(details)


@command("入门", "领取福利")
def welfare(t, args):
    p = t.player()
    require(not args and not p["welfare"], "新手福利仅可领取一次，指令无需参数。")
    p["welfare"] = True
    p["workers"] += rules.WELFARE_WORKERS
    receive(p, "生产资料", rules.WELFARE_SUPPLIES)
    receive(p, "石油", rules.WELFARE_OIL)
    receive(p, "钢铁", rules.WELFARE_STEEL)
    p["money"] += rules.WELFARE_MONEY
    return (
        f"增加工人：{rules.WELFARE_WORKERS:,}\n获得生产资料：{rules.WELFARE_SUPPLIES:,}"
        f"\n获得石油：{rules.WELFARE_OIL:,}\n获得钢铁：{rules.WELFARE_STEEL:,}"
        f"\n获得世界货币：+{rules.WELFARE_MONEY:,}"
    )


@command("入门", "领取厂房")
def factory(t, args):
    p = t.player()
    require(not args and p["factory"] == 0, "基础厂房仅可领取一次，指令无需参数。")
    p["factory"] = 10000
    return "获得厂房：1 座\n厂房容量：10,000 人"


@command("入门", "我的资料")
def profile(t, args):
    p = t.player()
    return (
        f"昵称：{p['name']}\n工人：{p['workers']:,}（参与生产 {active(p):,}，休假 {p['resting']:,}）"
        f"\n厂房：{int(p['factory'] > 0)} 座（可用容量 {capacity(p):,}/{p['factory']:,}）"
        f"\n工资：{p['wage']:,}\n稳定度：{p['stable']}"
        f"\n科技：{p['tech']} 级\n生产技术：{p['level']}/150 级"
        f"\n工人生产力：{active(p) * rules.WORKER_POWER:,}\n当前生产力：{power(p):,}"
        f"\n生产资料：{p['stock'].get('生产资料', 0):,}\n世界货币：{p['money']:,}"
        f"\n本小时生产次数剩余：{max(0, rules.PRODUCTION_PER_HOUR - used(p, t))}"
        f"\n军事行动点：{p['ap']}/{rules.MILITARY_AP_MAX}"
        f"\n私人军队：{p['army']:,} 名，可调动 {available_troops(p):,} 名"
    )


@command("经营", "库存", aliases=("我的库存",))
def inventory(t, args):
    p = t.player()
    return "\n".join(f"{k}：{v:,}" for k, v in p["stock"].items() if v) or "地面库存：空"


@command("查询", "我的飞机", aliases=("我的普通飞机",))
def aircraft_inventory(t, args):
    p = t.player()
    lines = []
    for plane in rules.FUEL:
        ground = p["stock"].get(plane, 0)
        underground = p["under"].get(plane, 0)
        line = f"{plane}：地面 {ground:,} 架｜地下 {underground:,} 架"
        if plane == "战斗机":
            line += f"｜巡航 {p['patrol']:,} 架"
        lines.append(line)
    return "\n".join(lines)


def setup_queries():
    for key in (
        *rules.RESOURCES,
        *(key for key in rules.RECIPES if key != "飞机"),
        *rules.SALVAGE_ONLY,
        "军队",
        "工人",
        "货币",
        "生产力",
        "稳定度",
        "科技",
    ):

        def query(t, args, key=key):
            p = t.player()
            stats = {
                "军队": p["army"],
                "货币": p["money"],
                "科技": p["tech"],
                "稳定度": p["stable"],
                "工人": p["workers"],
                "生产力": power(p),
            }
            return f"{key}：{stats.get(key, p['stock'].get(key, 0)):,}"

        aliases = tuple("我的" + a for a, b in rules.ITEM_ALIAS.items() if b == key)
        command("查询", "我的" + key, aliases=aliases)(query)


setup_queries()


@command("经营", "生产")
def supplies(t, args):
    require(not args, "用法：生产。")
    p = t.player()
    output = effective_power(p) // rules.SUPPLIES_POWER
    wage = produce(t, rules.SUPPLIES_POWER)
    receive(p, "生产资料", output)
    return f"产出生产资料：{output:,} 份\n发放工资：{wage:,} 份\n当前库存：{p['stock']['生产资料']:,} 份"


def mine(t, resource, base):
    wage = produce(t, rules.MINING_POWER)
    p = t.player()
    output = base * 3 // 2 if resource in p["lines"] else base
    receive(p, resource, output)
    return f"获得{resource}：{output:,}\n发放工资：{wage:,} 份"


@command("经营", "开采石油", aliases=("生产石油",))
def pump_oil(t, args):
    return mine(t, "石油", rules.OIL_YIELD)


@command("经营", "开采铁矿石")
def mine_iron(t, args):
    return mine(t, "铁矿石", rules.IRON_ORE_YIELD)


@command("经营", "炼制钢铁", "炼制钢铁 数量")
def smelt(t, args):
    n = quantity(args)
    require(t.available("炼钢厂"), "请先在本群建成炼钢厂。")
    p = t.player()
    ore = rules.ORE_PER_STEEL * n
    add(p["stock"], "铁矿石", -ore)
    wage = produce(t, rules.STEEL_POWER * n)
    receive(p, "钢铁", n)
    return f"消耗铁矿石：{ore:,}\n获得钢铁：{n:,}\n发放工资：{wage:,} 份"


@command("经营", "改进生产技术")
def industry(t, args):
    require(not args, "用法：改进生产技术。")
    p = t.player()
    require(p["level"] < 150, "生产技术已达到 150 级。")
    cost = 100 + 100 * p["level"] ** 2
    add(p["stock"], "生产资料", -cost)
    p["level"] += 1
    return f"消耗生产资料：{cost:,} 份\n生产技术升至：{p['level']} 级\n当前生产力：{power(p):,}"


@command("经营", "提升科技", "提升科技 [升级级数，默认1]")
def research(t, args):
    levels = quantity(args)
    p = t.player()
    require(p["hp"].get("科学院", 100) > 0, "科学院需要修复。")
    first_cost = 60 + 20 * p["tech"]
    last_cost = first_cost + 20 * (levels - 1)
    cost = levels * (first_cost + last_cost) // 2
    add(p["stock"], "生产资料", -cost)
    p["tech"] += levels
    return f"消耗生产资料：{cost:,} 份\n科技升至：{p['tech']} 级"


@command("经营", "设置工资", "设置工资 每百人工资")
def set_wage(t, args):
    require(len(args) == 1, "用法：设置工资 10。")
    wage = number(args[0])
    t.player()["wage"] = wage
    return f"每百名参与生产的工人工资设为 {wage}。"


@command("经营", "工人休假", "工人休假 人数")
def rest(t, args):
    n = quantity(args)
    p = t.player()
    require(n <= p["workers"] - p["resting"] - p["under"].get("工人", 0), "在岗工人人数不足。")
    use_production(p, t)
    p["resting"] += n
    p["stable"] = min(100, p["stable"] + 10)
    return f"{n} 名工人休假，稳定度 {p['stable']}。"


@command("经营", "召回工人", "召回工人 人数")
def recall(t, args):
    n = quantity(args)
    p = t.player()
    require(n <= p["resting"], "休假工人人数不足。")
    p["resting"] -= n
    return f"已召回 {n} 名工人。"


@command("经营", "扩建厂房", "扩建厂房 份数（每份 5 钢铁增加 1000 容量）")
def expand(t, args):
    p = t.player()
    require(p["factory"] > 0, "请先领取厂房。")
    n = quantity(args)
    add(p["stock"], "钢铁", -5 * n)
    p["factory"] += n * 1000
    return f"厂房总容量 {p['factory']}。"


def setup_lines():
    for line, cost in rules.LINE_COST.items():

        def build(t, args, line=line, cost=cost):
            p = t.player()
            require(not args, "搭建生产线指令无需参数。")
            require(not p["lines"], "只能搭建一条生产线，请先发送「拆除生产线。」")
            if line == "维护":
                require(
                    p["tech"] >= 35 and power(p) >= 70000, "维护线需要科技 35 和生产力 70,000。"
                )
            left = use_production(p, t)
            add(p["stock"], "钢铁", -cost)
            if line == "机械":
                p["boost"] = 0
            p["lines"].append(line)
            return f"已搭建：{line}生产线\n消耗钢铁：{cost}\n本小时剩余生产次数：{left}"

        command("生产线", "搭建" + line + "生产线")(build)


setup_lines()


@command("生产线", "拆除生产线")
def dismantle_line(t, args):
    p = t.player()
    require(p["lines"], "当前没有可拆除的生产线。")
    left = use_production(p, t)
    line = p["lines"].pop()
    if line == "机械":
        p["boost"] = 0
    return f"已拆除：{line}生产线\n本小时剩余生产次数：{left}"


@command("生产线", "我的生产线")
def view_lines(t, args):
    p = t.player()
    current = p["lines"][0] + "生产线" if p["lines"] else "暂无"
    details = [f"当前生产线：{current}"]
    if p["retired_lines"]:
        details.append("调整前的停用生产线：" + "、".join(p["retired_lines"]))
    return "\n".join(details)


@command("生产线", "维护机械", "维护机械 钢铁数")
def boost(t, args):
    p = t.player()
    require("机械" in p["lines"], "须先搭建机械生产线。")
    n = quantity(args)
    add(p["stock"], "钢铁", -n)
    p["boost"] = min(10**8, p.get("boost", 0) + n * 500)
    return f"下次生产力加成 {p['boost']}。"


@command("军工", "军工配方", "军工配方 [装备名]", joined_text=True)
def recipes(t, args):
    if args and item("".join(args)) in rules.SALVAGE_ONLY:
        return "获得途径：遗迹打捞。可发送「打捞掉落表。」查看概率。"
    keys = [item("".join(args))] if args else rules.RECIPES
    require(all(k in rules.RECIPES for k in keys), "装备名称有误。")
    return "战斗机、隐形轰炸机：遗迹打捞专属\n单位装备｜最低科技／基础生产力\n" + "\n".join(
        f"{k}｜{rules.RECIPES[k][0]} 级／{rules.RECIPES[k][1]:,}" for k in keys
    )


def setup_recipes():
    for key, (tech, cost, line) in rules.RECIPES.items():
        facility = key in rules.UNDERGROUND_CONTENTS

        def manufacture(t, args, key=key, tech=tech, cost=cost, line=line, facility=facility):
            n = quantity(args, 1 if facility or key == "预警机" else 10**9)
            p = t.player()
            if facility:
                require(not p["stock"].get(key, 0), f"你已经修建了{key}，每人限一座。")
            require(p["tech"] >= tech, f"{key}需要科技 {tech} 级，当前 {p['tech']} 级。")
            if line == rules.REQUIRED_RECIPE_LINE:
                require(line in p["lines"], f"请先搭建{line}生产线。")
            effective = rules.recipe_power(cost, line, p["lines"])
            wage = produce(t, effective * n)
            receive(p, key, n)
            result = f"修建完成：{key}" if facility else f"完成装备：{key} × {n:,}"
            return f"{result}\n使用生产力：{effective * n:,}\n发放工资：{wage:,} 份"

        verb = "修建" if facility else "生产"
        aliases = tuple(verb + a for a, b in rules.ITEM_ALIAS.items() if b == key)
        if facility:
            aliases += ("建造" + key,)
        if key == "地下机库":
            aliases += ("修建机库",)
        command("军工", verb + key, verb + key + " [数量]", aliases)(manufacture)


setup_recipes()


@command("交易", "兑换世界货币", "兑换世界货币 金额")
def exchange(t, args):
    n = quantity(args)
    p = t.player()
    add(p["stock"], "生产资料", -5 * n)
    alliance = t.city["alliances"].get(p["alliance"])
    tax = n * alliance["tax"] // 100 if alliance else 0
    if tax:
        add(alliance["stock"], "世界货币", tax)
    p["money"] += n - tax
    return f"兑换世界货币：{n:,}\n联军税：{tax:,}\n钱包余额：{p['money']:,}"


@command("交易", "转账", "转账@收款人100", ("转帐",))
def transfer(t, args):
    require(len(args) == 2, "用法：转账@收款人100。或转账QQ号,100。")
    _, buyer = t.target(args[0])
    n = number(args[1])
    p = t.player()
    require(p["money"] >= n, "钱包余额不足。")
    p["money"] -= n
    buyer["money"] += n
    return f"收款人：{buyer['name']}\n转账世界货币：{n:,}\n钱包余额：{p['money']:,}"


def setup_transport(verb, plane):
    @command("交易", verb, verb + "@收货人钢铁5")
    def transport(t, args):
        args = split_leading_number(args)
        cargo = split_item_quantity(args[1:])
        require(len(cargo) == 2, f"用法：{verb}@收货人钢铁5。")
        _, buyer = t.target(args[0])
        key, n = item(cargo[0]), number(cargo[1])
        require(key in rules.AIR_TRANSPORTABLE, "该物资不能空运。")
        require(t.available("机场"), "机场尚未启用。")
        p = t.player()
        planes = (n + rules.CARGO[plane] - 1) // rules.CARGO[plane]
        require(p["stock"].get(plane, 0) >= planes, f"本次需要 {plane} {planes} 架。")
        require_troops(p, rules.CREWS[plane] * planes, plane)
        oil = rules.FUEL[plane] * planes
        if key == "石油":
            require(p["stock"].get(key, 0) >= n + oil, f"运输货物加燃油共需 {n + oil} 单位石油。")
        add(p["stock"], "石油", -oil)
        add(p["stock"], key, -n)
        receive(buyer, key, n)
        return (
            f"收货人：{buyer['name']}\n送达{key}：{n:,}\n出动{plane}：{planes:,} 架\n耗油：{oil:,}"
        )


setup_transport("援助", "小型运输机")
setup_transport("运输", "大型运输机")


def city_recruit_remaining(player, day):
    recruited = player["city_recruited"] if player["city_recruit_day"] == day else 0
    return max(0, rules.CITY_RECRUIT_LIMIT - recruited)


@command("城市", "城市招募工人", "城市招募工人 [人数]")
def city_recruit(t, args):
    p = t.player()
    remaining = city_recruit_remaining(p, t.day)
    require(remaining > 0, "今日城市招募额度已用完，北京时间零点刷新。")
    recruits = quantity(args, rules.CITY_RECRUIT_LIMIT) if args else remaining
    require(recruits <= remaining, f"今日还可招募 {remaining} 名工人。")
    p["workers"] += recruits
    p.update(city_recruit_day=t.day, city_recruited=rules.CITY_RECRUIT_LIMIT - remaining + recruits)
    return f"增加工人：{recruits:,}\n当前工人：{p['workers']:,}\n今日剩余招募额度：{remaining - recruits:,} 人"


@command("城市", "查看城市")
def city_view(t, args):
    lines = [
        f"{k} {t.building(k)['progress']}%｜耐久 {t.building(k)['hp']}" for k in rules.BUILDINGS
    ]
    return (
        "本群城市｜市长 "
        + t.name_of(t.city["mayor"], empty="空缺")
        + f"｜驻军 {sum(t.city['garrison'].values())} 人｜铁穹 {t.city['iron']} 套、备弹 {t.city['ammo']} 发"
        + f"\n今日可招募工人：{city_recruit_remaining(t.player(), t.day):,} 人"
        + "\n"
        + "\n".join(lines)
    )


def setup_buildings():
    for key in rules.BUILDINGS:

        def build(t, args, key=key):
            b = t.building(key)
            require(b["progress"] < 100, "该设施已建成。")
            investment = quantity(args, 100) if args else 20
            progress = min(
                100 - b["progress"], investment * (2 if "基建" in t.player()["lines"] else 1)
            )
            cost = math.ceil(
                progress * rules.BUILD_COST / (200 if "基建" in t.player()["lines"] else 100)
            )
            add(t.player()["stock"], "生产资料", -cost)
            b["progress"] += progress
            t.city["buildings"][key] = b
            t.player()["contribution"] += cost
            return f"{key}建设进度 {b['progress']}%，本次使用 {cost} 生产资料。"

        command("城市", "修建" + key, "修建" + key + " [进度，默认20]")(build)


setup_buildings()


@command("城市", "维护设施", "维护设施 设施名 [次数]", joined_text=True)
def repair(t, args):
    args = split_item_quantity(args)
    require(1 <= len(args) <= 2, "用法：维护设施 厂房 1。")
    key = item(args[0])
    p = t.player()
    city = key in rules.BUILDINGS
    if city:
        require(key in t.city["buildings"], "该设施尚未开工。")
        b = t.building(key)
        hp = b["hp"]
    else:
        require(key in p["hp"], "该个人设施尚无损伤。")
        hp = p["hp"][key]
    require(hp < 100, "耐久已满。")
    n = min(quantity(args[1:]), (100 - hp + 9) // 10)
    add(p["stock"], "钢铁", -n * (3 if "维护" in p["lines"] else 5))
    hp = min(100, hp + 10 * n)
    if city:
        b["hp"] = hp
    else:
        p["hp"][key] = hp
    return f"{key}耐久恢复至 {hp}。"


@command("城市", "观看演出")
def theatre(t, args):
    require(t.available("剧院"), "本群剧院尚未启用。")
    p = t.player()
    add(p["stock"], "生产资料", -10)
    p["stable"] = min(100, p["stable"] + 5)
    return f"观看演出，稳定度 {p['stable']}。"


@command(
    "军工",
    "生产战斗机",
    "战斗机、隐形轰炸机由遗迹打捞获得",
    ("生产隐形飞机", "生产隐形轰炸机"),
)
def salvage_only(t, args):
    require(False, "战斗机和隐形轰炸机由遗迹打捞获得。可发送「打捞掉落表。」")
