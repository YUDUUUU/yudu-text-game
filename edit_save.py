"""本地玩家存档编辑器，使用与群服相同的 SQLite 存档。"""

import argparse
import json
import sqlite3
import tkinter as tk
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from tkinter import messagebox, ttk

import rules
from engine import clean_player_name, decode_player, encode

ROOT = Path(__file__).resolve().parent
MAX_BALANCE = (1 << 63) - 1


@dataclass(frozen=True)
class Field:
    label: str
    key: str
    group: str = ""
    minimum: int = 0
    maximum: int = MAX_BALANCE

    def get(self, player):
        if self.group:
            default = 100 if self.group == "hp" else 0
            return player.get(self.group, {}).get(self.key, default)
        return player[self.key]

    def set(self, player, value):
        target = player.setdefault(self.group, {}) if self.group else player
        target[self.key] = value

    def parse(self, text):
        try:
            value = int(text.strip().replace(",", "").replace("，", ""))
        except ValueError as exc:
            raise ValueError(f"{self.label}请填写整数。") from exc
        if not self.minimum <= value <= self.maximum:
            raise ValueError(f"{self.label}须在 {self.minimum:,} 至 {self.maximum:,} 之间。")
        return value


TABS = (
    (
        "基本资料",
        (
            Field("工人总数", "workers"),
            Field("休假工人", "resting"),
            Field("厂房总容量", "factory"),
            Field("厂房耐久", "厂房", "hp", maximum=100),
            Field("科技等级", "tech", minimum=1),
            Field("生产技术等级", "level", minimum=1, maximum=150),
            Field("每百人工资", "wage", minimum=1),
            Field("稳定度", "stable", maximum=100),
            Field("世界货币", "money"),
            Field("私人军队", "army"),
            Field("夜间炮击额度", "night_shots"),
        ),
    ),
    (
        "资源与弹药",
        tuple(
            Field(name, name, "stock")
            for name in (
                *rules.RESOURCES,
                "曳光弹",
                "火箭弹",
                "防空弹药",
                "铁穹弹药",
            )
        ),
    ),
    (
        "装备与设施",
        tuple(
            Field(name, name, "stock", maximum=1 if name in rules.UNDERGROUND_CONTENTS else MAX_BALANCE)
            for name in (*rules.RECIPES, *rules.SALVAGE_ONLY)
            if name not in ("火箭弹", "防空弹药", "铁穹弹药")
        ),
    ),
)


class PlayerStore:
    def __init__(self, path):
        self.uri = path.resolve().as_uri() + "?mode=rw"

    def connect(self):
        return sqlite3.connect(self.uri, uri=True, timeout=3)

    def list_players(self):
        with closing(self.connect()) as db:
            entries = [
                (uid, clean_player_name(json.loads(data)["name"], uid) or "玩家")
                for uid, data in db.execute("SELECT id, data FROM players")
            ]
        return sorted(entries, key=lambda entry: (entry[1].casefold(), entry[0]))

    def read(self, uid):
        with closing(self.connect()) as db:
            row = db.execute("SELECT data FROM players WHERE id = ?", (uid,)).fetchone()
        if row is None:
            raise ValueError("该玩家已不在存档中，请刷新列表。")
        return decode_player(row[0])

    def save(self, uid, original, changes):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM players WHERE id = ?", (uid,)).fetchone()
            if row is None:
                raise ValueError("该玩家已不在存档中，请刷新列表。")
            current = decode_player(row[0])
            for field in changes:
                if field.get(current) != field.get(original):
                    raise ValueError(f"{field.label}刚被游戏更新。请刷新资料后再修改。")
            for field, value in changes.items():
                field.set(current, value)
            if current["workers"] < current["resting"] + current["under"].get("工人", 0):
                raise ValueError("工人总数至少等于休假和地下工人之和。")
            ground = current["stock"].get("防空弹药", 0)
            if ground > rules.GROUND_AA_AMMO_CAP:
                raise ValueError(f"地面防空弹药最多 {rules.GROUND_AA_AMMO_CAP:,} 发。")
            db.execute("UPDATE players SET data = ? WHERE id = ?", (encode(current), uid))
        return current


