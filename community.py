import rules
from engine import (
    add,
    command,
    item,
    number,
    require,
    require_troops,
    split_item_quantity,
    split_leading_number,
)


def membership(t, management=False):
    alliance = t.city["alliances"].get(t.player()["alliance"])
    require(alliance, "请先加入联军。")
    if management:
        require(t.uid in (alliance["chief"], alliance["deputy"]), "需要指挥官或副指挥权限。")
    return alliance


@command("联军", "组建联军", "组建联军 名称", joined_text=True)
def create(t, args):
    require(len(args) == 1 and len(args[0]) <= 12, "请输入不超过 12 个字的联军名。")
    name = args[0]
    p = t.player()
    require(not p["alliance"] and name not in t.city["alliances"], "已加入联军，或该名称已使用。")
    t.city["alliances"][name] = {
        "chief": t.uid,
        "deputy": "",
        "members": [t.uid],
        "invited": [],
        "stock": {},
        "government": "原始",
        "tax": 0,
    }
    p["alliance"] = name
    return f"已组建联军「{name}」。"


@command("联军", "邀请加入联军", "邀请加入联军@玩家")
def invite(t, args):
    a = membership(t, True)
    require(len(args) == 1, "用法：邀请加入联军@玩家。")
    uid, other = t.target(args[0])
    require(not other["alliance"], "对方已加入联军。")
    if uid not in a["invited"]:
        a["invited"].append(uid)
    return f"邀请已登记。对方可发送「加入联军 {t.player()['alliance']}。」"


@command("联军", "加入联军", "加入联军 名称", joined_text=True)
def join(t, args):
    require(len(args) == 1, "请填写联军名。")
    name = args[0]
    a = t.city["alliances"].get(name)
    require(
        a and t.uid in a["invited"] and not t.player()["alliance"], "缺少有效邀请，或已加入联军。"
    )
    a["invited"].remove(t.uid)
    a["members"].append(t.uid)
    t.player()["alliance"] = name
    return f"已加入「{name}」。"


@command("联军", "退出联军")
def leave(t, args):
    a = membership(t)
    require(t.uid != a["chief"] or len(a["members"]) == 1, "请先移交指挥权。")
    if len(a["members"]) == 1:
        require(not any(a["stock"].values()), "请先分配联军库存。")
        del t.city["alliances"][t.player()["alliance"]]
    else:
        a["members"].remove(t.uid)
        if a["deputy"] == t.uid:
            a["deputy"] = ""
    t.player()["alliance"] = ""
    return "已退出联军。"


def setup_roles():
    for verb, role in (("设置副指挥", "deputy"), ("移交指挥权", "chief")):

        def appoint(t, args, role=role):
            a = membership(t)
            require(t.uid == a["chief"] and len(args) == 1, "须由指挥官 @ 本联军成员。")
            uid, _ = t.target(args[0])
            require(uid in a["members"], "对方不是本联军成员。")
            a[role] = uid
            if role == "chief" and a["deputy"] == uid:
                a["deputy"] = ""
            return "联军职务已更新。"

        command("联军", verb, verb + "@成员")(appoint)


setup_roles()


@command("联军", "我的联军")
def view(t, args):
    a = membership(t)
    return (
        f"{t.player()['alliance']}｜{a['government']}，税率 {a['tax']}%\n"
        f"指挥官：{t.name_of(a['chief'])}\n副指挥：{t.name_of(a['deputy'], empty='空缺')}\n成员："
        + "、".join(t.name_of(uid) for uid in a["members"])
        + "\n公共库存 "
        + ("，".join(f"{k} {v}" for k, v in a["stock"].items()) or "空")
    )


@command("联军", "选择政体", "选择政体 共和／内阁／独裁", joined_text=True)
def government(t, args):
    a = membership(t)
    require(
        t.uid == a["chief"] and len(args) == 1 and args[0] in ("共和", "内阁", "独裁"),
        "由指挥官选择共和、内阁或独裁。",
    )
    a["government"] = args[0]
    return "联军政体已设为" + args[0] + "。"


@command("联军", "设置税率", "设置税率 0～30")
def tax(t, args):
    a = membership(t, True)
    require(len(args) == 1, "请填写 0～30 的税率。")
    if a["government"] in ("共和", "内阁"):
        require(t.uid == a["chief"], "本政体由指挥官设置税率。")
    a["tax"] = 0 if args[0] == "0" else number(args[0], 30)
    return f"兑换世界货币时，成员按 {a['tax']}% 缴入联军金库。"


def asset(p, key, delta):
    if key == "军队":
        if delta < 0:
            require_troops(p, -delta, "上缴军队")
        add(p, "army", delta)
    elif key == "世界货币":
        add(p, "money", delta)
    else:
        require(key in rules.RESOURCES, "联军仓库支持基础物资、军队和世界货币。")
        add(p["stock"], key, delta)


@command("联军", "上缴", "上缴 资源 数量", joined_text=True)
def deposit(t, args):
    a = membership(t)
    args = split_item_quantity(args)
    require(len(args) == 2, "用法：上缴 钢铁 5。")
    key, n = item(args[0]), number(args[1])
    asset(t.player(), key, -n)
    add(a["stock"], key, n)
    t.player()["contribution"] += n
    return t.report(f"向本联军上缴 {key} {n}。")


@command("联军", "转入联军", "转入联军 兵力")
def troops(t, args):
    return deposit(t, ["军队", *args])


