"""单群存档和指令入口。每条有效消息在一个 SQLite 事务内完成。"""

import importlib
import json
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone

import rules
from item_guide import ITEM_SECTIONS, ITEMS, acquisition_details

BEIJING = timezone(timedelta(hours=8))
REPLY_HEADER = "【鱼肚文游】"
COMMANDS = {}
JOINED_TEXT_COMMANDS = set()
NUMBER_PAIR_COMMANDS = {
    "空降驻军", "部署铁穹", "转账", "悬赏", "验收任务", "分配军队", "发起空战",
}


class GameError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise GameError(message)


def number(value, limit=10**9):
    require(re.fullmatch(r"[0-9]{1,10}", value or ""), "数量须为正整数。")
    n = int(value)
    require(1 <= n <= limit, f"数量须在 1 至 {limit:,} 之间。")
    return n


def quantity(args, limit=10**9):
    require(len(args) <= 1, "最多填写一个数量。")
    return number(args[0], limit) if args else 1


def item(name):
    return rules.ITEM_ALIAS.get(name, name)


def split_item_quantity(args):
    if len(args) == 1:
        match = re.fullmatch(r"([^0-9]+)([0-9]+)", args[0])
        if match:
            return match.groups()
    return args


def split_leading_number(args):
    if args:
        match = re.fullmatch(r"([0-9]+)([^0-9].*)", args[0])
        if match:
            return [*match.groups(), *args[1:]]
    return args


def add(stock, key, amount):
    result = stock.get(key, 0) + amount
    require(result >= 0, f"{key}不足，需要 {-amount:,}，现有 {stock.get(key, 0):,}。")
    stock[key] = result


def receive(player, key, n):
    stock = player["stock"]
    if key == "防空弹药":
        held = stock.get(key, 0)
        require(
            held + n <= rules.GROUND_AA_AMMO_CAP,
            f"地面防空弹药最多 {rules.GROUND_AA_AMMO_CAP:,} 发，地面现有 {held:,} 发。",
        )
    add(stock, key, n)


def new_player(name):
    return {
        "name": name,
        "workers": 0,
        "city_recruit_day": "",
        "city_recruited": 0,
        "resting": 0,
        "factory": 0,
        "tech": 1,
        "level": 1,
        "wage": 10,
        "money": 0,
        "stable": 100,
        "stock": {},
        "under": {},
        "underground_intel": {},
        "hp": {},
        "lines": [],
        "retired_lines": [],
        "welfare": False,
        "checked": "",
        "checkin_streak": 0,
        "production_hour": -1,
        "ap": rules.MILITARY_AP_START,
        "ap_hour": -1,
        "army": 0,
        "night_shots": 0,
        "formation": 1,
        "formation_configured": False,
        "patrol": 0,
        "alliance": "",
        "protector": "",
        "contribution": 0,
    }


def migrate_fighters(stock):
    if "普通飞机" in stock:
        add(stock, "战斗机", stock.pop("普通飞机"))


def decode_player(raw):
    saved = json.loads(raw)
    player = new_player(saved["name"]) | saved
    migrate_fighters(player["stock"])
    migrate_fighters(player["under"])
    player["stock"].pop("地堡", None)
    player["hp"].pop("地堡", None)
    player.pop("intel", None)
    for facility in rules.UNDERGROUND_CONTENTS:
        if player["stock"].get(facility, 0) > 1:
            player["stock"][facility] = 1
    return player


def capacity(p):
    return p["factory"] * p["hp"].get("厂房", 100) // 100


def active(p):
    return min(capacity(p), p["workers"] - p["resting"] - p["under"].get("工人", 0))


def power(p):
    return active(p) * rules.WORKER_POWER * p["level"]


def spend_ap(p, n):
    require(p["ap"] >= n, f"军事行动点不足，需要 {n} 点，现有 {p['ap']} 点。")
    p["ap"] -= n


def available_troops(p):
    return p["army"] - p["patrol"] * rules.CREWS["战斗机"]