class PlayerEditor:
    def __init__(self, root, path):
        self.root = root
        self.store = PlayerStore(path)
        self.uid = None
        self.original = None
        self.all_players = []
        self.filtered = []
        self.entries = {}
        self.search = tk.StringVar(root)
        self.caption = tk.StringVar(root, "选择玩家")
        self.info = tk.StringVar(root)
        self.status = tk.StringVar(root)

        root.title("鱼肚文游 · 玩家存档")
        root.geometry("880x570")
        root.minsize(780, 510)
        root.configure(bg="#eef2f5")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        style = ttk.Style(root)
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 17, "bold"))
        style.configure("PanelTitle.TLabel", font=("Microsoft YaHei UI", 13, "bold"))
        root.option_add("*Font", ("Microsoft YaHei UI", 10))

        header = ttk.Frame(root, padding=(18, 12))
        header.grid(sticky="ew")
        ttk.Label(header, text="玩家存档", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text=path.name).pack(side="right")

        body = ttk.Frame(root, padding=(18, 0, 18, 12))
        body.grid(row=1, sticky="nsew")
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        left = ttk.Frame(body, padding=(0, 6, 16, 0))
        left.grid(row=0, column=0, sticky="ns")
        ttk.Label(left, text="搜索玩家昵称").pack(anchor="w")
        ttk.Entry(left, textvariable=self.search, width=23).pack(fill="x", pady=(4, 8))
        self.players = tk.Listbox(left, width=25, height=15, exportselection=False)
        self.players.pack(fill="both", expand=True)
        self.players.bind("<<ListboxSelect>>", self.select_player)
        ttk.Button(left, text="刷新列表", command=self.refresh).pack(fill="x", pady=(8, 0))

        panel = ttk.Frame(body, padding=(5, 6, 0, 0))
        panel.grid(row=0, column=1, sticky="nsew")
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(2, weight=1)
        ttk.Label(panel, textvariable=self.caption, style="PanelTitle.TLabel").grid(sticky="w")
        ttk.Label(panel, textvariable=self.info).grid(row=1, sticky="w", pady=(3, 8))
        notebook = ttk.Notebook(panel)
        notebook.grid(row=2, sticky="nsew")
        for title, fields in TABS:
            page = ttk.Frame(notebook, padding=12)
            notebook.add(page, text=title)
            page.columnconfigure((1, 3), weight=1)
            for index, field in enumerate(fields):
                row, column = divmod(index, 2)
                offset = 2 * column
                ttk.Label(page, text=field.label).grid(row=row, column=offset, sticky="w", pady=6)
                value = tk.StringVar(root)
                self.entries[field] = value
                ttk.Entry(page, textvariable=value, width=15).grid(
                    row=row, column=offset + 1, sticky="ew", padx=(6, 12)
                )

        footer = ttk.Frame(panel)
        footer.grid(row=3, sticky="ew", pady=(12, 0))
        self.save_button = ttk.Button(footer, text="保存修改", command=self.save, state="disabled")
        self.save_button.pack(side="right")
        ttk.Button(footer, text="刷新当前资料", command=self.reload).pack(side="right", padx=(8, 8))
        ttk.Label(footer, textvariable=self.status).pack(side="left", fill="x")

        self.search.trace_add("write", self.filter_players)
        self.refresh()

    def refresh(self):
        try:
            self.all_players = self.store.list_players()
        except (sqlite3.Error, ValueError) as exc:
            messagebox.showerror("读取失败", str(exc), parent=self.root)
            return
        self.filter_players()

    def filter_players(self, *_):
        needle = self.search.get().strip().casefold()
        self.filtered = [
            (uid, name)
            for uid, name in self.all_players
            if needle in name.casefold() or needle in uid
        ]
        self.players.delete(0, tk.END)
        for index, (uid, name) in enumerate(self.filtered):
            self.players.insert(tk.END, f"{name} · {uid[-4:]}")
            if uid == self.uid:
                self.players.selection_set(index)
                self.players.see(index)

    def select_player(self, _event=None):
        indices = self.players.curselection()
        uid = self.filtered[indices[0]][0] if indices else None
        if uid and uid != self.uid:
            self.uid = uid
            self.reload()

    def show_player(self, player):
        self.original = player
        self.caption.set(clean_player_name(player["name"], self.uid) or "玩家")
        self.info.set(
            f"最近签到  {player['checked'] or '暂无记录'}　　"
            f"新手福利  {'已领取' if player['welfare'] else '待领取'}"
        )
        for field, variable in self.entries.items():
            variable.set(str(field.get(player)))
        self.save_button.state(["!disabled"])
        self.status.set("")

    def reload(self):
        if not self.uid:
            return
        try:
            self.show_player(self.store.read(self.uid))
        except (sqlite3.Error, ValueError) as exc:
            self.save_button.state(["disabled"])
            messagebox.showerror("读取失败", str(exc), parent=self.root)

    def save(self):
        if not self.uid or self.original is None:
            return
        try:
            changes = {}
            for field, variable in self.entries.items():
                value = field.parse(variable.get())
                if value != field.get(self.original):
                    changes[field] = value
            if not changes:
                self.status.set("没有待保存的修改。")
                return
            self.show_player(self.store.save(self.uid, self.original, changes))
            self.status.set(f"已保存 {len(changes)} 项修改。")
        except (sqlite3.Error, ValueError) as exc:
            messagebox.showerror("保存失败", str(exc), parent=self.root)


def main():
    parser = argparse.ArgumentParser(description="鱼肚文游玩家存档编辑器")
    parser.add_argument("--db", type=Path, default=ROOT / "game.sqlite3")
    path = parser.parse_args().db
    root = tk.Tk()
    PlayerEditor(root, path)
    root.mainloop()


if __name__ == "__main__":
    main()