@command("联军", "分配", "分配@成员钢铁5")
def allot(t, args):
    a = membership(t)
    if args and args[0].removeprefix("@") not in a["members"]:
        args = split_leading_number(args)
    cargo = split_item_quantity(args[1:])
    require(len(cargo) == 2, "用法：分配@成员钢铁5。")
    uid = args[0].removeprefix("@")
    require(uid in a["members"], "收取人必须是本联军成员。")
    key, n = item(cargo[0]), number(cargo[1])
    if a["government"] != "共和":
        require(
            t.uid == a["chief"] or (t.uid == a["deputy"] and a["government"] == "内阁"),
            "本政体的分配权限不足。",
        )
    add(a["stock"], key, -n)
    asset(t.player(uid), key, n)
    return t.report(f"联军分配 {key} {n}。", uid)


@command("联军", "分配军队", "分配军队@成员10")
def allocate_army(t, args):
    require(len(args) == 2, "用法：分配军队@成员10。")
    return allot(t, [args[0], "军队", args[1]])


@command("社区", "贡献排名")
def ranking(t, args):
    import json

    scores = [
        (p.get("contribution", 0), p["name"])
        for (raw,) in t.db.execute("SELECT data FROM players")
        for p in [json.loads(raw)]
    ]
    return "贡献榜\n" + "\n".join(
        f"{i}. {name} {score}"
        for i, (score, name) in enumerate(sorted(scores, reverse=True)[:10], 1)
    )


@command("社区", "发布公告", "发布公告 内容", joined_text=True)
def publish(t, args):
    require(t.uid == t.city["mayor"], "由市长发布公告。")
    body = " ".join(args)
    require(1 <= len(body) <= 160, "公告为 1～160 字。")
    t.city["news"] = (t.city["news"] + [body])[-10:]
    return "公告已发布。"


@command("社区", "更新公告")
def news(t, args):
    return "\n".join(t.city["news"][-5:]) or "暂无公告。"


@command("社区", "发布任务", "发布任务 世界货币奖励 内容")
def post_task(t, args):
    args = split_leading_number(args)
    require(len(args) >= 2, "用法：发布任务 20 指导新人。")
    n = number(args[0])
    p = t.player()
    add(p, "money", -n)
    tasks = t.city["tasks"]
    key = str(max(map(int, tasks), default=0) + 1)
    tasks[key] = {"owner": t.uid, "text": " ".join(args[1:]), "pay": n, "done": False}
    return f"任务 {key} 已发布，奖励 {n} 已预留。"


@command("社区", "任务列表")
def task_list(t, args):
    return (
        "\n".join(
            f"{k} {v['text']}｜{v['pay']} 世界货币"
            for k, v in list(t.city["tasks"].items())[-20:]
            if not v["done"]
        )
        or "暂无开放任务。"
    )


@command("社区", "验收任务", "验收任务@完成者1")
def complete(t, args):
    require(len(args) == 2, "用法：验收任务@完成者1。")
    target, task_id = args[::-1] if args[1].startswith("@") else args
    task = t.city["tasks"].get(task_id)
    require(
        task and task["owner"] == t.uid and not task["done"], "任务不存在、已完成或缺少验收权限。"
    )
    _, other = t.target(target)
    other["money"] += task["pay"]
    other["contribution"] += 1
    task["done"] = True
    return f"已验收并发放 {task['pay']} 世界货币。"


@command("社区", "保护", "保护@玩家")
def protect(t, args):
    require(len(args) == 1, "用法：保护@玩家。")
    _, other = t.target(args[0])
    require(other.get("allow_protect", False), "对方尚未允许保护。")
    other["protector"] = t.uid
    return "保护关系已建立；对方受损时优先用你的 5 份生产资料提供支援。"


def setup_protection():
    for name, enabled in (("允许保护", True), ("拒绝保护", False), ("取消保护", False)):

        def set_protection(t, args, enabled=enabled):
            p = t.player()
            p["allow_protect"] = enabled
            if not enabled:
                p["protector"] = ""
            return "已允许保护。" if enabled else "已关闭保护。"

        command("社区", name)(set_protection)


setup_protection()


@command("社区", "我的保护")
def my_protection(t, args):
    return "保护者：" + t.name_of(t.player()["protector"])


@command("陆军", "发起战争动员", "发起战争动员@玩家")
def mobilize(t, args):
    require(len(args) == 1, "用法：发起战争动员@玩家。")
    uid, _ = t.target(args[0])
    t.player()["mobilized"] = uid
    return "已设定动员目标，对其取得战果时恢复 1 稳定度。"


@command("陆军", "悬赏", "悬赏@玩家100")
def bounty(t, args):
    require(len(args) == 2, "用法：悬赏@玩家100。")
    uid, _ = t.target(args[0])
    n = number(args[1])
    add(t.player(), "money", -n)
    add(t.city["bounties"].setdefault(uid, {}), t.uid, n)
    return f"已托管悬赏 {n}。其他玩家攻击目标并造成实际损失时可领取。"


@command("陆军", "取消悬赏", "取消悬赏@玩家")
def refund(t, args):
    require(len(args) == 1, "用法：取消悬赏@玩家。")
    uid, _ = t.target(args[0])
    value = t.city["bounties"].get(uid, {}).pop(t.uid, 0)
    require(value > 0, "没有可撤回的悬赏。")
    t.player()["money"] += value
    return f"已撤回 {value}。"


@command("陆军", "最高悬赏")
def top_bounties(t, args):
    scores = sorted(
        ((sum(v.values()), k) for k, v in t.city["bounties"].items() if v), reverse=True
    )
    return "\n".join(f"{t.name_of(uid)}：{n}" for n, uid in scores[:10]) or "暂无悬赏。"