def require_troops(p, count, action):
    available = available_troops(p)
    require(
        available >= count, f"{action}需要 {count:,} 名可用私人军队，当前可调动 {available:,} 名。"
    )


def return_undermanned_patrol(p):
    supported = p["army"] // rules.CREWS["战斗机"]
    returns = max(0, p["patrol"] - supported)
    if returns:
        p["patrol"] -= returns
        add(p["stock"], "战斗机", returns)
    return returns


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def clean_player_name(value, uid):
    name = " ".join(str(value or "").split())
    return "" if name == uid and uid.isdecimal() else name


def player_target_id(token):
    if re.fullmatch(r"(?:@[^\s@]{1,64}|[0-9]{1,64})", token):
        return token.removeprefix("@")
    return None


def format_reply(name, command_name, detail, status="成功"):
    lines = [REPLY_HEADER, f"{name}同志 {command_name}{status}！"]
    for line in detail.splitlines():
        line = line.strip()
        if not line:
            continue
        if status == "失败":
            lines.append(f"□原因：{line}")
        else:
            lines.append("■" + line)
    return "\n".join(lines)


class Turn:
    def __init__(self, db, uid, name, now, action):
        self.db, self.uid, self.name = db, uid, name
        self.action = action
        self.now = datetime.fromtimestamp(now, BEIJING)
        self.hour = int(now // 3600)
        self.day = self.now.date().isoformat()
        self.players = {}
        self.city = json.loads(db.execute("SELECT data FROM city").fetchone()[0])

    def player(self, uid=None, create=False):
        uid = uid or self.uid
        if uid not in self.players:
            row = self.db.execute("SELECT data FROM players WHERE id=?", (uid,)).fetchone()
            require(row or create, "请先签到。" if uid == self.uid else "对方尚未签到。")
            p = decode_player(row[0]) if row else new_player(self.name)
            if p["lines"]:
                active_line = next((line for line in p["lines"] if line in rules.LINE_COST), None)
                p["retired_lines"].extend(line for line in p["lines"] if line != active_line)
                p["lines"] = [active_line] if active_line else []
            p["name"] = clean_player_name(p["name"], uid) or "玩家"
            return_undermanned_patrol(p)
            previous_hour = p["ap_hour"] if p["ap_hour"] >= 0 else self.hour
            elapsed = max(0, self.hour - previous_hour)
            p["ap"] = min(rules.MILITARY_AP_MAX, p["ap"] + rules.MILITARY_AP_PER_HOUR * elapsed)
            p["ap_hour"] = max(self.hour, previous_hour)
            self.players[uid] = p
        return self.players[uid]

    def name_of(self, uid, empty="无"):
        return self.player(uid)["name"] if uid else empty

    def target(self, token):
        uid = player_target_id(token)
        require(uid is not None, "请使用 QQ 的 @ 或填写本群玩家的 QQ 号。")
        require(uid != self.uid, "请选择其他玩家。")
        return uid, self.player(uid)

    def building(self, name):
        return self.city["buildings"].get(name, {"progress": 0, "hp": 100})

    def available(self, name):
        b = self.building(name)
        return b["progress"] >= (60 if name == "学校" else 100) and b["hp"] > 0

    def report(self, summary, target="", hidden=False, victory=False, *, defender_loss=None):
        if victory and target and target != self.uid:
            p = self.player()
            pledges = self.city["bounties"].get(target, {})
            payout = sum(pledges.pop(issuer) for issuer in list(pledges) if issuer != self.uid)
            if payout:
                p["money"] += payout
                summary += f"\n领取悬赏：{payout:,} 世界货币"
            if p.get("mobilized") == target:
                p["stable"] = min(100, p["stable"] + 1)
            enemy = self.player(target)
            if enemy["protector"]:
                helper = self.player(enemy["protector"])
                if helper["stock"].get("生产资料", 0) >= 5:
                    add(helper["stock"], "生产资料", -5)
                    receive(enemy, "生产资料", 5)
                    summary += "\n保护方援助：5 份生产资料"
        self.db.execute(
            "INSERT INTO reports(actor,target,hidden,time,body,action,alliance,defender_loss) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (
                self.uid,
                target,
                int(hidden),
                self.now.isoformat(timespec="minutes"),
                summary,
                self.action,
                self.player()["alliance"],
                defender_loss,
            ),
        )
        return summary

    def save(self):
        for uid, player in self.players.items():
            self.db.execute("INSERT OR REPLACE INTO players VALUES(?,?)", (uid, encode(player)))
        self.db.execute("UPDATE city SET data=?", (encode(self.city),))


