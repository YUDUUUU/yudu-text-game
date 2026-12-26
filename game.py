"""本地试玩和 OneBot v11 HTTP POST 入口。"""

import argparse
import hashlib
import hmac
import json
import os
import re
import time
import uuid
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from engine import Game, clean_player_name

ROOT = Path(__file__).resolve().parent
MAX_EVENT_BYTES = 262144


def console(game):
    uid = "甲"
    with closing(game.connect()) as db:
        row = db.execute("SELECT value FROM settings WHERE key='local_offset'").fetchone()
    offset = int(row[0]) if row else 0
    print(
        "单群城市文游｜本地试玩\n输入「签到。」开始，输入「词典。」查看道具和指令。"
        "\n/玩家 乙 切换角色；/加时 1 推进一小时；/退出 保存并退出。"
    )
    while True:
        try:
            line = input(f"{uid}> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if line == "/退出":
            break
        if line.startswith("/玩家 "):
            candidate = line[4:].strip()
            if re.fullmatch(r"[\w-]{1,32}", candidate):
                uid = candidate
            else:
                print("角色名须为 1～32 位字母、数字、中文、下划线或短横线。")
            continue
        if line.startswith("/加时 "):
            hours = line[4:].strip()
            if not re.fullmatch(r"[1-9]\d{0,2}", hours):
                print("填写 1～999 小时。")
                continue
            offset += int(hours) * 3600
            with closing(game.connect()) as db, db:
                db.execute(
                    "INSERT OR REPLACE INTO settings VALUES('local_offset',?)", (str(offset),)
                )
            print("本地时间已推进 " + hours + " 小时。")
            continue
        if line:
            reply = game.handle(game.group, uid, uid, uuid.uuid4().hex, line, time.time() + offset)
            print(reply or "未识别指令。输入「词典。」查看道具和指令。")


def text_of_message(message, self_id):
    if isinstance(message, str):
        # Parse CQ mentions before decoding escaped plain text.
        parts = []
        for token in re.split(r"(\[CQ:[^\]]*\])", message):
            if token.startswith("[CQ:"):
                match = re.fullmatch(r"\[CQ:at,qq=(\d+)(?:,[^\]]*)?\]", token)
                if not match:
                    return ""
                parts.append({"type": "at", "data": {"qq": match[1]}})
            else:
                plain = token.replace("&#91;", "[").replace("&#93;", "]").replace("&amp;", "&")
                parts.append({"type": "text", "data": {"text": plain}})
        message = parts
    if not isinstance(message, list):
        return ""
    pieces = []
    for part in message:
        if not isinstance(part, dict) or not isinstance(part.get("data"), dict):
            return ""
        kind, data = part.get("type"), part["data"]
        if kind == "text":
            pieces.append(str(data.get("text", "")).replace("@", "＠"))
        elif kind == "at":
            who = str(data.get("qq", ""))
            if not who.isdecimal():
                return ""
            pieces.append(" " if who == self_id else f" @{who} ")
        elif kind != "reply":
            return ""
    return "".join(pieces).strip()


def onebot_event(game, event):
    if event.get("post_type") != "message" or event.get("message_type") != "group":
        return {}
    group = str(event.get("group_id", ""))
    uid, bot = str(event.get("user_id", "")), str(event.get("self_id", ""))
    mid = event.get("message_id")
    if group != game.group or not uid.isdecimal() or uid == bot or mid is None:
        return {}
    sender = event.get("sender") or {}
    if not isinstance(sender, dict):
        return {}
    name = clean_player_name(sender.get("card"), uid) or clean_player_name(
        sender.get("nickname"), uid
    )
    text = text_of_message(event.get("message", event.get("raw_message")), bot)
    result = game.handle(group, uid, name, f"qq:{bot}:{uid}:{mid}", text)
    if result is None:
        return {}
    return {"reply": [{"type": "text", "data": {"text": result}}], "at_sender": False}


def handler_for(game, secret):
    class EventHandler(BaseHTTPRequestHandler):
        def read_event_body(self):
            encoding = self.headers.get("Transfer-Encoding", "").strip().lower()
            length = self.headers.get("Content-Length")
            if not encoding:
                size = int(length or "0")
                if not 0 < size <= MAX_EVENT_BYTES:
                    raise ValueError("Invalid event length")
                data = self.rfile.read(size)
                if len(data) != size:
                    raise ValueError("Incomplete event")
                return data

            if encoding != "chunked" or length is not None:
                raise ValueError("Unsupported event framing")
            data = bytearray()
            while True:
                header = self.rfile.readline(256)
                size_text = header.split(b";", 1)[0].strip()
                if not header.endswith(b"\r\n") or not re.fullmatch(
                    rb"[0-9a-fA-F]{1,8}", size_text
                ):
                    raise ValueError("Invalid chunk header")
                size = int(size_text, 16)
                if not size:
                    if self.rfile.readline(256) != b"\r\n":
                        raise ValueError("Expected end of event")
                    return bytes(data)
                if len(data) + size > MAX_EVENT_BYTES:
                    raise ValueError("Event is too large")
                chunk = self.rfile.read(size)
                if len(chunk) != size or self.rfile.read(2) != b"\r\n":
                    raise ValueError("Incomplete chunk")
                data.extend(chunk)

        def do_POST(self):
            if self.path != "/onebot":
                self.send_error(404)
                return
            try:
                self.connection.settimeout(5)
                raw = self.read_event_body()
            except (ValueError, TimeoutError):
                self.send_error(400)
                return
            if secret:
                signature = "sha1=" + hmac.new(secret.encode(), raw, hashlib.sha1).hexdigest()
                if not hmac.compare_digest(signature, self.headers.get("X-Signature", "")):
                    self.send_error(403)
                    return
            try:
                event = json.loads(raw)
                if not isinstance(event, dict):
                    self.send_error(400)
                    return
                reply = onebot_event(game, event)
            except (ValueError, UnicodeDecodeError):
                self.send_error(400)
                return
            body = json.dumps(reply, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return EventHandler


def main():
    parser = argparse.ArgumentParser(description="单群城市文游")
    parser.add_argument("mode", choices=("local", "serve"), default="local", nargs="?")
    parser.add_argument("--db", type=Path, help="存档文件")
    parser.add_argument("--group", help="启用游戏的 QQ 群号")
    parser.add_argument("--port", default=8765, type=int)
    args = parser.parse_args()
    if args.mode == "serve" and not re.fullmatch(r"\d+", args.group or ""):
        parser.error("serve 模式请用 --group 指定实际 QQ 群号")
    group = args.group if args.mode == "serve" else "local"
    path = args.db or ROOT / ("game.sqlite3" if args.mode == "serve" else "local.sqlite3")
    game = Game(path, group)
    if args.mode == "local":
        console(game)
    else:
        server = ThreadingHTTPServer(
            ("127.0.0.1", args.port), handler_for(game, os.getenv("ONEBOT_SECRET", ""))
        )
        print(
            f"已监听 http://127.0.0.1:{args.port}/onebot，仅处理群 {group}。Ctrl+C 退出。",
            flush=True,
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
