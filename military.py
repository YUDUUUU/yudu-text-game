"""单次战斗的结算。状态和战报由同一个 Turn 提交。"""

import math
import random
import re
import secrets

import rules
from engine import (
    active,
    add,
    available_troops,
    capacity,
    command,
    item,
    number,
    player_target_id,
    power,
    quantity,
    receive,
    require,
    require_troops,
    return_undermanned_patrol,
    spend_ap,
    split_item_quantity,
    split_leading_number,
)


def deploy(t, plane, n, limit=None):
    p = t.player()
    require(t.available("机场"), "本群机场尚未启用。")
    require(p["hp"].get("机库", 100) > 0, "机库需要修复。")
    require(1 <= n, "数量须为正整数。")
    if limit is not None:
        require(n <= limit, f"本次最多出动 {limit} 架。")
    require(p["stock"].get(plane, 0) >= n, f"需要可用的{plane} {n} 架。")
    require_troops(p, rules.CREWS[plane] * n, plane)
    oil = n * rules.FUEL[plane]
    add(p["stock"], "石油", -oil)
    return oil


def losses(p, key, limit):
    loss = min(limit, p["stock"].get(key, 0))
    add(p["stock"], key, -loss)
    return loss


@command("陆军", "私人扩军", "私人扩军 人数")
def recruit(t, args):
    n = quantity(args)
    p = t.player()
    add(p["stock"], "生产资料", -2 * n)
    p["army"] += n
    return f"扩军 {n} 人，现有私人军队 {p['army']} 人。"


@command("陆军", "裁军", "裁军 人数")
def demob(t, args):
    n = quantity(args)
    p = t.player()
    require_troops(p, n, "裁军")
    add(p, "army", -n)
    return f"已裁军 {n} 人。"


@command("陆军", "增加军事行动点数", "增加军事行动点数 [点数]")
def refill(t, args):
    p = t.player()
    points = quantity(args)
    remaining = rules.MILITARY_AP_MAX - p["ap"]
    require(remaining > 0, f"军事行动点已满（{rules.MILITARY_AP_MAX} 点）。")
    require(points <= remaining, f"本次最多可增加 {remaining} 点。")
    cost = points * rules.MILITARY_AP_UNIT_COST
    add(p["stock"], "生产资料", -cost)
    p["ap"] += points
    return (
        f"增加军事行动点：+{points}\n消耗生产资料：{cost:,}"
        f"\n军事行动点：{p['ap']}/{rules.MILITARY_AP_MAX}"
    )


@command("查询", "我的行动点", aliases=("我的军事行动点数", "查询行动点"))
def action_points(t, args):
    return f"军事行动点：{t.player()['ap']}/{rules.MILITARY_AP_MAX}"


@command("陆军", "炮击", "炮击@玩家")
def shell(t, args):
    require(len(args) == 1, "用法：炮击@玩家。重炮门数按可用兵力自动计算。")
    uid, enemy = t.target(args[0])
    p = t.player()
    artillery = p["stock"].get("重炮", 0)
    crewed = available_troops(p) // rules.CREWS["重炮"]
    require(crewed > 0, f"炮击至少需要 {rules.CREWS['重炮']} 名可用私人军队。")
    require(artillery > 0, "没有可用重炮。")
    n = min(artillery, crewed)
    night = not 6 <= t.now.hour < 18
    if night:
        required = max(0, n - p["night_shots"])
        require(
            required == 0,
            f"夜间炮击还差 {required} 门次。请先发送「装填曳光弹。」",
        )
    spend_ap(p, 2)
    if night:
        p["night_shots"] -= n
    loss = 0
    for _ in range(n):
        if loss >= enemy["army"]:
            break
        loss += random.randint(*rules.ARTILLERY_DAMAGE)
    loss = min(enemy["army"], loss)
    enemy["army"] -= loss
    return_undermanned_patrol(enemy)
    night_result = f"\n剩余夜间发射额度：{p['night_shots']:,} 门次" if night else ""
    return t.report(
        f"出动重炮：{n} 门\n消耗行动点：2\n敌方私人军队损失：{loss:,} 人"
        f"\n敌军剩余：{enemy['army']:,} 人{night_result}",
        uid,
        victory=loss > 0,
        defender_loss=f"私人军队 {loss:,} 人",
    )


