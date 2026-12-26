# Yudu · 鱼肚文游

[简体中文](README.md) · **English guide**

Yudu is a multiplayer strategy game played through text commands in a QQ group chat. Everyone shares one city, but each player runs a factory, manages a workforce, and keeps a separate inventory and wallet.

You get **three production actions per hour**. You could mine ore and smelt steel, build a cargo plane to deliver a friend's order, or send a salvage fleet after rare aircraft. The same people who helped build the airport can later compete for control of the city.

[Play locally](#play-locally) · [First hour](#your-first-hour) · [Trade](#make-your-first-trade) · [Salvage](#send-a-salvage-fleet) · [Combat](#combat-and-defense) · [Host a QQ game](#host-a-qq-game)

## Play locally

Use Python 3.10 or later. The game uses the Python standard library and SQLite. Open the project directory in a terminal and run the following command. On Windows, you can also double-click `开始游戏.cmd`.

```sh
python game.py
```

The console starts as player `甲` and creates `local.sqlite3` on first launch. The local game and QQ server use separate saves.

| Console command | Effect |
| --- | --- |
| `/玩家 乙` | Switch to a second player, 乙 |
| `/玩家 甲` | Return to the first player, 甲 |
| `/加时 1` | Advance the local game clock by one hour for all players |
| `/退出` | Exit the console |

## Your first hour

Already in a QQ group running Yudu? Start here. **Commands and game replies are in Chinese.** Copy one line at a time into the group chat or local console. Wait for a reply headed `【鱼肚文游】` after each command.

```text
签到
领取福利
领取厂房
城市招募工人
我的资料
库存
```

| Command | What happens |
| --- | --- |
| `签到` | Register on your first visit. Check in daily for 150–300 workers plus oil, steel, and world currency. Every third consecutive day adds 100 currency. Missing a day resets the streak. |
| `领取福利` | Collect a one-time grant of 2,000 workers, 6,000 production supplies, 2,000 oil, 100 steel, and 1,000 currency. |
| `领取厂房` | Claim your first factory with room for 10,000 workers. |
| `城市招募工人` | Recruit up to 500 additional workers per day. Use `城市招募工人100` to recruit just 100. |
| `我的资料` | Check active workers, production power, technology, remaining actions, troops, and funds. |
| `库存` | Inspect your stockpile. |

### Turn iron ore into steel

Check `查看城市` for the city's facilities. Skip the first line below if the steel mill is already complete and operational.

```text
修建炼钢厂100
生产
开采铁矿石
炼制钢铁5
```

Building the public steel mill costs supplies. The next three commands use your three production actions. The first produces supplies, the second mines 16 iron ore, and the third turns 10 ore into 5 steel. You should have 6 ore left from this run. To produce fuel instead, spend one action on `开采石油` for 100 oil.

Actions reset at the top of each hour, and daily limits reset at midnight. The game follows Beijing time (UTC+8). You can keep trading, research technology, and contribute to public buildings while you wait.

### Grow your factory

- **Production power** determines how much you can make in one action. Each active worker contributes 10 power times your production technology level. Only workers on duty above ground and within available factory capacity contribute. Use `改进生产技术` to raise the multiplier by one level, up to 150. Higher levels cost more supplies.
- **Technology** unlocks equipment recipes. Use `提升科技3` to gain three levels, taking a new player from level 1 to 4. Look up a specific item with `词典 小型运输机` or list equipment requirements with `军工配方`.
- **Production lines** improve yields or reduce equipment requirements. Mining requires 2,000 power. An oil line (`搭建石油生产线`) increases output from 100 to 150. An iron ore line (`搭建铁矿石生产线`) increases it from 16 to 24. You can have one line at a time. Check it with `我的生产线`. Building a line and removing one with `拆除生产线` each use one production action.
- **Production supplies** pay for wages, construction, and research. By default, wages cost 10 supplies per 100 active workers, rounded up to whole groups of 100. If stability drops below 20, spend one action on `工人休假100` to put 100 workers on leave and raise stability. Recall them with `召回工人100`.
- **World currency** pays for player trades. Use `兑换世界货币100` to convert 500 supplies into 100 currency before any alliance tax.

## Make your first trade

Suppose 甲 agrees to sell 5 steel to 乙 for 100 currency. Both players should check in and claim their starter grants. The seller also needs a factory. If you used all three actions above, wait for the next hour or use `/加时 1` locally.

1. As 甲, check that the city's airport is operational. Build it with `修建机场100` if needed. Starting at technology level 1, use `提升科技3` to reach level 4.
2. Use `生产小型运输机` to build a small transport plane. It requires 6,000 power. Use `私人扩军6` to recruit its crew and keep 10 oil for the flight.
3. As 乙, pay the seller with `转账@甲 100`. In QQ, select the actual member with the mention picker. In the local console, type the name as shown.
4. As 甲, send `援助@乙 钢铁5` to deliver the steel. Check the results with `我的货币` for your wallet and `我的钢铁` for steel.

Payment and delivery are separate actions. A small transport carries 20 units for 10 oil. A large transport carries 200 units for 40 oil and uses the command `运输@乙 钢铁200`.

## Send a salvage fleet

1. Check `查看城市` for an operational port or canal. Use `修建港口100` to build a port if needed.
2. Reach technology level 8. Use `提升科技7` from level 1, or `提升科技4` from level 4. Set aside 40 steel, 12,000 production power, and two production actions. Remove any existing line first, which costs an extra action.
3. Send `搭建海军生产线` to build the naval line, then `生产打捞船` to build a salvage vessel.
4. Send `遗迹打捞1` for a 10-minute trip costing 50 oil. You can send up to 20 vessels together. A full fleet uses 1,000 oil and returns in two hours.
5. Send **`遗迹打捞`** without a number to check the countdown. It switches to seconds in the last minute. **Send it again after the fleet returns to collect the vessels and rewards.** You can depart again as soon as you collect them.

Each vessel rolls one reward. Salvage is the only source of fighters (0.1% per vessel) and stealth aircraft (0.3%). Other rewards include materials, ammunition, and equipment. See `打捞掉落表` for the full loot table.

## Build an alliance and take control of the city

The group shares public infrastructure. Use `修建机场30` to contribute to a partially built airport, or `维护设施机场1` to repair damage. Check the mayor, garrison, air defenses, and public facilities with `查看城市`.

- **Form an alliance.** Send `组建联军 海港队`, then `邀请加入联军@乙`. The invited player accepts with `加入联军 海港队`. Members can donate with `上缴钢铁5`. Commanders and deputies can distribute resources with `分配@乙 钢铁5`. Alliance tax starts at zero and applies when members convert supplies into currency.
- **Occupy an empty city.** Recruit 100 troops with `私人扩军100`, then station them with `驻军100` to take control. Stationed troops leave your available private army.
- **Challenge a garrison.** Check the defending force first. Use `发动巷战100` for street fighting or `围攻城市401` for a siege. A siege requires more than three times the defending troop count.

## Combat and defense

You can attack another player directly. Check available crews with `军备配员` and military action points with `我的行动点`. You recover 2 points each hour up to 120. Use `增加军事行动点数10` to buy 10 points at 100 supplies each.

| Action | Command and cost |
| --- | --- |
| Artillery | `炮击@乙` costs 2 action points. Each heavy gun needs 20 available troops and can inflict 10–30 casualties on the target's private army. Guns fire directly from 06:00 until 18:00 Beijing time. At night, load salvaged tracers with `装填曳光弹`. One tracer covers 10 gun shots. |
| Rocket artillery | `火箭弹攻击学校1` and `火箭攻击军事基地1` target public facilities. Each rocket needs a launcher and 30 troops. A volley costs 3 points. Use `部署铁穹1,10` to deploy one city interceptor with 10 rounds against incoming rockets. |
| Revolution | `革命@乙` transfers up to 20 of the target's active surface workers at a cost of 3 points and 5 stability. |
| Air defense | Surface ammunition fires automatically. Every 100 rounds can bring down one aircraft. The surface stockpile holds up to 50,000 rounds. |
| Reports | Use `查看历史记录` to see the last 10 attacks against you, including times, methods, and losses. Attacker names follow visibility rules. Use `战报` to see available battle reports. |

### Plan a flight

Build a standard aircraft with `生产飞机` at technology level 10 and 20,000 power. An aircraft production line lowers this to 10,000. Check `我的飞机` for aircraft above ground, underground, and on patrol. An air raid needs an operational airport and hangar.

1. Use `设置飞行编队1` to set a formation of one aircraft. The setting stays in effect for standard raids, stealth raids, and railway bombing until you change it.
2. Use `出动预览` to check aircraft, crew, fuel, action points, and facilities at no cost. Each standard aircraft needs 40 troops and 15 oil. The first 10 aircraft cost 3 points in total, plus 1 for each additional group of up to 10.
3. Pick a target. Use `空袭@乙` for troops, `空袭工人@乙` for workers, `空袭石油@乙` for fuel, or `空袭厂房@乙` for a factory.

For stealth raids, use `隐形轰炸预览` and `隐形轰炸@乙`. Each stealth aircraft needs 60 troops and 40 oil. The first 10 aircraft cost 4 points, with the same scaling as standard raids. Fighters use `战斗机巡航1` for patrol and `发起空战@乙` for air combat. Recall patrols with `战斗机返航` to free their crews.

Use `侦察@乙` to inspect a player's surface assets. This requires a reconnaissance aircraft, 10 troops, 8 oil, and 1 point. If the defender has at least 100 surface rounds, you receive the intelligence but lose the aircraft and crew.

### Underground storage

Each player can build one underground factory (`修建地下工厂`), one hangar (`修建地下机库`), and one ammunition depot (`修建弹药库`). Each costs one production action. Inspect their contents with `我的地下工厂`, `我的地下机库`, and `我的弹药库`.

Storage capacity is unlimited underground. Workers, aircraft, and ammunition must return to the surface before use. Try `转入地下 防空弹药 500` to store 500 rounds and `转入地面 防空弹药 500` to retrieve them. A transfer that would exceed the surface limit fails in full.

To target a depot, use `预警侦察弹药库@乙` to obtain coordinates, then replace `坐标` in `空袭弹药库 坐标` with the returned code. Coordinates are personal and expire after two hours. Reconnaissance requires one early warning aircraft, 30 troops, 20 oil, and 2 points.

Surface defenses intercept incoming aircraft first. Each surviving standard aircraft can hit up to 10 underground workers or 2 stored aircraft. Stealth raids deal 80% of normal damage, rounded down. A successful hit on an ammunition depot destroys its entire stock.

## Find commands in chat

Use `词典` to open the command dictionary. Try `词典 打捞船` for the salvage vessel's uses, sources, and requirements, or browse `词典 经营` (industry), `词典 空军` (air operations), and `词典 联军` (alliances).

The parser accepts both `词典打捞船` and `词典 打捞船`. You can target a registered player with their QQ number instead of a mention. Separate adjacent numbers with a space or comma, as in `转账123456789,100`.

## Host a QQ game

Use a logged-in OneBot v11 client such as NapCat on the same machine as the game. Replace the example group ID in the command below with your own.

```sh
python game.py serve --group 123456789 --port 8765
```

Enable HTTP POST event reporting and quick replies in the client. Set the reporting URL to `http://127.0.0.1:8765/onebot`. If you enable event signing, set the server's `ONEBOT_SECRET` environment variable to the same signing secret before launch. Send `词典` in the selected group to test the connection. See the OneBot v11 specifications for [HTTP POST](https://github.com/botuniverse/onebot-11/blob/master/communication/http-post.md) and [group messages](https://github.com/botuniverse/onebot-11/blob/master/event/message.md).

The server binds its SQLite save to one group on first launch. The default file is `game.sqlite3`. Pass `--db PATH` to use a different file. Stop the server before copying the database for a backup. On Windows, open `编辑玩家数据.cmd` to inspect or edit the default server save. Keep live saves and private configuration local.

## Tests and game rules

```sh
python -m unittest -v
```

Tests run against temporary databases and cover player registration, trading, hourly resets, concurrent transfers, combat, salvage, city control, and OneBot callbacks. Edit [rules.py](rules.py) to tune the game and restart the server to apply changes.

The original [design outline](docs/QQ文游制作大纲.md) and [implementation roadmap](docs/QQ文游实现路线.md) are available in Chinese.
