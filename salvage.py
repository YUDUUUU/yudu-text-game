"""遗迹打捞的出航、返航与掉落入库。"""

import json
import math
import random
from collections import Counter
from datetime import datetime

import rules
from engine import (
    BEIJING,
    add,
    command,
    encode,
    migrate_fighters,
    quantity,
    require,
)

REWARD_NAMES = {"隐形飞机": "隐形轰炸机"}


def flight_minutes(boats):
    return min(10 + 6 * (boats - 1), 120)


def roll_rewards(boats):
    keys = random.choices(
        list(rules.SALVAGE_REWARDS),
        [reward[0] for reward in rules.SALVAGE_REWARDS.values()],
        k=boats,
    )
    rewards = Counter()
    for key in keys:
        _, minimum, maximum = rules.SALVAGE_REWARDS[key]
        rewards[key] += random.randint(minimum, maximum)
    return dict(rewards)


def claim_rewards(t, boats, rewards):
    player = t.player()
    stock = player["stock"]
    add(stock, "打捞船", boats)
    lost_ammo = 0
    for key, count in rewards.items():
        if key == "世界货币":
            player["money"] += count
            continue
        if key == "防空弹药":
            held = stock.get(key, 0)
            count = min(count, max(0, rules.GROUND_AA_AMMO_CAP - held))
            lost_ammo = rewards[key] - count
            rewards[key] = count
        add(stock, key, count)
    t.db.execute(
        "UPDATE salvage_runs SET settled=1, rewards=?, lost_ammo=? WHERE player_id=?",
        (encode(rewards), lost_ammo, t.uid),
    )
    return lost_ammo


@command("城市", "遗迹打捞", "遗迹打捞（查进度或领取）\n遗迹打捞 艘数1～20（出航）", ("我的打捞",))
def launch(t, args):
    if not args:
        return status(t)
    require(t.action != "我的打捞", "用法：遗迹打捞1。")
    boats = quantity(args, rules.SALVAGE_LIMIT)
    previous = t.db.execute(
        "SELECT due_at FROM salvage_runs WHERE player_id=? AND settled=0", (t.uid,)
    ).fetchone()
    if previous:
        if previous[0] <= t.now.timestamp():
            require(False, "船队已返航。请先发送「遗迹打捞。」领取船只和奖励。")
        require(False, "已有打捞船在外。发送「遗迹打捞。」查看进度。")
    p = t.player()
    require(t.available("港口") or t.available("运河"), "需要可用的港口或运河。")
    add(p["stock"], "打捞船", -boats)
    fuel = rules.SALVAGE_FUEL * boats
    add(p["stock"], "石油", -fuel)
    minutes = flight_minutes(boats)
    due = t.now.timestamp() + 60 * minutes
    t.db.execute(
        "INSERT OR REPLACE INTO salvage_runs (player_id, boats, due_at, rewards) VALUES (?,?,?,?)",
        (t.uid, boats, due, encode(roll_rewards(boats))),
    )
    return (
        f"出动打捞船：{boats} 艘\n耗油：{fuel}\n返航用时：{minutes} 分钟"
        f"\n预计返航：{datetime.fromtimestamp(due, BEIJING):%m-%d %H:%M}\n查询进度或领取：遗迹打捞。"
    )


def status(t):
    row = t.db.execute(
        "SELECT boats, due_at, rewards, settled, lost_ammo FROM salvage_runs WHERE player_id=?",
        (t.uid,),
    ).fetchone()
    if not row:
        return "状态：暂无船队\n出航示例：遗迹打捞1。"
    boats, due, raw_rewards, settled, lost_ammo = row
    timestamp = datetime.fromtimestamp(due, BEIJING)
    remaining = due - t.now.timestamp()
    if not settled and remaining > 0:
        countdown = f"{math.ceil(remaining)} 秒" if remaining < 60 else f"{math.ceil(remaining / 60)} 分钟"
        return (
            f"状态：打捞中\n出动打捞船：{boats} 艘\n剩余返航时间：{countdown}"
            f"\n预计返航：{timestamp:%m-%d %H:%M}"
        )
    if not settled and t.action == "我的打捞":
        return f"状态：已返航，待领取\n返航时间：{timestamp:%m-%d %H:%M}\n领取指令：遗迹打捞。"
    rewards = json.loads(raw_rewards)
    migrate_fighters(rewards)
    if not settled:
        lost_ammo = claim_rewards(t, boats, rewards)
    details = ["状态：已领取", f"已返航：{boats} 艘", f"返航时间：{timestamp:%m-%d %H:%M}"]
    for key, count in rewards.items():
        if count:
            details.append(f"获得{REWARD_NAMES.get(key, key)}：{count:,}")
    if lost_ammo:
        details.append(f"超出库存上限的防空弹药：{lost_ammo:,} 发")
    return "\n".join(details)


@command("城市", "打捞掉落表")
def drop_table(t, args):
    total = sum(weight for weight, _, _ in rules.SALVAGE_REWARDS.values())
    details = ["每艘打捞船独立抽取 1 项"]
    for key, (weight, minimum, maximum) in rules.SALVAGE_REWARDS.items():
        amount = str(minimum) if minimum == maximum else f"{minimum}～{maximum}"
        details.append(f"{REWARD_NAMES.get(key, key)}：{weight * 100 / total:g}%｜{amount}")
    return "\n".join(details)