@command("陆军", "装填曳光弹", "装填曳光弹 [发数]")
def load_tracer(t, args):
    n = quantity(args)
    p = t.player()
    add(p["stock"], "曳光弹", -n)
    p["night_shots"] += n * rules.TRACER_GUNS
    return f"装填曳光弹：{n:,} 发\n剩余夜间发射额度：{p['night_shots']:,} 门次"


@command("陆军", "我的曳光弹")
def tracer_status(t, args):
    p = t.player()
    return (
        f"曳光弹库存：{p['stock'].get('曳光弹', 0):,} 发"
        f"\n剩余夜间发射额度：{p['night_shots']:,} 门次"
    )


@command("陆军", "军备配员")
def crew_table(t, args):
    names = {"隐形飞机": "隐形轰炸机"}
    entries = [f"{names.get(key, key)}：{crew} 人" for key, crew in rules.CREWS.items()]
    entries.extend(
        (
            "普通防空：自动拦截，每击落 1 架消耗 100 发地面防空弹药",
            "城防铁穹：自动拦截，消耗专用弹药",
        )
    )
    return "\n".join(entries)


@command("空军", "设置飞行编队", "设置飞行编队 架数")
def formation(t, args):
    require(len(args) == 1, "用法：设置飞行编队 3。")
    require(args[0].isascii() and args[0].isdigit(), "架数须为正整数。")
    n = int(args[0])
    require(n > 0, "架数须为正整数。")
    t.player().update(formation=n, formation_configured=True)
    return f"空袭出动架数：{n} 架"


def airstrike_formation(p):
    require(p["formation_configured"], "请先发送「设置飞行编队 架数。」")
    return p["formation"]


def airstrike_ap_cost(plane, n):
    return rules.AIRSTRIKE_BASE_AP[plane] + (n - 1) // rules.AIRSTRIKE_AP_BATCH


@command(
    "空军", "出动预览", "出动预览 [普通空袭／隐形轰炸]",
    ("空袭预览", "隐形轰炸预览"), joined_text=True,
)
def airstrike_preview(t, args):
    modes = {"普通空袭": "飞机", "隐形轰炸": "隐形飞机"}
    mode = args[0] if args else ("隐形轰炸" if t.action == "隐形轰炸预览" else "普通空袭")
    require(len(args) <= 1 and mode in modes, "用法：出动预览。或出动预览 隐形轰炸。")
    plane = modes[mode]
    p = t.player()
    n = airstrike_formation(p)
    lines = [f"出动方式：{mode}", f"已设编队：{n:,} 架"]
    requirements = (
        (plane, n, p["stock"].get(plane, 0), "架"),
        ("可用军队", n * rules.CREWS[plane], available_troops(p), "人"),
        ("石油", n * rules.FUEL[plane], p["stock"].get("石油", 0), "单位"),
        ("军事行动点", airstrike_ap_cost(plane, n), p["ap"], "点"),
    )
    for label, needed, held, unit in requirements:
        line = f"{label}：需 {needed:,} {unit}｜现有 {held:,} {unit}"
        if held < needed:
            line += f"｜缺 {needed - held:,} {unit}"
        lines.append(line)
    airport_ready = t.available("机场")
    hangar_ready = p["hp"].get("机库", 100) > 0
    if not airport_ready:
        lines.append("机场：未启用")
    if not hangar_ready:
        lines.append("机库：需要修复")
    if (
        airport_ready
        and hangar_ready
        and all(held >= needed for _, needed, held, _ in requirements)
    ):
        lines.append("出动条件：资源与设施齐备")
    return "\n".join(lines)