def command(category, name, usage=None, aliases=(), *, joined_text=False):
    def register(func):
        for label in (name, *aliases):
            COMMANDS[label] = (func, category, name, usage or name)
            if joined_text:
                JOINED_TEXT_COMMANDS.add(label)
        return func

    return register


@command("入门", "词典", "词典 [道具或分类]", ("菜单", "帮助"), joined_text=True)
def dictionary(turn, args):
    groups = {}
    for _, group, name, usage in COMMANDS.values():
        groups.setdefault(group, {})[name] = usage
    category_commands = [f"词典 {group}。" for group in groups]
    item_lists = [f"{section}：{'、'.join(entries)}" for section, entries in ITEM_SECTIONS.items()]
    if args:
        key = "".join(args)
        if key in groups:
            return "\n".join([key + "指令", *groups[key].values()])
        if key in ITEM_SECTIONS:
            return "\n".join(f"词典 {name}。" for name in ITEM_SECTIONS[key])
        name = "世界货币" if key == "货币" else item(key)
        require(name in ITEMS, "没有找到这个道具或分类。发送「词典。」查看列表。")
        purpose, *actions = ITEMS[name]
        commands = []
        if name in rules.RECIPES:
            verb = "修建" if name in rules.UNDERGROUND_CONTENTS else "生产"
            commands.extend((verb + name, f"军工配方 {name}"))
        if name in rules.BUILDINGS:
            commands.extend((f"修建{name}", f"维护设施 {name}", "查看城市"))
        if name in rules.SALVAGE_REWARDS:
            commands.extend(("遗迹打捞 1", "遗迹打捞", "打捞掉落表"))
        if "我的" + name in COMMANDS:
            commands.append("我的" + name)
        if name in rules.AIR_TRANSPORTABLE:
            commands.extend((f"援助@玩家{name}5", f"运输@玩家{name}5"))
        if name in rules.RESOURCES or name == "世界货币":
            commands.extend((f"上缴 {name} 5", f"分配@成员{name}5"))
        facility = next(
            (place for place, contents in rules.UNDERGROUND_CONTENTS.items() if name in contents),
            None,
        )
        if facility:
            amount = {"工人": 100, "防空弹药": 500}.get(name, 1)
            commands.extend((f"转入地下 {name} {amount}", f"转入地面 {name} {amount}", f"我的{facility}"))
        unique = dict.fromkeys([*actions, *commands])
        return "\n".join(
            [
                f"名称：{name}", f"用途：{purpose}", *acquisition_details(name),
                "相关指令", *(action + "。" for action in unique),
            ]
        )
    return "\n".join(
        [
            "第一次游玩",
            "签到。",
            "领取福利。",
            "领取厂房。",
            "我的资料。",
            "指令可连写。相邻数字用空格或逗号隔开，例如转账123456789,100。",
            "道具用法示例：词典 打捞船。",
            *item_lists,
            "指令分类",
            *category_commands,
        ]
    )


