import hashlib
import hmac
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import rules
from engine import BEIJING, Game, encode
from game import handler_for, onebot_event

CHECKIN_WORKERS, CHECKIN_OIL, CHECKIN_STEEL, CHECKIN_MONEY = (150, 211, 118, 92)
OPENING_MONEY = CHECKIN_MONEY + rules.WELFARE_MONEY
OPENING_OIL = CHECKIN_OIL + rules.WELFARE_OIL
OPENING_STEEL = CHECKIN_STEEL + rules.WELFARE_STEEL


class GameTests(unittest.TestCase):
    def setUp(self):
        rolls = patch("economy.randint", return_value=CHECKIN_WORKERS)
        rolls.start()
        self.addCleanup(rolls.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.sqlite3"
        self.game = Game(self.path, "77")
        self.clock = datetime(2026, 12, 10, 9, 0, tzinfo=BEIJING).timestamp()
        self.sequence = 0
        for uid in ("11", "22"):
            for cmd in ("签到。", "领取福利。", "领取厂房。"):
                self.run_cmd(cmd, uid)

    def run_cmd(self, cmd, uid="11"):
        self.sequence += 1
        response = self.game.handle("77", uid, "玩家" + uid, str(self.sequence), cmd, self.clock)
        self.assertIsNotNone(response, cmd)
        return response

    def record(self, uid="11"):
        with closing(self.game.connect()) as db:
            return json.loads(
                db.execute("SELECT data FROM players WHERE id=?", (uid,)).fetchone()[0]
            )

    def patch_player(self, uid="11", **fields):
        p = self.record(uid)
        p.update(fields)
        with closing(self.game.connect()) as db, db:
            db.execute("UPDATE players SET data=? WHERE id=?", (encode(p), uid))

    def next_hour(self):
        self.clock += 3600

    def test_batch_research_charges_the_sum_of_each_level(self):
        self.patch_player(stock={"生产资料": 780})
        result = self.run_cmd("提升科技5。")
        self.assertIn("■消耗生产资料：600 份", result)
        self.assertIn("■科技升至：6 级", result)
        before = self.record()
        self.assertEqual(before["stock"]["生产资料"], 180)
        self.assertIn("生产资料不足", self.run_cmd("提升科技 2。"))
        self.assertEqual(self.record(), before)
        self.assertIn("■科技升至：7 级", self.run_cmd("提升科技。"))
        self.assertEqual(self.record()["stock"]["生产资料"], 0)

    def test_single_group_trade_from_empty_db(self):
        for cmd in ("修建炼钢厂 100。", "修建机场 100。"):
            self.assertIn("100%", self.run_cmd(cmd))
        for _ in range(14):
            self.assertIn("产出", self.run_cmd("生产。"))
            self.next_hour()
        for _ in range(2):
            self.assertIn("升至", self.run_cmd("改进生产技术。"))
        for _ in range(3):
            self.assertIn("升至", self.run_cmd("提升科技。"))
        for cmd, expected in (
            ("开采铁矿石。", "获得铁矿石：16"),
            ("炼制钢铁 8。", "获得钢铁：8"),
            ("生产运输机 1。", "完成装备：小型运输机"),
            ("开采石油。", "获得石油：100"),
        ):
            self.assertIn(expected, self.run_cmd(cmd))
            self.next_hour()
        self.assertIn("100", self.run_cmd("兑换世界货币 100。", "22"))
        self.assertIn("转账", self.run_cmd("转账 @11 100。", "22"))
        self.assertIn("扩军 6", self.run_cmd("私人扩军 6。"))
        self.assertIn("耗油：10", self.run_cmd("援助 @22 钢铁 5。"))
        self.assertEqual(
            (self.record()["money"], self.record("22")["money"]),
            (100 + OPENING_MONEY, OPENING_MONEY),
        )
        self.assertEqual(self.record()["stock"]["石油"], 90 + OPENING_OIL)
        self.assertEqual(self.record("22")["stock"]["钢铁"], 5 + OPENING_STEEL)
        self.assertEqual(self.record()["stock"]["钢铁"], 3 + OPENING_STEEL)

    def test_hour_boundaries_and_cost_rollback(self):
        self.assertIn("21,500", self.run_cmd("我的生产力。"))
        self.assertIn("需要科技 4", self.run_cmd("生产运输机。"))
        self.run_cmd("开采铁矿石。")
        self.assertIn("产出", self.run_cmd("生产。"))
        self.assertIn("产出", self.run_cmd("生产。"))
        self.assertIn("本小时", self.run_cmd("生产。"))
        self.next_hour()
        self.assertIn("产出", self.run_cmd("生产。"))
        self.run_cmd("修建炼钢厂 100。")
        p = self.record()
        self.assertIn("不足", self.run_cmd("炼制钢铁 9。"))
        self.assertEqual(self.record(), p)
        self.assertIn("今天已经签到", self.run_cmd("签到。"))
        self.clock += 86400
        self.assertIn("签到成功", self.run_cmd("签到。"))
        restarted = Game(self.path, "77")
        self.assertIn(
            "工人", restarted.handle("77", "11", "甲", "restart", "我的资料。", self.clock)
        )

    def test_money_concurrency_and_group(self):
        self.patch_player(money=100)

        def send(i):
            return self.game.handle("77", "11", "甲", "same", "转账 @22 60。", self.clock)

        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(send, range(4)))
        self.assertEqual(1, len(set(replies)))
        self.assertEqual(self.record("22")["money"], 60 + OPENING_MONEY)
        self.assertIn("不足", self.run_cmd("转账 @22 60。"))
        self.assertIsNone(self.game.handle("88", "22", "乙", "outside", "签到。"))
        self.assertIsNone(self.run_chat("天气不错。"))
        with self.assertRaises(ValueError):
            Game(self.path, "88")

    def run_chat(self, text):
        return self.game.handle("77", "11", "甲", "chat", text, self.clock)

    def test_recipes_no_grant_on_failure(self):
        self.patch_player(tech=8, level=10, workers=220)
        p = self.record()
        self.assertIn("需要科技 9", self.run_cmd("生产侦察机 1。"))
        self.assertEqual(p, self.record())
        self.patch_player(tech=9)
        self.assertIn("完成装备：侦察机", self.run_cmd("生产侦察机。"))
        self.next_hour()
        p = self.record()
        self.assertIn("需要 24,000", self.run_cmd("生产侦察机 2。"))
        self.assertEqual(p, self.record())

    def test_airstrike_oil_interception_and_repair(self):
        self.run_cmd("修建机场 100。")
        self.patch_player(stock={"飞机": 5, "石油": 74}, army=200)
        self.patch_player("22", stock={"防空弹药": 250, "石油": 150}, army=20)
        self.run_cmd("设置飞行编队 5。")
        prior = self.record()
        self.assertIn("石油不足", self.run_cmd("空袭 石油 @22。"))
        self.assertEqual(self.record(), prior)
        self.patch_player(stock={"飞机": 5, "石油": 75})
        result = self.run_cmd("空袭 石油 @22。")
        self.assertIn("■被击落：2 架", result)
        self.assertIn("■耗油：75", result)
        self.assertIn("■目标石油损失：120", result)
        self.assertEqual(self.record("22")["stock"], {"防空弹药": 50, "石油": 30})
        self.assertEqual(self.record()["stock"]["飞机"], 3)
        self.patch_player(stock={"飞机": 3, "石油": 45})
        self.run_cmd("设置飞行编队 3。")
        self.run_cmd("空袭 厂房 @22。")
        self.assertEqual(self.record("22")["hp"]["厂房"], 76)
        self.patch_player("22", stock={"钢铁": 5})
        self.run_cmd("维护设施 厂房 1。", "22")
        self.assertEqual(self.record("22")["hp"]["厂房"], 86)

    def test_personal_attack_history_filters_defender_and_uses_actual_losses(self):
        self.assertIn("暂无受击记录", self.run_cmd("查看历史记录。", "22"))
        self.run_cmd("修建机场 100。")
        self.patch_player(stock={"重炮": 1, "飞机": 2, "隐形飞机": 1, "石油": 80}, army=80, ap=20)
        self.patch_player("22", stock={"石油": 65, "防空弹药": 150}, army=20)
        with patch("military.random.randint", return_value=12):
            self.run_cmd("炮击@22。")
        self.clock += 60
        self.run_cmd("设置飞行编队2。")
        self.run_cmd("空袭石油@22。")
        self.clock += 60
        self.run_cmd("设置飞行编队1。")
        self.run_cmd("隐形轰炸石油@22。")
        with closing(self.game.connect()) as db, db:
            db.execute("UPDATE reports SET defender_loss=NULL WHERE action='空袭'")
            db.execute(
                "INSERT INTO reports(actor,target,hidden,time,body,action,alliance) VALUES (?,?,?,?,?,?,?)",
                ("11", "22", 0, "2026-12-10T09:03+08:00", "联军分配 钢铁 5。", "分配", ""),
            )
        result = self.run_cmd("查看历史记录。", "22")
        self.assertEqual(result.splitlines()[2:], [
            "■2026-12-10 09:02｜袭击者：未知｜方式：隐形轰炸",
            "■损失：石油 25 单位",
            "■2026-12-10 09:01｜袭击者：玩家11｜方式：空袭",
            "■损失：石油 40 单位，拦截耗用防空弹药 100 发",
            "■2026-12-10 09:00｜袭击者：玩家11｜方式：炮击",
            "■损失：私人军队 12 人",
        ])
        self.assertIn("暂无受击记录", self.run_cmd("查看历史记录。"))

    def test_airstrikes_require_and_reuse_an_explicit_formation(self):
        self.run_cmd("修建机场 100。")
        self.run_cmd("修建铁路 100。")
        self.patch_player(stock={"飞机": 2, "石油": 90}, army=120)
        before = self.record()
        for cmd in ("空袭 军队 @22。", "隐形轰炸 石油 @22。", "轰炸铁路。"):
            self.assertIn("请先发送「设置飞行编队", self.run_cmd(cmd))
        self.assertIn("用法", self.run_cmd("设置飞行编队。"))
        self.assertEqual(self.record(), before)
        self.assertIn("■空袭出动架数：3 架", self.run_cmd("设置飞行编队 3。"))
        self.assertIn("用法", self.run_cmd("空袭 军队 @22 1。"))
        self.assertIn("需要可用的飞机 3 架", self.run_cmd("空袭 军队 @22。"))
        self.assertEqual(self.record()["stock"]["石油"], 90)
        self.patch_player(stock={"飞机": 3, "石油": 90})
        for cmd in ("空袭 军队 @22。", "轰炸铁路。"):
            self.assertIn("■出动飞机：3 架", self.run_cmd(cmd))
        self.assertEqual(self.record()["stock"]["石油"], 0)

    def test_flight_formation_has_no_aircraft_cap(self):
        self.run_cmd("修建机场 100。")
        self.patch_player(stock={"飞机": 12, "石油": 900}, army=1000)
        self.patch_player("22", stock={"石油": 500, "防空弹药": 0}, army=1000)
        self.assertIn("■空袭出动架数：9 架", self.run_cmd("设置飞行编队 9。"))
        self.assertIn("■空袭出动架数：12 架", self.run_cmd("设置飞行编队 12。"))
        result = self.run_cmd("空袭 石油 @22。")
        self.assertIn("■出动飞机：12 架", result)
        self.assertIn("■消耗行动点：4", result)
        self.assertIn("■耗油：180", result)
        self.patch_player(stock={"隐形飞机": 8, "石油": 900}, army=1000)
        self.assertIn("■空袭出动架数：8 架", self.run_cmd("设置飞行编队 8。"))
        result = self.run_cmd("隐形轰炸油库@22。")
        self.assertIn("■出动隐形飞机：8 架", result)
        self.assertIn("■消耗行动点：4", result)
        self.assertIn("■耗油：320", result)

    def test_group_airstrike_mention_defaults_to_troops(self):
        self.patch_player(stock={"飞机": 100, "石油": 1500, "生产资料": 100}, army=4000)
        self.patch_player("22", army=13000)
        self.run_cmd("设置飞行编队100。")
        event = {
            "post_type": "message",
            "message_type": "group",
            "group_id": 77,
            "self_id": 999,
            "user_id": 11,
            "sender": {"nickname": "玩家11"},
            "message": [
                {"type": "text", "data": {"text": "空袭"}},
                {"type": "at", "data": {"qq": "22"}},
                {"type": "text", "data": {"text": "。"}},
            ],
        }
        first = onebot_event(self.game, {**event, "message_id": 10})
        self.assertIn("机场", first["reply"][0]["data"]["text"])
        self.assertEqual(self.record()["stock"]["石油"], 1500)
        self.assertIn("100%", self.run_cmd("修建机场 100。"))
        result = onebot_event(self.game, {**event, "message_id": 11})["reply"][0]["data"]["text"]
        self.assertIn("■出动飞机：100 架", result)
        self.assertIn("■消耗行动点：12", result)
        self.assertIn("■目标军队损失：12,000", result)
        self.assertEqual(self.record("22")["army"], 1000)

    def test_airstrike_preview_reports_shortages_without_spending(self):
        self.assertIn("请先发送「设置飞行编队", self.run_cmd("出动预览。"))
        self.run_cmd("设置飞行编队11。")
        self.patch_player(
            stock={"飞机": 8, "隐形飞机": 2, "石油": 160, "生产资料": 600},
            army=419,
            patrol=1,
            ap=3,
            hp={"机库": 0},
        )
        before = self.record()
        ordinary = self.run_cmd("出动预览。")
        for line in (
            "■飞机：需 11 架｜现有 8 架｜缺 3 架",
            "■可用军队：需 440 人｜现有 379 人｜缺 61 人",
            "■石油：需 165 单位｜现有 160 单位｜缺 5 单位",
            "■军事行动点：需 4 点｜现有 3 点｜缺 1 点",
            "■机场：未启用",
            "■机库：需要修复",
        ):
            self.assertIn(line, ordinary)
        stealth = self.run_cmd("隐形轰炸预览。")
        self.assertIn("■隐形飞机：需 11 架｜现有 2 架｜缺 9 架", stealth)
        self.assertIn("■石油：需 440 单位｜现有 160 单位｜缺 280 单位", stealth)
        self.assertIn("■军事行动点：需 5 点｜现有 3 点｜缺 2 点", stealth)
        self.assertEqual(self.record(), before)

        self.run_cmd("修建机场 100。")
        self.patch_player(stock={"飞机": 11, "石油": 165}, army=480, ap=4, hp={})
        before = self.record()
        self.assertIn("■出动条件：资源与设施齐备", self.run_cmd("出动预览。"))
        self.assertEqual(self.record(), before)
        actual = self.run_cmd("空袭石油@22。")
        self.assertIn("■消耗行动点：4", actual)
        self.assertIn("■耗油：165", actual)

    def test_airstrike_action_points_scale_with_formation_and_fail_atomically(self):
        self.run_cmd("修建机场 100。")
        self.patch_player(stock={"隐形飞机": 11, "石油": 440}, army=660, ap=4)
        self.run_cmd("设置飞行编队11。")
        before = self.record()
        self.assertIn("军事行动点不足，需要 5 点", self.run_cmd("隐形轰炸石油@22。"))
        self.assertEqual(self.record(), before)
        self.patch_player(ap=5)
        self.assertIn("■消耗行动点：5", self.run_cmd("隐形轰炸石油@22。"))
        self.assertEqual(self.record()["ap"], 0)

    def test_stealth_damage_is_eighty_percent_of_ordinary_airstrike(self):
        self.run_cmd("修建机场 100。")
        self.patch_player(stock={"飞机": 5, "隐形飞机": 5, "石油": 275}, army=300)
        self.patch_player("22", army=2000)
        self.run_cmd("设置飞行编队5。")
        self.assertIn("■目标军队损失：600", self.run_cmd("空袭军队@22。"))
        self.assertIn("■目标军队损失：480", self.run_cmd("隐形轰炸军队@22。"))
        self.assertEqual(self.record("22")["army"], 920)

    def test_flight_formation_cannot_exceed_stock(self):
        self.run_cmd("修建机场 100。")
        self.patch_player(stock={"飞机": 2, "石油": 900}, army=1000)
        self.assertIn("■空袭出动架数：40 架", self.run_cmd("设置飞行编队 40。"))
        self.assertIn("需要可用的飞机 40 架", self.run_cmd("空袭 石油 @22。"))

    def test_workers_can_be_targeted_in_either_order_or_with_compact_command(self):
        self.run_cmd("修建机场 100。")
        self.patch_player(stock={"飞机": 2, "石油": 90}, army=80)
        self.patch_player("22", workers=85, resting=37, under={"工人": 25})
        self.run_cmd("设置飞行编队 2。")
        self.assertIn("■目标工人损失：20", self.run_cmd("空袭工人@22。"))
        self.assertIn("■目标工人损失：3", self.run_cmd("空袭 @22 工人。"))
        self.assertIn("■目标工人损失：0", self.run_cmd("空袭 工人 @22。"))
        player = self.record("22")
        self.assertEqual(
            (player["workers"], player["resting"], player["under"]["工人"]), (62, 37, 25)
        )

    def test_aircrews_and_automatic_ground_defense(self):
        self.run_cmd("修建机场 100。")
        self.patch_player(stock={"飞机": 2, "战斗机": 1, "石油": 45}, army=39)
        self.patch_player("22", stock={"防空弹药": 99, "石油": 100}, army=0)
        self.run_cmd("设置飞行编队 1。")
        before = self.record()
        self.assertIn("需要 40 名", self.run_cmd("战斗机巡航 1。"))
        self.assertEqual(self.record(), before)
        self.patch_player(army=40)
        self.assertIn("巡航新增", self.run_cmd("战斗机巡航 1。"))
        self.assertIn("当前可调动 0", self.run_cmd("空袭 石油 @22。"))
        self.assertIn("当前可调动 0", self.run_cmd("裁军 1。"))
        self.patch_player(army=80)
        self.assertIn("■被击落：0 架", self.run_cmd("空袭石油@22。"))
        self.assertEqual(self.record("22")["stock"]["防空弹药"], 99)
        self.patch_player("22", stock={"防空弹药": 100, "石油": 60})
        self.assertIn("■被击落：1 架", self.run_cmd("空袭 石油 @22。"))
        self.assertEqual(self.record("22")["stock"]["防空弹药"], 0)
        self.assertEqual(self.record("22")["army"], 0)

        self.patch_player(army=40)
        self.patch_player("22", army=20, stock={"重炮": 1})
        self.assertIn("炮击成功", self.run_cmd("炮击 @11。", "22"))
        self.assertEqual(self.record()["patrol"], 0)
        self.assertEqual(self.record()["stock"]["飞机"], 1)
        self.assertEqual(self.record()["stock"]["战斗机"], 1)

    def test_rockets_and_air_defense_cap(self):
        self.run_cmd("修建学校 100。")
        self.patch_player("22", stock={"铁穹": 2, "铁穹弹药": 3})
        self.run_cmd("部署铁穹 2 3。", "22")
        self.patch_player(stock={"火箭炮": 4, "火箭弹": 4}, army=119)
        self.assertIn("需要 120 名", self.run_cmd("火箭弹攻击学校 4。"))
        self.assertEqual(self.record()["stock"]["火箭弹"], 4)
        self.patch_player(army=120)
        self.assertIn("■学校损失：30", self.run_cmd("火箭弹攻击学校 4。"))
        self.patch_player(
            tech=6,
            stock={"生产资料": 600, "防空弹药": 49999, "弹药库": 1},
            under={"防空弹药": 60000},
        )
        self.assertIn("完成", self.run_cmd("生产防空弹药 1。"))
        prior = self.record()
        self.assertEqual(prior["stock"]["防空弹药"], 50000)
        self.assertIn("50,000", self.run_cmd("生产防空弹药 1。"))
        self.assertIn("50,000", self.run_cmd("转入地面 防空弹药 1。"))
        self.assertEqual(prior, self.record())
        self.assertIn("地下防空弹药 60002", self.run_cmd("转入地下 防空弹药 2。"))
        self.assertIn("50,000", self.run_cmd("转入地面 防空弹药 3。"))
        self.assertIn("地下防空弹药 60000", self.run_cmd("转入地面 防空弹药 2。"))
        self.assertEqual(self.record()["stock"]["防空弹药"], 50000)

    def test_workers_and_siege(self):
        before = self.record()["workers"] + self.record("22")["workers"]
        self.run_cmd("革命 @22。")
        self.assertEqual(before, self.record()["workers"] + self.record("22")["workers"])
        self.run_cmd("私人扩军 100。", "22")
        self.run_cmd("驻军 100。", "22")
        self.patch_player(army=301, stock={"重炮": 3})
        self.assertIn("■敌方私人军队损失：0", self.run_cmd("炮击 @22。"))
        self.assertIn("超过驻军", self.run_cmd("围攻城市 300。"))
        self.assertIn("守军损失 60", self.run_cmd("围攻城市 301。"))

    def test_alliance_and_transfer_permissions(self):
        self.run_cmd("组建联军 红星。")
        self.run_cmd("邀请加入联军 @22。")
        self.assertIn("已加入", self.run_cmd("加入联军 红星。", "22"))
        roster = self.run_cmd("我的联军。")
        self.assertIn("■指挥官：玩家11", roster)
        self.assertIn("■成员：玩家11、玩家22", roster)
        self.run_cmd("上缴 生产资料 10。", "22")
        self.assertIn("权限不足", self.run_cmd("分配 @22 生产资料 10。", "22"))
        self.run_cmd("分配 @22 生产资料 10。")
        self.assertEqual(self.record("22")["stock"]["生产资料"], rules.WELFARE_SUPPLIES)

    def test_webhook_replay_and_mentions(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(self.game, "test-secret"))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.patch_player(money=30)
        event = {
            "post_type": "message",
            "message_type": "group",
            "group_id": 77,
            "self_id": 999,
            "message_id": 3,
            "user_id": 11,
            "sender": {"card": "群里的甲", "nickname": "甲"},
            "message": [
                {"type": "text", "data": {"text": "转账"}},
                {"type": "at", "data": {"qq": "22"}},
                {"type": "text", "data": {"text": "20。"}},
            ],
        }
        raw = json.dumps(event).encode()
        url = f"http://127.0.0.1:{server.server_port}/onebot"
        req = urllib.request.Request(url, raw)
        with self.assertRaises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req)
        self.assertEqual(err.exception.code, 403)
        err.exception.close()
        req.add_header(
            "X-Signature", "sha1=" + hmac.new(b"test-secret", raw, hashlib.sha1).hexdigest()
        )
        for _ in range(2):
            with urllib.request.urlopen(req) as response:
                reply = json.load(response)
                self.assertFalse(reply["at_sender"])
                self.assertTrue(
                    reply["reply"][0]["data"]["text"].startswith(
                        "【鱼肚文游】\n群里的甲同志 转账成功！"
                    )
                )
        # urllib uses chunked framing when the request body is an iterable.
        chunked = urllib.request.Request(url, iter((raw[:27], raw[27:])), headers=req.headers)
        with urllib.request.urlopen(chunked) as response:
            self.assertIn("转账", json.load(response)["reply"][0]["data"]["text"])
        self.assertEqual(self.record("22")["money"], 20 + OPENING_MONEY)
        self.assertEqual(onebot_event(self.game, {**event, "group_id": 78}), {})

    def test_compact_mention_commands_with_additional_arguments(self):
        self.run_cmd("修建机场 100。")
        self.run_cmd("发布任务 20 报告城市进度。")
        self.patch_player(army=40, stock={"预警机": 1, "小型运输机": 1, "钢铁": 10, "石油": 100})
        self.patch_player("22", stock={"地下工厂": 1})
        event = {
            "post_type": "message",
            "message_type": "group",
            "group_id": 77,
            "self_id": 999,
            "user_id": 11,
            "sender": {"card": "甲"},
        }
        cases = (
            ("预警侦察地下工厂", "。", "■设施坐标："),
            ("预警侦察", "地下工厂。", "■设施坐标："),
            ("援助", "钢铁5。", "■送达钢铁：5"),
            ("验收任务", "1。", "发放 20 世界货币"),
        )
        for mid, (prefix, suffix, response) in enumerate(cases, start=1):
            result = onebot_event(
                self.game,
                {**event, "message_id": mid, "raw_message": f"{prefix}[CQ:at,qq=22]{suffix}"},
            )
            self.assertIn(response, result["reply"][0]["data"]["text"])
        self.assertEqual(self.record("22")["stock"]["钢铁"], 5)
        self.assertEqual(self.record("22")["money"], OPENING_MONEY + 20)

    def test_qq_number_can_replace_a_mention_in_group_commands(self):
        target = "123456789"
        for mid, cmd in enumerate(("签到。", "领取福利。"), start=1):
            self.assertIsNotNone(self.game.handle("77", target, "乙", f"target:{mid}", cmd, self.clock))
        self.patch_player(target, stock={"地下工厂": 1})
        self.run_cmd("修建机场 100。")
        self.run_cmd("设置飞行编队1。")
        self.run_cmd("发布任务20 报告城市进度。")
        self.patch_player(stock={"侦察机": 1, "预警机": 1, "飞机": 1, "石油": 75}, army=40)
        event = {
            "post_type": "message",
            "message_type": "group",
            "group_id": 77,
            "self_id": 999,
            "user_id": 11,
            "sender": {"card": "甲"},
        }
        cases = (
            (f"转账{target} 100。", "■收款人：乙"),
            (f"侦察{target}。", "■侦察对象：乙"),
            (f"预警侦察地下工厂{target}。", "■侦察目标：乙的地下工厂"),
            (f"预警侦察{target}地下工厂。", "■设施坐标："),
            (f"空袭{target}工人。", "■目标工人损失：10"),
            (f"验收任务{target} 1。", "发放 20 世界货币"),
            ("转账987654321 1。", "对方尚未签到"),
        )
        for mid, (cmd, expected) in enumerate(cases, start=1):
            result = onebot_event(self.game, {**event, "message_id": mid, "message": cmd})
            reply = result["reply"][0]["data"]["text"]
            self.assertIn(expected, reply)
            self.assertNotIn(target, reply)
        self.assertEqual(self.record(target)["money"], OPENING_MONEY + 120)

    def test_shared_reply_format(self):
        reply = self.run_cmd("签到。", "33")
        self.assertTrue(reply.startswith("【鱼肚文游】\n玩家33同志 签到成功！"))
        self.assertIn(f"■增加工人：{CHECKIN_WORKERS:,}", reply)
        self.assertIn(f"■获得石油：{CHECKIN_OIL:,}", reply)
        self.assertIn(f"■获得钢铁：{CHECKIN_STEEL:,}", reply)
        self.assertIn(f"■签到世界货币：+{CHECKIN_MONEY:,}", reply)
        self.assertIn("■连续签到：1 天（再签 2 天拿", reply)
        self.assertEqual(
            self.run_cmd("签到。", "33"),
            "【鱼肚文游】\n玩家33同志 签到失败！\n□原因：今天已经签到。",
        )
        for cmd in ("菜单。", "我的资料。", "库存。", "查看城市。", "更新公告。"):
            header, title, *fields = self.run_cmd(cmd).splitlines()
            self.assertEqual(header, "【鱼肚文游】")
            self.assertTrue(title.startswith("玩家11同志 "))
            self.assertTrue(fields and all(line.startswith("■") for line in fields))

    def test_dictionary_lists_one_command_per_line(self):
        menu = self.run_cmd("词典。").splitlines()
        self.assertEqual(menu[3:7], ["■签到。", "■领取福利。", "■领取厂房。", "■我的资料。"])
        self.assertIn("■词典 经营。", menu)
        self.assertIn("■词典 空军。", menu)
        air = self.run_cmd("词典 空军。").splitlines()
        self.assertIn("■设置飞行编队 架数", air)
        self.assertIn("■空袭[目标，默认军队]@玩家", air)
        self.assertIn("■预警侦察地下工厂@玩家", air)
        self.assertEqual(self.run_cmd("菜单 空军。").splitlines(), air)

    def test_commands_accept_joined_text_and_unambiguous_arguments(self):
        for spaced, joined in (
            ("词典 打捞船。", "词典打捞船。"),
            ("军工配方 打捞船。", "军工配方打捞船。"),
        ):
            self.assertEqual(self.run_cmd(spaced), self.run_cmd(joined))

        self.assertIn("已组建", self.run_cmd("组建联军红星。"))
        self.assertIn("共和", self.run_cmd("选择政体共和。"))
        self.assertIn("上缴 钢铁 5", self.run_cmd("上缴钢铁5。"))
        self.assertIn("任务 1 已发布", self.run_cmd("发布任务20指导新人。"))
        self.assertIn("指导新人", self.run_cmd("任务列表。"))
        self.assertIn("转账世界货币：10", self.run_cmd("转账22,10。"))

        self.patch_player(tech=20, level=3)
        self.assertIn("修建完成", self.run_cmd("修建地下工厂。"))
        self.assertIn("地下工人 100", self.run_cmd("转入地下工人100。"))
        self.assertIn("地下工人 0", self.run_cmd("转入地面工人 100。"))
        stock = self.record()["stock"]
        self.patch_player(stock={**stock, "铁穹": 1, "铁穹弹药": 10})
        self.assertIn("备弹 10", self.run_cmd("部署铁穹1，10。"))

    def test_item_dictionary_lists_uses_and_available_commands(self):
        known_items = set(rules.RECIPES) | set(rules.SALVAGE_REWARDS) | set(rules.RESOURCES) | set(rules.BUILDINGS)
        for name in known_items:
            reply = self.run_cmd(f"词典 {name}。", "unsigned")
            self.assertIn(f"■名称：{name}", reply)
            self.assertIn("■用途：", reply)
            self.assertIn("■获取方式：", reply)
            self.assertNotIn("■获取方式：。", reply)
            self.assertIn("■相关指令", reply)
        boat = self.run_cmd("词典 打捞船。", "unsigned")
        self.assertIn("■获取方式：军工生产。", boat)
        self.assertIn("■生产条件：科技至少 8 级，单件基础生产力 12,000。", boat)
        self.assertIn("■生产线：必须启用海军生产线。", boat)
        self.assertIn("■遗迹打捞 5。", boat)
        self.assertIn("■生产打捞船。", boat)
        self.assertIn("■我的打捞船。", boat)
        plane = self.run_cmd("词典 战斗机。")
        self.assertIn("■名称：战斗机", plane)
        self.assertIn("■获取方式：遗迹打捞专属。", plane)
        self.assertNotIn("■生产条件：", plane)
        self.assertIn("■遗迹打捞。", plane)
        self.assertNotIn("■生产飞机。", plane)
        airplane = self.run_cmd("词典飞机。")
        self.assertIn("■名称：飞机", airplane)
        self.assertIn("■生产飞机。", airplane)
        self.assertNotIn("■战斗机巡航1。", airplane)
        scout = self.run_cmd("词典 侦察机。")
        self.assertIn("■获取方式：军工生产、遗迹打捞。", scout)
        self.assertIn("启用飞机生产线后单件需 6,000 生产力", scout)
        self.assertIn("本群炼钢厂可用", self.run_cmd("词典 钢铁。"))
        self.assertIn("没有找到", self.run_cmd("词典 不存在的道具。"))

    def test_checkin_scales_all_rewards_from_the_worker_roll(self):
        with patch("economy.randint", side_effect=[150, 300]) as roll:
            low = self.run_cmd("签到。", "33")
            self.assertIn("■获得石油：211", low)
            self.assertIn("■获得钢铁：118", low)
            self.assertIn("■签到世界货币：+92", low)
            self.assertIn("今天已经签到", self.run_cmd("签到。", "33"))
            self.clock += 86400
            high = self.run_cmd("签到。", "33")
            self.assertIn("■增加工人：300", high)
            self.assertIn("■获得石油：421", high)
            self.assertIn("■获得钢铁：236", high)
            self.assertIn("■签到世界货币：+184", high)
            self.assertEqual(roll.call_count, 2)
            roll.assert_called_with(150, 300)
        self.assertEqual(self.record("33")["workers"], 450)

    def test_checkin_streak_payout_and_reset(self):
        for day in range(2, 7):
            self.clock += 86400
            reply = self.run_cmd("签到。")
            self.assertIn(f"■连续签到：{day} 天", reply)
            self.assertEqual("■连续签到奖励：" in reply, day % 3 == 0)
        self.assertEqual(
            self.record()["money"],
            rules.WELFARE_MONEY + 6 * CHECKIN_MONEY + 2 * rules.CHECKIN_BONUS_MONEY,
        )
        self.assertEqual(self.record()["stock"]["钢铁"], rules.WELFARE_STEEL + 6 * CHECKIN_STEEL)
        self.assertIn("今天已经签到", self.run_cmd("签到。"))
        self.clock += 2 * 86400
        self.assertIn("■连续签到：1 天", self.run_cmd("签到。"))

    def test_existing_checkin_and_cached_reply(self):
        p = self.record()
        del p["checkin_streak"]
        with closing(self.game.connect()) as db, db:
            db.execute("UPDATE players SET data=? WHERE id='11'", (encode(p),))
            db.execute(
                "INSERT INTO messages VALUES (?,?)",
                ("old-reply", "【鱼肚文游】\n11同志 签到成功！\n■增加工人：20"),
            )
        replay = self.game.handle("77", "11", "", "old-reply", "签到。", self.clock)
        self.assertIn("玩家11同志 签到成功！", replay)
        self.assertEqual(self.record(), p)
        self.clock += 86400
        self.assertIn("■连续签到：2 天", self.run_cmd("签到。"))

    def test_city_recruitment_resets_daily_for_each_player(self):
        self.clock = datetime(2026, 12, 10, 23, 59, 59, tzinfo=BEIJING).timestamp()
        initial = self.record()["workers"]
        self.assertIn("■今日可招募工人：500 人", self.run_cmd("查看城市。"))
        self.assertIn("■增加工人：200", self.run_cmd("城市招募工人200。"))
        self.assertIn("还可招募 300 名", self.run_cmd("城市招募工人301。"))
        self.assertEqual(self.record()["workers"], initial + 200)
        self.assertIn("■增加工人：300", self.run_cmd("城市招募工人。"))
        self.assertIn("额度已用完", self.run_cmd("城市招募工人。"))
        self.assertEqual(self.record()["workers"], initial + 500)
        self.assertIn("■增加工人：500", self.run_cmd("城市招募工人。", "22"))
        self.clock += 1
        self.assertIn("■增加工人：500", self.run_cmd("城市招募工人。"))
        self.assertEqual(self.record()["workers"], initial + 1000)

    def test_checkin_midnight_and_removed_commands(self):
        self.clock = datetime(2026, 12, 10, 23, 59, 59, tzinfo=BEIJING).timestamp()
        self.assertIn("已经签到", self.run_cmd("签到。"))
        self.clock += 1
        self.assertIn("签到成功", self.run_cmd("签到。"))
        self.assertIn("仅可领取一次", self.run_cmd("领取福利。"))
        self.assertIsNone(self.run_chat("招募工人 100。"))
        self.assertIsNone(self.run_chat("掠夺 @22。"))

    def test_level_cap_and_mining_lines(self):
        self.patch_player(level=149, stock={"生产资料": 2220200, "钢铁": 20})
        self.assertIn("150 级", self.run_cmd("改进生产技术。"))
        self.assertEqual(0, self.record()["stock"]["生产资料"])
        self.assertIn("已达到", self.run_cmd("改进生产技术。"))
        self.patch_player(stock={"钢铁": 20, "生产资料": 500})
        self.assertIn("■本小时剩余生产次数：2", self.run_cmd("搭建石油生产线。"))
        before = self.record()
        self.assertIn("只能搭建一条", self.run_cmd("搭建铁矿石生产线。"))
        self.assertEqual(self.record(), before)
        self.assertIn("用法：开采石油。", self.run_cmd("开采石油 5。"))
        self.assertEqual(self.record(), before)
        result = self.run_cmd("开采石油。")
        self.assertIn("■获得石油：150", result)
        self.assertNotIn("批数", result)
        self.assertIn("■本小时剩余生产次数：0", self.run_cmd("拆除生产线。"))
        before = self.record()
        self.assertIn("本小时生产机会已用完", self.run_cmd("搭建铁矿石生产线。"))
        self.assertEqual(self.record(), before)
        self.next_hour()
        self.assertIn("■本小时剩余生产次数：2", self.run_cmd("搭建铁矿石生产线。"))
        before = self.record()
        self.assertIn("用法：开采铁矿石。", self.run_cmd("开采铁矿石 5。"))
        self.assertEqual(self.record(), before)
        self.assertIn("■获得铁矿石：24", self.run_cmd("开采铁矿石。"))

    def test_old_multiple_production_lines_keep_one_active(self):
        self.patch_player(lines=["离散三线", "石油", "铁矿石"])
        reply = self.run_cmd("我的生产线。")
        self.assertIn("■当前生产线：石油生产线", reply)
        self.assertIn("■调整前的停用生产线：离散三线、铁矿石", reply)
        self.assertEqual(self.record()["lines"], ["石油"])
        self.assertIn("■获得铁矿石：16", self.run_cmd("开采铁矿石。"))
        self.assertIn("■获得石油：150", self.run_cmd("生产石油。"))

    def test_cargo_oil_is_checked_with_fuel(self):
        self.run_cmd("修建机场 100。")
        self.patch_player(stock={"小型运输机": 1, "石油": 29}, army=6)
        self.assertIn("共需 30 单位石油", self.run_cmd("援助 @22 石油 20。"))
        self.assertEqual(self.record()["stock"]["石油"], 29)
        self.patch_player(stock={"小型运输机": 1, "石油": 30})
        self.assertIn("耗油：10", self.run_cmd("援助 @22 石油 20。"))
        self.assertEqual(self.record()["stock"]["石油"], 0)
        self.assertEqual(self.record("22")["stock"]["石油"], 20 + OPENING_OIL)

    def test_patrol_fuel_and_airborne_reserves(self):
        self.run_cmd("修建机场 100。")
        self.patch_player(stock={"战斗机": 2, "石油": 40, "小型运输机": 1}, army=200)
        self.patch_player("22", stock={"战斗机": 1, "石油": 15}, army=100)
        self.run_cmd("战斗机巡航 1。", "22")
        self.run_cmd("战斗机巡航 2。")
        self.assertIn("耗油 0", self.run_cmd("发起空战 @22。"))
        self.assertEqual(self.record()["patrol"], 1)
        self.run_cmd("驻军 100。", "22")
        self.assertIn("待战", self.run_cmd("空降驻军 20 10。"))
        self.assertEqual(self.record()["staged"], 10)
        self.assertEqual(self.record()["army"], 190)
        self.run_cmd("撤回待战 10。")
        self.assertEqual(self.record()["army"], 200)

    def test_underground_construction_and_storage_queries(self):
        self.patch_player(tech=20, level=3)
        self.assertIn("尚未修建", self.run_cmd("我的地下工厂。"))
        self.assertIn("1 至 1", self.run_cmd("修建地下工厂 2。"))
        for facility in ("地下工厂", "机库", "弹药库"):
            self.assertIn("修建完成", self.run_cmd(f"修建{facility}。"))
            self.assertIn("每人限一座", self.run_cmd(f"修建{facility}。"))
        self.assertIn("当前存放：空", self.run_cmd("我的地下机库。"))
        current = self.record()
        self.patch_player(stock={**current["stock"], "战斗机": 1, "防空弹药": 50000})
        self.run_cmd("转入地下 工人 100。")
        self.run_cmd("转入地下 战斗机 1。")
        self.run_cmd("转入地下 防空弹药 50000。")
        self.assertIn("■工人：100 人", self.run_cmd("我的地下工厂。"))
        self.assertIn("■战斗机：1 架", self.run_cmd("我的地下机库。"))
        self.assertIn("■防空弹药：50,000 发", self.run_cmd("我的地下弹药库。"))
        self.assertIn("参与生产 2,050", self.run_cmd("我的资料。"))
        self.run_cmd("设置飞行编队 1。")
        self.assertIn("飞机：需 1 架｜现有 0 架", self.run_cmd("出动预览。"))
        self.patch_player(stock={**self.record()["stock"], "地下工厂": 3})
        self.assertIn("■工人：100 人", self.run_cmd("我的地下工厂。"))
        self.assertEqual(self.record()["stock"]["地下工厂"], 1)

    def test_ammo_depot_requires_own_valid_recon_and_a_successful_hit(self):
        self.run_cmd("修建机场 100。")
        self.patch_player(
            stock={"飞机": 2, "隐形飞机": 1, "预警机": 1, "石油": 100}, army=60, ap=20
        )
        self.patch_player(
            "22",
            stock={"弹药库": 1, "防空弹药": 150, "石油": 100},
            under={"防空弹药": 60000, "飞机": 2},
        )
        self.run_cmd("设置飞行编队 1。")
        prior = self.record()
        self.assertIn("有效坐标", self.run_cmd("空袭弹药库@22。"))
        self.assertEqual(self.record(), prior)
        recon = self.run_cmd("预警侦察 弹药库 @22。")
        code = next(iter(self.record()["underground_intel"]))
        self.assertIn(f"■设施坐标：{code}", recon)
        self.assertIn("有效坐标", self.run_cmd(f"空袭弹药库 {code}。", "22"))
        self.assertIn("有效坐标", self.run_cmd(f"空袭地下机库 {code}。"))
        self.assertIn("■被击落：1 架", self.run_cmd(f"空袭弹药库 {code}。"))
        self.assertIn("■目标石油损失：40", self.run_cmd("空袭石油@22。"))
        self.assertEqual(self.record("22")["under"]["防空弹药"], 60000)
        result = self.run_cmd(f"隐形轰炸地下弹药库{code}。")
        self.assertIn("■弹药库损失防空弹药：60,000 发", result)
        self.assertEqual(self.record("22")["under"], {"飞机": 2})
        self.assertEqual(self.record("22")["stock"]["防空弹药"], 50)
        self.assertIn("发起 未知", self.run_cmd("战报。", "22"))
        self.clock += rules.UNDERGROUND_RECON_SECONDS
        self.assertIn("有效坐标", self.run_cmd(f"空袭弹药库 {code}。"))

    def test_bombing_underground_factory_and_hangar_only_hits_their_contents(self):
        self.run_cmd("修建机场 100。")
        self.patch_player(stock={"飞机": 1, "隐形飞机": 1, "预警机": 1, "石油": 100}, army=60)
        self.patch_player(
            "22",
            workers=200,
            stock={"地下工厂": 1, "地下机库": 1, "飞机": 2},
            under={"工人": 60, "隐形飞机": 3, "防空弹药": 70},
        )
        self.run_cmd("设置飞行编队 1。")
        for facility, verb, damage in (
            ("地下工厂", "空袭", "工人：10 人"),
            ("地下机库", "隐形轰炸", "隐形飞机：1 架"),
        ):
            self.run_cmd(f"预警侦察 {facility} @22。")
            code = next(
                code for code, intel in self.record()["underground_intel"].items()
                if intel["facility"] == facility
            )
            self.assertIn(f"■{facility}损失{damage}", self.run_cmd(f"{verb}{facility} {code}。"))
        defender = self.record("22")
        self.assertEqual(defender["workers"], 190)
        self.assertEqual(defender["stock"]["飞机"], 2)
        self.assertEqual(defender["under"], {"工人": 50, "隐形飞机": 2, "防空弹药": 70})

    def test_ground_recon_retains_intel_when_plane_and_crew_are_lost(self):
        self.run_cmd("修建机场 100。")
        self.patch_player(stock={"侦察机": 1, "石油": 16}, army=10)
        self.patch_player(
            "22",
            workers=500,
            army=330,
            stock={"地下工厂": 1, "弹药库": 1, "防空弹药": 99, "重炮": 5, "石油": 900},
            under={"工人": 100, "防空弹药": 70000},
        )
        self.assertIn("■侦察机被击落：0 架", self.run_cmd("侦察 @22。"))
        self.assertEqual(self.record()["army"], 10)
        self.assertEqual(self.record("22")["stock"]["防空弹药"], 99)
        enemy = self.record("22")
        self.patch_player("22", stock={**enemy["stock"], "防空弹药": 101})
        result = self.run_cmd("侦察 @22。")
        for line in (
            "■地面工人：400 名", "■私人军队：330 名", "■重炮：5", "■石油：900",
            "■防空弹药：1 发", "■侦察机被击落：1 架", "■配员损失：10 名", "■敌方防空耗弹：100 发",
        ):
            self.assertIn(line, result)
        self.assertNotIn("地下", result)
        self.assertNotIn("弹药库", result)
        self.assertEqual(self.record()["army"], 0)
        self.assertEqual(self.record()["stock"], {"侦察机": 0, "石油": 0})
        self.assertEqual(self.record("22")["under"], enemy["under"])

    def test_retired_bunker_is_removed_from_old_player_data(self):
        self.patch_player(stock={"地堡": 2, "弹药库": 1}, hp={"地堡": 80}, intel={"22": {}})
        self.assertNotIn("地堡", self.run_cmd("库存。"))
        self.assertNotIn("地堡", self.run_cmd("军工配方。"))
        self.assertNotIn("地堡", self.run_cmd("菜单 空军。"))
        original = self.record()
        self.assertEqual(original["stock"], {"弹药库": 1})
        self.assertEqual(original["hp"], {})
        self.assertNotIn("intel", original)

    def test_community_rewards_and_escrow(self):
        self.run_cmd("签到。", "33")
        self.patch_player(money=50)
        self.run_cmd("发布任务 20 报告城市进度。")
        self.run_cmd("验收任务 1 @22。")
        self.run_cmd("验收任务 1 @22。")
        self.assertEqual(self.record("22")["money"], 20 + OPENING_MONEY)
        self.run_cmd("悬赏 @33 30。")
        self.patch_player("22", stock={"重炮": 1}, army=100)
        self.patch_player("33", army=50)
        self.assertIn("■领取悬赏：30", self.run_cmd("炮击 @33。", "22"))
        self.assertEqual(self.record("22")["money"], 50 + OPENING_MONEY)

    def test_welfare_rewards_are_granted_once(self):
        self.run_cmd("签到。", "33")
        reply = self.run_cmd("领取福利。", "33")
        self.assertIn("■增加工人：2,000", reply)
        self.assertIn("■获得生产资料：6,000", reply)
        self.assertIn("■获得石油：2,000", reply)
        self.assertIn("■获得钢铁：100", reply)
        self.assertIn("■获得世界货币：+1,000", reply)
        p = self.record("33")
        self.assertEqual(p["workers"], CHECKIN_WORKERS + rules.WELFARE_WORKERS)
        self.assertEqual(
            p["stock"],
            {"生产资料": rules.WELFARE_SUPPLIES, "石油": OPENING_OIL, "钢铁": OPENING_STEEL},
        )
        self.assertEqual(p["money"], OPENING_MONEY)
        self.assertIn("仅可领取一次", self.run_cmd("领取福利。", "33"))
        self.assertEqual(self.record("33"), p)

    def test_night_fire_uses_salvaged_tracer_by_gun(self):
        self.run_cmd("修建港口 100。")
        self.patch_player(stock={"重炮": 10, "打捞船": 1, "石油": 50}, army=20)
        self.patch_player("22", army=1000)
        before = self.record()
        self.assertIn("状态：暂无船队", self.run_cmd("遗迹打捞。"))
        self.assertEqual(self.record(), before)
        with patch("salvage.roll_rewards", return_value={"曳光弹": 1}):
            self.assertIn("■返航用时：10 分钟", self.run_cmd("遗迹打捞1。"))
        self.clock += 540
        self.assertIn("剩余返航时间：1 分钟", self.run_cmd("遗迹打捞。"))
        self.clock += 1
        self.assertIn("剩余返航时间：59 秒", self.run_cmd("遗迹打捞。"))
        self.clock += 58
        progress = self.run_cmd("遗迹打捞。")
        self.assertIn("状态：打捞中", progress)
        self.assertIn("剩余返航时间：1 秒", progress)
        self.assertEqual(self.record()["stock"]["打捞船"], 0)
        self.clock += 1
        self.assertIn("■获得曳光弹：1", self.run_cmd("遗迹打捞。"))

        def fire():
            with patch("military.random.randint", return_value=20):
                return self.run_cmd("炮击 @22。")

        self.clock = datetime(2026, 12, 10, 17, 59, 59, tzinfo=BEIJING).timestamp()
        self.assertIn("炮击成功", fire())
        self.clock += 1
        p = self.record()
        self.assertIn("请先发送「装填曳光弹。」", fire())
        self.assertEqual(self.record(), p)
        self.assertIn("■剩余夜间发射额度：10 门次", self.run_cmd("装填曳光弹。"))
        self.patch_player(army=120)
        self.assertIn("■剩余夜间发射额度：4 门次", fire())
        self.patch_player(army=100)
        self.assertIn("还差 1 门次", fire())
        self.patch_player(army=80)
        self.assertIn("■剩余夜间发射额度：0 门次", fire())
        self.assertEqual(self.record("22")["army"], 780)
        self.assertIn("■曳光弹库存：0 发", self.run_cmd("我的曳光弹。"))

        self.clock = datetime(2026, 12, 11, 5, 59, 59, tzinfo=BEIJING).timestamp()
        self.assertIn("夜间", fire())
        self.clock += 1
        self.assertIn("炮击成功", fire())

    def test_action_point_purchase_limit_and_query(self):
        self.patch_player(stock={"生产资料": 600})
        self.assertIn("■军事行动点：12/120", self.run_cmd("我的行动点。"))
        result = self.run_cmd("增加军事行动点数 5。")
        self.assertIn("■增加军事行动点：+5", result)
        self.assertIn("■消耗生产资料：500", result)
        self.assertIn("■军事行动点：18/120", self.run_cmd("增加军事行动点数。"))
        self.assertEqual(self.record()["stock"]["生产资料"], 0)
        before = self.record()
        self.assertIn("生产资料不足", self.run_cmd("增加军事行动点数 1。"))
        self.assertEqual(self.record(), before)

        self.patch_player(ap=118, stock={"生产资料": 500})
        before = self.record()
        self.assertIn("本次最多可增加 2 点", self.run_cmd("增加军事行动点数 3。"))
        self.assertEqual(self.record(), before)
        self.assertIn("■军事行动点：120/120", self.run_cmd("增加军事行动点数 2。"))
        self.assertEqual(self.record()["stock"]["生产资料"], 300)
        self.assertIn("已满", self.run_cmd("增加军事行动点数 1。"))
        self.next_hour()
        self.assertIn("■军事行动点：120/120", self.run_cmd("我的军事行动点数。"))

    def test_artillery_fires_as_many_guns_as_troops_can_crew(self):
        self.patch_player(army=19, stock={"重炮": 12})
        self.patch_player("22", army=1000)
        before = self.record()
        self.assertIn("至少需要 20", self.run_cmd("炮击 @22。"))
        self.assertEqual(self.record(), before)

        self.patch_player(army=70)
        with patch("military.random.randint", side_effect=[10, 20, 30]) as roll:
            result = self.run_cmd("炮击 @22。")
            self.assertIn("■出动重炮：3 门", result)
            self.assertIn("■敌方私人军队损失：60 人", result)
        self.assertEqual(roll.call_count, 3)
        self.assertTrue(all(call.args == (10, 30) for call in roll.call_args_list))
        self.assertEqual(self.record()["army"], 70)
        self.patch_player(army=299)
        with patch("military.random.randint", return_value=10):
            result = self.run_cmd("炮击 @22。")
            self.assertIn("■出动重炮：12 门", result)
            self.assertIn("■敌方私人军队损失：120 人", result)

    def test_salvage_fleet_returns_after_restart_and_delivers_once(self):
        self.run_cmd("修建港口 100。")
        self.patch_player(
            stock={"石油": 999, "打捞船": 20, "防空弹药": 49990},
            under={"防空弹药": 60000},
        )
        self.assertIn("1 至 20", self.run_cmd("遗迹打捞 21。"))
        p = self.record()
        self.assertIn("需要 1,000", self.run_cmd("遗迹打捞 20。"))
        self.assertEqual(self.record(), p)
        self.patch_player(stock={**p["stock"], "石油": 1000})
        with patch(
            "salvage.roll_rewards",
            return_value={
                "普通飞机": 1,
                "隐形飞机": 1,
                "世界货币": 60,
                "石油": 50,
                "防空弹药": 300,
            },
        ) as roll:
            self.assertIn("■返航用时：120 分钟", self.run_cmd("遗迹打捞 20。"))
        roll.assert_called_once_with(20)
        self.assertEqual(self.record()["stock"]["石油"], 0)
        self.assertEqual(self.record()["stock"]["打捞船"], 0)
        self.assertIn("已有打捞船在外", self.run_cmd("遗迹打捞1。"))
        self.game = Game(self.path, "77")
        self.clock += 7199
        self.assertIn("剩余返航时间：1 秒", self.run_cmd("遗迹打捞。"))
        self.assertEqual(self.record()["stock"]["打捞船"], 0)
        self.clock += 1
        self.assertIn("待领取", self.run_cmd("我的打捞。"))
        self.assertIn("请先发送", self.run_cmd("遗迹打捞1。"))
        self.assertIn("暂无船队", self.run_cmd("遗迹打捞。", "22"))
        self.run_cmd("库存。")
        self.assertEqual(self.record()["stock"]["打捞船"], 0)
        self.assertEqual(self.record()["money"], OPENING_MONEY)
        self.assertIn("状态：已领取", self.run_cmd("遗迹打捞。"))
        p = self.record()
        self.assertEqual(p["money"], OPENING_MONEY + 60)
        self.assertEqual(p["stock"]["打捞船"], 20)
        self.assertEqual(p["stock"]["战斗机"], 1)
        self.assertEqual(p["stock"]["隐形飞机"], 1)
        self.assertEqual(p["stock"]["防空弹药"], 50000)
        self.assertIn("超出库存上限的防空弹药：290", self.run_cmd("遗迹打捞。"))
        self.assertEqual(self.record(), p)
        with patch("salvage.roll_rewards", return_value={"钢铁": 4}):
            self.assertIn("■返航用时：10 分钟", self.run_cmd("遗迹打捞1。"))
        self.assertEqual(self.record()["stock"]["打捞船"], 19)
        self.assertEqual(self.record()["stock"]["石油"], 0)
        self.clock += 600
        self.assertIn("■获得钢铁：4", self.run_cmd("遗迹打捞。"))
        self.assertEqual(self.record()["stock"]["打捞船"], 20)

    def test_fighters_and_stealth_bombers_are_salvage_only(self):
        for name in ("战斗机", "隐形飞机", "隐形轰炸机"):
            self.assertIn("遗迹打捞获得", self.run_cmd(f"生产{name} 1。"))
        table = self.run_cmd("打捞掉落表。")
        self.assertIn("■石油：19%｜40～120", table)
        self.assertIn("■战斗机：0.1%｜1", table)
        self.assertIn("■隐形轰炸机：0.3%｜1", table)
        weights = sorted(weight for weight, _, _ in rules.SALVAGE_REWARDS.values())
        self.assertEqual(sum(weights), 10000)
        self.assertEqual(weights[:2], [10, 30])

    def test_aircraft_inventory_shows_every_type_and_location(self):
        self.patch_player(
            stock={"飞机": 5, "战斗机": 2, "小型运输机": 1, "预警机": 3, "石油": 100},
            under={"战斗机": 3, "隐形飞机": 4, "大型运输机": 6},
            patrol=1,
            army=40,
        )
        self.assertEqual(
            self.run_cmd("我的飞机。").splitlines()[2:],
            [
                "■飞机：地面 5 架｜地下 0 架",
                "■战斗机：地面 2 架｜地下 3 架｜巡航 1 架",
                "■隐形飞机：地面 0 架｜地下 4 架",
                "■小型运输机：地面 1 架｜地下 0 架",
                "■大型运输机：地面 0 架｜地下 6 架",
                "■侦察机：地面 0 架｜地下 0 架",
                "■预警机：地面 3 架｜地下 0 架",
            ],
        )
        self.assertIn("■战斗机：2", self.run_cmd("我的战斗机。"))

    def test_airplanes_and_fighters_use_separate_inventories(self):
        self.run_cmd("修建机场100。")
        self.run_cmd("设置飞行编队1。")
        self.patch_player(
            tech=10, army=80,
            stock={"普通飞机": 1, "石油": 60, "生产资料": 500, "地下机库": 1},
            under={"普通飞机": 2},
        )
        self.assertIn("■战斗机：1", self.run_cmd("我的战斗机。"))
        self.assertIn("■战斗机：2 架", self.run_cmd("我的地下机库。"))
        self.assertIn("需要可用的飞机 1 架", self.run_cmd("空袭@22。"))
        self.assertIn("完成装备：飞机", self.run_cmd("生产飞机。"))
        self.assertIn("战斗机巡航成功", self.run_cmd("战斗机巡航1。"))
        self.assertIn("需要可用的战斗机", self.run_cmd("战斗机巡航1。"))
        self.assertIn("■出动飞机：1 架", self.run_cmd("空袭@22。"))
        stock = self.record()["stock"]
        self.assertEqual((stock["飞机"], stock["战斗机"]), (1, 0))
        self.assertNotIn("普通飞机", stock)

    def test_reports_filtered_by_action_and_alliance(self):
        self.run_cmd("组建联军 星火。")
        self.run_cmd("修建机场 100。")
        self.patch_player(stock={"重炮": 1, "飞机": 1, "石油": 15}, army=100)
        self.patch_player("22", army=200)
        self.run_cmd("炮击 @22。")
        self.run_cmd("设置飞行编队 1。")
        self.run_cmd("空袭 军队 @22。")
        self.assertNotIn("重炮", self.run_cmd("历史空袭。"))
        self.assertIn("重炮", self.run_cmd("联军历史炮击。"))
        self.assertNotIn("飞机", self.run_cmd("联军历史炮击。"))
        self.assertIn("加入联军", self.run_cmd("联军历史空袭。", "22"))


if __name__ == "__main__":
    unittest.main()