def intercept(enemy, n):
    if enemy is None:
        return 0
    down = min(n, enemy["stock"].get("防空弹药", 0) // 100)
    add(enemy["stock"], "防空弹药", -100 * down)
    return down


AIRSTRIKE_TARGETS = (*rules.DAMAGE, "厂房", "机库", "科学院", "铁路", "重炮")
AIRSTRIKE_LOSS_UNITS = {
    "军队": "人",
    "工人": "人",
    "石油": "单位",
    "生产资料": "份",
    "防空弹药": "发",
    "火箭弹": "发",
    "铁穹弹药": "发",
    "厂房": "点耐久",
    "机库": "点耐久",
    "科学院": "点耐久",
    "重炮": "门",
    "地堡": "点耐久",
    "地下工厂": "人",
    "地下机库": "架",
    "弹药库": "发",
}


def airstrike_losses(kind, loss, details, ammo):
    unit = AIRSTRIKE_LOSS_UNITS.get(kind, "")
    result = list(details)
    if not details or kind not in rules.UNDERGROUND_CONTENTS:
        result.insert(0, f"{kind} {loss:,} {unit}".rstrip())
    if ammo:
        result.append(f"拦截耗用防空弹药 {ammo:,} 发")
    return "，".join(result)


def damage_underground(enemy, facility, damage_scale):
    if damage_scale == 0:
        return 0, []
    stored = enemy["under"]
    if facility == "弹药库":
        loss = stored.pop("防空弹药", 0)
        return loss, [f"弹药库损失防空弹药：{loss:,} 发"]
    if facility == "地下工厂":
        loss = min(stored.get("工人", 0), damage_scale * rules.DAMAGE["工人"] // 100)
        add(stored, "工人", -loss)
        enemy["workers"] -= loss
        return loss, [f"地下工厂损失工人：{loss:,} 人"]

    limit = damage_scale * rules.UNDERGROUND_HANGAR_DAMAGE // 100
    destroyed = 0
    details = []
    for plane in rules.UNDERGROUND_CONTENTS[facility]:
        loss = min(stored.get(plane, 0), limit - destroyed)
        if loss:
            add(stored, plane, -loss)
            destroyed += loss
            details.append(f"地下机库损失{plane}：{loss:,} 架")
    return destroyed, details


def strike(t, kind, uid, enemy, hidden):
    p = t.player()
    n = airstrike_formation(p)
    plane = "隐形飞机" if hidden else "飞机"
    if kind == "厂房":
        require(enemy["factory"] > 0, "目标尚无厂房。")
    oil = deploy(t, plane, n)
    ap_cost = airstrike_ap_cost(plane, n)
    spend_ap(p, ap_cost)
    down = intercept(enemy, n)
    add(p["stock"], plane, -down)
    survivors = n - down
    damage_scale = survivors * (rules.STEALTH_DAMAGE_PERCENT if hidden else 100)
    details = []
    if kind in rules.UNDERGROUND_CONTENTS:
        loss, details = damage_underground(enemy, kind, damage_scale)
    elif kind == "军队":
        loss = min(enemy["army"], damage_scale * rules.DAMAGE[kind] // 100)
        enemy["army"] -= loss
        return_undermanned_patrol(enemy)
    elif kind == "工人":
        exposed = enemy["workers"] - enemy["resting"] - enemy["under"].get("工人", 0)
        loss = min(exposed, damage_scale * rules.DAMAGE[kind] // 100)
        enemy["workers"] -= loss
    elif kind in rules.DAMAGE:
        loss = losses(enemy, kind, damage_scale * rules.DAMAGE[kind] // 100)
    elif kind == "重炮":
        loss = losses(enemy, kind, damage_scale // 200)
    else:
        if kind == "铁路":
            hp = t.building(kind)["hp"]
        else:
            hp = enemy["hp"].get(kind, 100)
        loss = min(hp, damage_scale * 8 // 100)
        if kind == "铁路":
            t.city["buildings"][kind]["hp"] -= loss
        else:
            enemy["hp"][kind] = hp - loss
    summary = (
        f"出动{plane}：{n} 架\n消耗行动点：{ap_cost}\n耗油：{oil}\n被击落：{down} 架\n敌方防空耗弹：{down * 100}"
        f"\n返航：{survivors} 架\n目标{kind}损失：{loss:,}"
    )
    return t.report(
        "\n".join([summary, *details]),
        uid,
        hidden,
        victory=loss > 0,
        defender_loss=airstrike_losses(kind, loss, details, down * 100) if kind != "铁路" else None,
    )


def setup_strikes():
    targets = (*AIRSTRIKE_TARGETS, *rules.UNDERGROUND_CONTENTS)
    target_names = (
        *targets,
        *(a for a, k in rules.ITEM_ALIAS.items() if k in targets),
    )
    for verb, hidden in (("空袭", False), ("隐形轰炸", True)):

        def attack(t, args, hidden=hidden, verb=verb):
            usage = f"用法：{verb}@玩家。或{verb}工人@玩家。\n地下设施示例：{verb}地下工厂 坐标。"
            if t.action != verb:
                require(len(args) == 1, usage)
                args = [t.action.removeprefix(verb), args[0]]
                t.action = verb
            else:
                args = split_leading_number(args)
            require(len(args) in (1, 2), usage)
            target, selected = (
                (args[0], args[1] if len(args) == 2 else "军队")
                if player_target_id(args[0]) is not None
                else (args[-1], args[0])
            )
            kind = item(selected)
            require(kind in targets, "未知空袭目标。")
            require(kind != "铁路", "城市铁路使用「轰炸铁路」。")
            if kind in rules.UNDERGROUND_CONTENTS:
                intel = t.player()["underground_intel"].get(target.upper())
                require(
                    intel and intel["facility"] == kind and intel["expires"] > t.now.timestamp(),
                    f"请先用预警机侦察{kind}，并填写对应的有效坐标。",
                )
                uid = intel["target"]
                enemy = t.player(uid)
                require(enemy["stock"].get(kind, 0) > 0, f"目标尚未修建{kind}。")
            else:
                uid, enemy = t.target(target)
            return strike(t, kind, uid, enemy, hidden)

        aliases = tuple(verb + name for name in target_names)
        usage = f"{verb}[目标，默认军队]@玩家\n{verb}地下设施 坐标"
        command("空军", verb, usage, aliases, joined_text=True)(attack)


setup_strikes()


@command("空军", "轰炸铁路")
def railway(t, args):
    require(t.building("铁路")["progress"] > 0, "本群尚无铁路。")
    uid = t.city["mayor"]
    enemy = t.player(uid) if uid else None
    return strike(t, "铁路", uid, enemy, False)


@command("空军", "侦察", "侦察@玩家")
def recon(t, args):
    require(len(args) == 1, "用法：侦察@玩家。")
    uid, enemy = t.target(args[0])
    oil = deploy(t, "侦察机", 1)
    p = t.player()
    spend_ap(p, 1)
    down = intercept(enemy, 1)
    crew_loss = down * rules.CREWS["侦察机"]
    if down:
        add(p["stock"], "侦察机", -down)
        p["army"] -= crew_loss
    on_ground = enemy["workers"] - enemy["under"].get("工人", 0)
    used = enemy.get("production_count", 0) if enemy["production_hour"] == t.hour else 0
    garrison = t.city["garrison"].get(uid, 0)
    formation_status = f"{enemy['formation']:,} 架" if enemy["formation_configured"] else "未设置"
    lines = [
        f"侦察对象：{enemy['name']}",
        f"耗油：{oil}\n消耗行动点：1",
        f"侦察机被击落：{down} 架\n配员损失：{crew_loss} 名\n敌方防空耗弹：{down * 100} 发",
        f"地面工人：{on_ground:,} 名（参与生产 {active(enemy):,}，休假 {enemy['resting']:,}）",
        f"厂房容量：{capacity(enemy):,}/{enemy['factory']:,} 人",
        f"科技：{enemy['tech']} 级\n生产技术：{enemy['level']} 级\n生产力：{power(enemy):,}",
        f"每百人工资：{enemy['wage']:,}\n稳定度：{enemy['stable']}\n世界货币：{enemy['money']:,}",
        f"生产线：{'、'.join(enemy['lines']) or '无'}",
        f"本小时生产次数剩余：{max(0, rules.PRODUCTION_PER_HOUR - used)}",
        f"私人军队：{enemy['army']:,} 名（可调动 {available_troops(enemy):,} 名）",
        f"巡航战斗机：{enemy['patrol']:,} 架\n城市驻军：{garrison:,} 名",
        f"待战部队：{enemy.get('staged', 0):,} 名\n军事行动点：{enemy['ap']}",
        f"出动编队：{formation_status}",
        f"联军：{enemy['alliance'] or '无'}\n夜间炮击额度：{enemy['night_shots']:,} 门次",
        "地面设施耐久：" + "、".join(
            f"{facility} {enemy['hp'].get(facility, 100)}" for facility in ("厂房", "机库", "科学院")
        ),
        "地面库存",
        f"防空弹药：{enemy['stock'].get('防空弹药', 0):,} 发",
    ]
    lines.extend(
        f"{key}：{value:,}"
        for key, value in enemy["stock"].items()
        if value and key not in rules.UNDERGROUND_CONTENTS and key != "防空弹药"
    )
    return "\n".join(lines)


@command(
    "空军",
    "预警侦察",
    "预警侦察地下工厂@玩家\n预警侦察地下机库@玩家\n预警侦察弹药库@玩家",
    ("预警侦察地下工厂", "预警侦察地下机库", "预警侦察弹药库", "预警侦察地下弹药库"),
)
def underground_recon(t, args):
    usage = "用法：预警侦察地下工厂@玩家。"
    facility_name = t.action.removeprefix("预警侦察")
    if facility_name:
        require(len(args) == 1, usage)
        target = args[0]
    else:
        args = split_leading_number(args)
        require(len(args) == 2, usage)
        target, facility_name = args if player_target_id(args[0]) is not None else args[::-1]
    facility = item(facility_name)
    require(facility in rules.UNDERGROUND_CONTENTS, "请选择地下工厂、地下机库或弹药库。")
    uid, enemy = t.target(target)
    require(enemy["stock"].get(facility, 0) > 0, f"目标尚未修建{facility}。")
    oil = deploy(t, "预警机", 1)
    p = t.player()
    spend_ap(p, 2)
    now = t.now.timestamp()
    intel = {
        code: sighting
        for code, sighting in p["underground_intel"].items()
        if sighting["expires"] > now
        and (sighting["target"], sighting["facility"]) != (uid, facility)
    }
    code = "U-" + secrets.token_hex(6).upper()
    intel[code] = {"target": uid, "facility": facility, "expires": now + rules.UNDERGROUND_RECON_SECONDS}
    p["underground_intel"] = intel
    hours = rules.UNDERGROUND_RECON_SECONDS // 3600
    return (
        f"侦察目标：{enemy['name']}的{facility}\n设施坐标：{code}\n有效期：{hours} 小时"
        f"\n耗油：{oil}\n消耗行动点：2\n轰炸指令：空袭{facility} {code}。"
    )


@command("空军", "战斗机巡航", "战斗机巡航 架数")
def patrol(t, args):
    n = quantity(args, 10)
    p = t.player()
    require(p["patrol"] + n <= 10, "巡航编队最多 10 架。")
    oil = deploy(t, "战斗机", n, 10)
    spend_ap(p, 1)
    add(p["stock"], "战斗机", -n)
    p["patrol"] += n
    return f"巡航新增 {n} 架，耗油 {oil}。"


@command("空军", "战斗机返航")
def land(t, args):
    p = t.player()
    n = p["patrol"]
    require(n > 0, "没有巡航中的战斗机。")
    receive(p, "战斗机", n)
    p["patrol"] = 0
    return f"{n} 架战斗机返航。"


@command("空军", "发起空战", "发起空战@玩家 [架数]")
def dogfight(t, args):
    require(1 <= len(args) <= 2, "用法：发起空战@玩家。也可填写出动架数，例如发起空战@玩家3。")
    uid, enemy = t.target(args[0])
    require(enemy["patrol"] > 0, "目标没有巡航中的战斗机。")
    p = t.player()
    n = quantity(args[1:]) if len(args) == 2 else p["patrol"] or p["formation"]
    oil = 0
    if p["patrol"]:
        require(n <= p["patrol"], "巡航编队数量不足。")
    else:
        oil = deploy(t, "战斗机", n)
    spend_ap(p, 2)
    loss = min(n, enemy["patrol"])
    enemy["patrol"] -= loss
    if p["patrol"]:
        p["patrol"] -= loss
    else:
        add(p["stock"], "战斗机", -loss)
    return t.report(
        f"空战出动 {n} 架，耗油 {oil}，双方各损失 {loss} 架。",
        uid,
        victory=loss > 0,
        defender_loss=f"巡航战斗机 {loss:,} 架",
    )


def setup_rockets():
    for verb, key in (("火箭弹攻击学校", "学校"), ("火箭攻击军事基地", "军事基地")):

        def rocket(t, args, key=key):
            n = quantity(args, 5)
            p = t.player()
            require(t.building(key)["progress"] > 0, f"{key}尚未开工。")
            require(p["stock"].get("火箭炮", 0) >= n, "火箭炮数量不足。")
            require_troops(p, rules.CREWS["火箭炮"] * n, "火箭炮")
            spend_ap(p, 3)
            add(p["stock"], "火箭弹", -n)
            blocked = min(n, t.city["iron"], t.city["ammo"])
            t.city["ammo"] -= blocked
            b = t.building(key)
            damage = min(b["hp"], 15 * (n - blocked))
            b["hp"] -= damage
            return t.report(f"发射火箭弹：{n} 发\n被拦截：{blocked} 发\n{key}损失：{damage} 耐久")

        command("陆军", verb, verb + " 发数")(rocket)


setup_rockets()


@command("城防", "部署铁穹", "部署铁穹 套数 备弹数")
def dome(t, args):
    require(len(args) == 2, "用法：部署铁穹 2 3。或部署铁穹2,3。")
    n, ammo = number(args[0]), number(args[1])
    p = t.player()
    add(p["stock"], "铁穹", -n)
    add(p["stock"], "铁穹弹药", -ammo)
    t.city["iron"] += n
    t.city["ammo"] += ammo
    return f"本城部署铁穹 {t.city['iron']} 套，备弹 {t.city['ammo']}。"


def garrison(t, n):
    troops = t.city["garrison"]
    require_troops(t.player(), n, "驻军")
    require(not troops or t.uid in troops or t.uid == t.city["mayor"], "城内已有其他驻军。")
    if not troops:
        require(n >= 100, "控制空城须留驻至少 100 人。")
        t.city["mayor"] = t.uid
        t.city["controller"] = t.uid
    add(t.player(), "army", -n)
    add(troops, t.uid, n)


@command("城防", "驻军", "驻军 人数")
def occupy(t, args):
    n = quantity(args)
    garrison(t, n)
    return t.report(f"驻军 {n} 人，城内共 {sum(t.city['garrison'].values())} 人。")


@command("城防", "撤回驻军", "撤回驻军 人数")
def withdraw(t, args):
    n = quantity(args)
    troops = t.city["garrison"]
    add(troops, t.uid, -n)
    if not troops[t.uid]:
        del troops[t.uid]
    if not troops:
        t.city["mayor"] = ""
        t.city["controller"] = ""
    t.player()["army"] += n
    return f"撤回驻军 {n} 人。"


@command("城防", "任命市长", "任命市长@玩家")
def appoint(t, args):
    require(
        t.city.get("controller", t.city["mayor"]) == t.uid and len(args) == 1,
        "须由城权持有人任命本群玩家。",
    )
    uid, other = t.target(args[0])
    t.city["mayor"] = uid
    return f"已任命 {other['name']} 为市长。"


def setup_sieges():
    for verb, siege in (("发动巷战", False), ("围攻城市", True)):

        def assault(t, args, siege=siege):
            n = quantity(args)
            troops = t.city["garrison"]
            require(t.uid not in troops, "你已有部队驻守本城。")
            defenders = sum(troops.values())
            require(defenders or siege, "空城没有可交战驻军。")
            p = t.player()
            staged = min(n, p.get("staged", 0))
            require(n - staged <= available_troops(p), "可用私人军队和待战兵力不足。")
            if siege:
                require(n > 3 * defenders, "围攻人数须超过驻军的 3 倍。")
            spend_ap(p, 5 if siege else 3)
            own_loss = min(n, math.ceil(defenders * (50 if siege else 15) / 100))
            enemy_loss = min(defenders, math.ceil((defenders * 60 if siege else n * 25) / 100))
            p["staged"] = p.get("staged", 0) - staged
            p["army"] += staged - own_loss
            remaining = enemy_loss
            for owner in list(troops):
                killed = min(remaining, troops[owner])
                remaining -= killed
                troops[owner] -= killed
                if troops[owner] == 0:
                    del troops[owner]
            captured = siege and not troops and n - own_loss >= 100
            if not troops:
                t.city["mayor"] = ""
                t.city["controller"] = ""
            if captured:
                garrison(t, 100)
            return t.report(
                f"进攻方损失 {own_loss}，守军损失 {enemy_loss}。"
                + ("已留驻 100 人并取得城权。" if captured else "行动结束。")
            )

        command("城防", verb, verb + " 人数")(assault)


setup_sieges()


@command("城防", "空降驻军", "空降驻军 出动人数 留驻人数")
def airborne(t, args):
    require(len(args) == 2, "用法：空降驻军 120 100。或空降驻军120,100。")
    n, stay = map(number, args)
    p = t.player()
    require(stay <= n <= available_troops(p), "请核对可用兵力及留驻人数。")
    require(t.available("机场"), "需要可用机场。")
    # Use the cheapest available combination for a whole flight.
    big_stock = p["stock"].get("大型运输机", 0)
    small_stock = p["stock"].get("小型运输机", 0)
    big_capacity, small_capacity = rules.CARGO["大型运输机"], rules.CARGO["小型运输机"]
    big_fuel, small_fuel = rules.FUEL["大型运输机"], rules.FUEL["小型运输机"]
    big = min(n // big_capacity, big_stock)
    left = n - big * big_capacity
    small = (left + small_capacity - 1) // small_capacity
    if big < big_stock and (small > small_stock or small * small_fuel >= big_fuel):
        big += 1
        small = 0
    require(small <= small_stock, "可用运输机运力不足。")
    crew = big * rules.CREWS["大型运输机"] + small * rules.CREWS["小型运输机"]
    require_troops(p, n + crew, "空降部队与运输机配员")
    oil = big * big_fuel + small * small_fuel
    add(p["stock"], "石油", -oil)
    spend_ap(p, 3)
    if not t.city["garrison"] or t.uid in t.city["garrison"] or t.uid == t.city["mayor"]:
        garrison(t, stay)
        return t.report(f"出动 {n} 人，完成驻军 {stay} 人，耗油 {oil}。")
    add(p, "army", -stay)
    p["staged"] = p.get("staged", 0) + stay
    return t.report(f"空降 {n} 人，留驻 {stay} 人待战，可用于巷战或围攻，耗油 {oil}。")


@command("城防", "撤回待战", "撤回待战 人数")
def recall_staged(t, args):
    n = quantity(args)
    p = t.player()
    require(n <= p.get("staged", 0), "待战兵力不足。")
    p["staged"] -= n
    p["army"] += n
    return f"撤回待战部队 {n} 人。"


def setup_storage():
    facilities = {
        cargo: facility for facility, contents in rules.UNDERGROUND_CONTENTS.items() for cargo in contents
    }
    units = {"工人": "人", "防空弹药": "发"}
    for facility, contents in rules.UNDERGROUND_CONTENTS.items():

        def stored_inventory(t, args, facility=facility, contents=contents):
            p = t.player()
            if not p["stock"].get(facility, 0):
                return f"状态：尚未修建\n修建指令：修建{facility}。"
            stored = p["under"]
            return "\n".join(
                f"{key}：{stored[key]:,} {units.get(key, '架')}" for key in contents if stored.get(key, 0)
            ) or "当前存放：空"

        aliases = ("我的地下弹药库",) if facility == "弹药库" else ()
        command("城防", "我的" + facility, aliases=aliases)(stored_inventory)

    for verb, underground in (("转入地下", True), ("转入地面", False)):

        def move(t, args, underground=underground, verb=verb):
            args = split_item_quantity(args)
            require(len(args) == 2, f"用法：{verb} 物资 数量。")
            key, n = item(args[0]), number(args[1])
            p = t.player()
            require(key in facilities, "地下库存支持工人、飞机与防空弹药。")
            require(p["stock"].get(facilities[key], 0) > 0, f"请先修建{facilities[key]}。")
            if key == "工人":
                if underground:
                    require(
                        n <= p["workers"] - p["resting"] - p["under"].get(key, 0), "在岗工人不足。"
                    )
                add(p["under"], key, n if underground else -n)
            elif underground:
                add(p["stock"], key, -n)
                add(p["under"], key, n)
            else:
                add(p["under"], key, -n)
                receive(p, key, n)
            return f"调拨完成。地下{key} {p['under'].get(key, 0)}。"

        command("城防", verb, verb + " 物资 数量", joined_text=True)(move)


setup_storage()


@command("陆军", "革命", "革命@玩家")
def revolution(t, args):
    require(len(args) == 1, "用法：革命@玩家。")
    uid, enemy = t.target(args[0])
    p = t.player()
    helpers = enemy["resting"] + enemy["under"].get("工人", 0)
    n = min(rules.REVOLUTION_LIMIT, enemy["workers"] - helpers)
    require(n > 0, "对方暂无可转移的在岗工人。")
    require(p["stable"] >= rules.REVOLUTION_STABILITY, "稳定度不足。")
    spend_ap(p, rules.REVOLUTION_AP)
    p["stable"] -= rules.REVOLUTION_STABILITY
    enemy["workers"] -= n
    p["workers"] += n
    return t.report(
        f"增加工人：{n:,}\n消耗行动点：{rules.REVOLUTION_AP}\n消耗稳定度：{rules.REVOLUTION_STABILITY}",
        uid,
        defender_loss=f"工人 {n:,} 人",
    )


def report_actor(t, actor, hidden, source_alliance):
    if not hidden or actor == t.uid:
        return t.name_of(actor)
    alliance = t.player()["alliance"]
    may_see_actor = (
        source_alliance == alliance and t.city["alliances"].get(alliance, {}).get("chief") == t.uid
    )
    return t.name_of(actor) if may_see_actor else "未知"


def legacy_defender_loss(action, body):
    patterns = {
        "炮击": (r"敌方私人军队损失：([\d,]+)", "私人军队", "人"),
        "发起空战": (r"双方各损失 ([\d,]+) 架", "巡航战斗机", "架"),
        "革命": (r"增加工人：([\d,]+)", "工人", "人"),
    }
    if action in patterns:
        pattern, label, unit = patterns[action]
        match = re.search(pattern, body)
        if match:
            return f"{label} {match[1]} {unit}"
    elif action in ("空袭", "隐形轰炸"):
        match = re.search(r"^目标([^\n]+?)损失：([\d,]+)", body, re.MULTILINE)
        if match:
            ammo = re.search(r"^敌方防空耗弹：([\d,]+)", body, re.MULTILINE)
            details = [
                line for line in body.splitlines()
                if line.startswith(("弹药库损失", "地下工厂损失", "地下机库损失"))
            ]
            spent = int(ammo[1].replace(",", "")) if ammo else 0
            return airstrike_losses(match[1], int(match[2].replace(",", "")), details, spent)
    return "旧战报未记录明细"


@command("陆军", "查看历史记录")
def incoming_attacks(t, args):
    rows = t.db.execute(
        "SELECT actor, hidden, time, action, alliance, defender_loss, body FROM reports "
        "WHERE target=? AND action IN ('炮击','空袭','隐形轰炸','发起空战','革命') "
        "ORDER BY id DESC LIMIT 10",
        (t.uid,),
    )
    entries = []
    for actor, hidden, stamp, action, alliance, loss, body in rows:
        who = report_actor(t, actor, hidden, alliance)
        entries.append(f"{stamp[:16].replace('T', ' ')}｜袭击者：{who}｜方式：{action}")
        entries.append(f"损失：{loss if loss is not None else legacy_defender_loss(action, body)}")
    return "\n".join(entries) or "暂无受击记录。"


@command("陆军", "战报", aliases=("历史空袭", "联军历史炮击", "联军历史空袭"))
def reports(t, args):
    clauses = []
    params = []
    if t.action.startswith("联军"):
        name = t.player()["alliance"]
        require(name, "请先加入联军。")
        clauses.append("alliance=?")
        params.append(name)
    if "空袭" in t.action:
        clauses.append("action IN ('空袭','隐形轰炸','轰炸铁路')")
    elif "炮击" in t.action:
        clauses.append("action='炮击'")
    query = "SELECT id,actor,target,hidden,time,body,alliance FROM reports"
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    rows = t.db.execute(query + " ORDER BY id DESC LIMIT 10", params)
    output = []
    for i, actor, target, hidden, stamp, body, source_alliance in rows:
        who = report_actor(t, actor, hidden, source_alliance)
        output.append(f"#{i} {stamp[5:16]} 发起 {who} → {t.name_of(target, empty='本城')}｜{body}")
    return "\n".join(output) or "暂无战报。"