class Game:
    def __init__(self, path, group):
        for module in ("economy", "military", "community", "salvage"):
            importlib.import_module(module)  # Install the module's command handlers.

        self.path, self.group = str(path), str(group)
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS players(id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS city(id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY, result TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY, actor TEXT, target TEXT,
                                                    hidden INTEGER, time TEXT, body TEXT);
                CREATE TABLE IF NOT EXISTS salvage_runs(
                    player_id TEXT PRIMARY KEY, boats INTEGER NOT NULL, due_at REAL NOT NULL,
                    rewards TEXT NOT NULL, settled INTEGER NOT NULL DEFAULT 0,
                    lost_ammo INTEGER NOT NULL DEFAULT 0
                );
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(reports)")}
            if "action" not in columns:
                db.execute("ALTER TABLE reports ADD COLUMN action TEXT NOT NULL DEFAULT ''")
            if "alliance" not in columns:
                db.execute("ALTER TABLE reports ADD COLUMN alliance TEXT NOT NULL DEFAULT ''")
            if "defender_loss" not in columns:
                db.execute("ALTER TABLE reports ADD COLUMN defender_loss TEXT")
            db.execute("CREATE INDEX IF NOT EXISTS reports_target_id ON reports(target, id)")
            city = {
                "buildings": {},
                "mayor": "",
                "garrison": {},
                "alliances": {},
                "iron": 0,
                "ammo": 0,
                "bounties": {},
                "news": [],
                "tasks": {},
            }
            db.execute("INSERT OR IGNORE INTO city VALUES(1,?)", (encode(city),))
            db.execute("INSERT OR IGNORE INTO settings VALUES('group',?)", (self.group,))
            if (
                db.execute("SELECT value FROM settings WHERE key='group'").fetchone()[0]
                != self.group
            ):
                raise ValueError("该存档已绑定其他群，请使用该群自己的存档文件。")
        self.labels = sorted(COMMANDS, key=len, reverse=True)

    def connect(self):
        return sqlite3.connect(self.path, timeout=15)

    def handle(self, group, uid, name, message_id, text, now=None):
        if str(group) != self.group or len(text) > 500:
            return None
        raw = text.strip().rstrip("。.").strip()
        label = next(
            (
                s
                for s in self.labels
                if raw.startswith(s)
                and (
                    len(raw) == len(s)
                    or raw[len(s)].isspace()
                    or raw[len(s)].isdigit()
                    or raw[len(s)] == "@"
                    or s in JOINED_TEXT_COMMANDS
                )
            ),
            None,
        )
        if not label:
            return None
        handler, _, name_of_command, usage = COMMANDS[label]
        tail = raw[len(label) :].strip()
        if name_of_command in NUMBER_PAIR_COMMANDS:
            tail = re.sub(r"(?<=[0-9])\s*[,，、]\s*(?=[0-9])", " ", tail)
        args = tail.split()
        reply_label = name_of_command if handler is dictionary else label
        uid = str(uid)
        timestamp = time.time() if now is None else now
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            name = clean_player_name(name, uid)
            if not name:
                row = db.execute("SELECT data FROM players WHERE id=?", (uid,)).fetchone()
                name = (clean_player_name(json.loads(row[0])["name"], uid) if row else "") or "玩家"
            seen = db.execute("SELECT result FROM messages WHERE id=?", (message_id,)).fetchone()
            if seen:
                saved = seen[0]
                if saved.startswith(f"{REPLY_HEADER}\n"):
                    header, title, *details = saved.split("\n")
                    _, _, action = title.rpartition("同志 ")
                    return "\n".join((header, f"{name}同志 {action}", *details))
                # Older saves cached plain text. Keep their original result on replay.
                return format_reply(name, reply_label, saved, status="处理结果")
            turn = Turn(db, uid, name, timestamp, label)
            db.execute("SAVEPOINT action")
            try:
                require(not args or usage != name_of_command, f"用法：{name_of_command}。")
                if handler is not dictionary and label != "签到":
                    turn.player()["name"] = name
                result = format_reply(name, reply_label, handler(turn, args))
                turn.save()
            except GameError as e:
                db.execute("ROLLBACK TO action")
                result = format_reply(name, reply_label, str(e), status="失败")
            db.execute("RELEASE action")
            db.execute("INSERT INTO messages VALUES(?,?)", (message_id, result))
        return result
