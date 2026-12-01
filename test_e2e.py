#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端测试：跑一个中转 + 一个 Jason 客户端（xvfb 下），
用阿明的口令直接调中转接口模拟对方，验证：弹框出现 -> 点知道了 -> 回执到达；
直接弹 -> 对方收到；定时弹（入口解析 + 到点发送）-> 对方收到。
运行：xvfb-run -a python3 test_e2e.py   （需中转先起在 127.0.0.1:8901）
"""
import json
import os
import sys
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import messagebox

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import client as C  # noqa: E402

RELAY = "http://127.0.0.1:8901"
RESULTS = {}
WARNINGS = []


def check(name, ok, detail=""):
    RESULTS[name] = bool(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}", flush=True)


def main():
    # 测试里不弹模态框（会卡住无人点的 xvfb），只记录
    messagebox.showwarning = lambda *a, **k: WARNINGS.append(a)

    cfg = {
        "my_name": "Jason", "my_key": "jason", "my_token": "tok-jason-test",
        "relay_url": RELAY, "peer_name": "阿明", "peer_key": "aming",
        "avatar_me": os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "avatar-man-small.gif"),
        "avatar_peer": os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "avatar-woman-small.gif"),
        "snooze_minutes": 10, "poll_seconds": 1,
    }
    aming = C.RelayClient(RELAY, "tok-aming-test")
    root = tk.Tk()
    root.withdraw()
    app = C.App(root, cfg)
    app.root.deiconify()

    def step_send_from_peer():
        res = aming.send("jason", "提醒", "下午三点开会，记得带报表")
        check("peer-send-ok", bool(res and res.get("ok")), str(res))

    def step_popup_shown():
        ok = app.current_popup is not None
        check("popup-shown", ok)
        if ok:
            app.current_popup._known()

    def step_ack_received():
        res = aming.poll()
        acks = [m for m in (res or {}).get("messages", [])
                if m.get("kind") == "ack" and m.get("action") == "known"]
        check("ack-known-received", len(acks) >= 1, f"acks={len(acks)}")

    def step_direct_send():
        app.title_entry.delete(0, tk.END)
        app.title_entry.insert(0, "提醒")
        app.body_text.delete("1.0", tk.END)
        app.body_text.insert("1.0", "测试直接弹")
        app._send_now()
        res = aming.poll()
        got = [m for m in (res or {}).get("messages", [])
               if m.get("kind") == "notify" and m.get("body") == "测试直接弹"]
        check("direct-send-received", len(got) >= 1, f"got={len(got)}")

    def step_schedule_entry():
        # 入口解析：填下一分钟（一定是未来时间），应成功加入列表且无警告
        when = (datetime.now() + timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M")
        app.when_entry.delete(0, tk.END)
        app.when_entry.insert(0, when)
        app.body_text.delete("1.0", tk.END)
        app.body_text.insert("1.0", "测试定时弹")
        app._schedule_from_button()
        check("scheduled-listed", len(app.scheduled) >= 1 and not WARNINGS,
              f"scheduled={len(app.scheduled)} warnings={WARNINGS}")

    def step_schedule_fire():
        # 到点发送：把列表里那条的时间改成当前分钟，跑一次检查，应发出并清空
        now_min = datetime.now().strftime("%Y-%m-%d %H:%M")
        for item in app.scheduled:
            item["when"] = now_min
        app._save_scheduled()
        app._check_scheduled()
        res = aming.poll()
        got = [m for m in (res or {}).get("messages", [])
               if m.get("kind") == "notify" and m.get("body") == "测试定时弹"]
        check("scheduled-send-received", len(got) >= 1 and len(app.scheduled) == 0,
              f"got={len(got)} remaining={len(app.scheduled)}")

    def step_snooze():
        # 稍后重弹：模拟对方对刚那条直接弹点“稍后”，应生成一条 10 分钟后的定时
        msg_id = next(iter(app.sent_msgs), None)
        if not msg_id:
            check("snooze-rescheduled", False, "no sent_msgs")
            return
        # 直接调客户端的 ack 处理（等价于收到对方的 later 回执）
        app._handle_ack({"kind": "ack", "action": "later", "msg_id": msg_id,
                         "from_name": "阿明"})
        ok = len(app.scheduled) >= 1
        check("snooze-rescheduled", ok, f"scheduled={len(app.scheduled)}")
        # 清理这条，避免写进 scheduled.json 留给用户
        app.scheduled = []
        app._save_scheduled()

    def finish():
        failed = [k for k, v in RESULTS.items() if not v]
        print("RESULT: " + ("ALL PASS" if not failed else f"FAILED: {failed}"), flush=True)
        try:
            os.remove(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "scheduled.json"))
        except OSError:
            pass
        app.stop = True
        try:
            root.destroy()
        except tk.TclError:
            pass
        sys.exit(0 if not failed else 1)

    root.after(1000, step_send_from_peer)
    root.after(4000, step_popup_shown)
    root.after(6500, step_ack_received)
    root.after(8000, step_direct_send)
    root.after(10000, step_schedule_entry)
    root.after(12000, step_schedule_fire)
    root.after(14000, step_snooze)
    root.after(15000, finish)
    try:
        root.mainloop()
    except SystemExit as e:
        sys.exit(int(e.code or 0))


if __name__ == "__main__":
    main()
