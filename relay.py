#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
弹框提醒 · 中转服务器 relay.py

只用 Python 标准库，不装任何第三方包。
两台电脑（中国 / 马来西亚）各装客户端，都只向外连这台中转：
客户端发提醒 -> 中转 -> 对方客户端弹框；回执原路返回。

接口（全部 JSON）：
  GET  /ping                 健康检查，不用口令
  GET  /poll?token=XXX       取我的待收消息（顺带报到 = 心跳），返回 peers 在线状态
  POST /send                 {"token","to","title","body"}  给对方发一条提醒
  POST /ack                  {"token","to","msg_id","action","reply"}
                             action: known=知道了 / later=稍后10分钟 / reply=回了一句话

规则：
  - 每个用户一个口令（token），中转只认配置里的两个人。
  - 对方不在线时消息暂存 offline_ttl_seconds（默认 30 分钟），对方一上线（来 poll）
    立刻收到；超过 30 分钟还没送达，中转给发送方回一条 system 消息告知未送达。
  - 队列存在 relay_state.json，重启中转不丢暂存的消息。

运行：
  python3 relay.py                 # 默认读同目录 relay_config.json，监听 0.0.0.0:8899
  python3 relay.py --config xxx.json --port 8899
"""
import argparse
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

DEFAULT_CONFIG = "relay_config.json"
DEFAULT_STATE = "relay_state.json"


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


class Relay:
    def __init__(self, config_path, state_path):
        self.config_path = config_path
        self.state_path = state_path
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        self.port = int(cfg.get("port", 8899))
        self.offline_ttl = int(cfg.get("offline_ttl_seconds", 1800))
        self.online_window = int(cfg.get("online_window_seconds", 30))
        self.users = cfg.get("users", {})  # key -> {"name":..., "token":...}
        if len(self.users) < 2:
            raise SystemExit("relay_config.json 里至少要配两个用户（users）。")
        self.token_to_key = {u.get("token"): k for k, u in self.users.items()
                             if u.get("token")}
        for k, u in self.users.items():
            if not u.get("token") or u["token"].startswith("CHANGE-ME"):
                raise SystemExit(f"用户 {k} 的 token 还是占位符，请先在 relay_config.json 里改掉。")
        self.lock = threading.Lock()
        self.messages = {k: [] for k in self.users}  # key -> [msg, ...] 未取走的
        self.last_seen = {k: 0.0 for k in self.users}
        self.counter = 0
        self._load_state()

    # ---- 持久化 ----
    def _load_state(self):
        if not os.path.exists(self.state_path):
            return
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                st = json.load(f)
            self.counter = int(st.get("counter", 0))
            saved = st.get("messages", {})
            for k in self.messages:
                if isinstance(saved.get(k), list):
                    self.messages[k] = saved[k]
            log(f"已从 {self.state_path} 恢复 {sum(len(v) for v in self.messages.values())} 条暂存消息")
        except Exception as e:  # noqa: BLE001 - 启动时坏状态文件不致命
            log(f"恢复状态失败（忽略，从空开始）：{e}")

    def _save_state(self):
        # 调用方已持 lock
        try:
            tmp = self.state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"counter": self.counter, "messages": self.messages},
                          f, ensure_ascii=False)
            os.replace(tmp, self.state_path)
        except Exception as e:  # noqa: BLE001 - 存盘失败不阻塞转发
            log(f"保存状态失败：{e}")

    # ---- 业务 ----
    def _new_id(self):
        self.counter += 1
        return f"m{self.counter}"

    def _ttl_text(self):
        if self.offline_ttl >= 60:
            return f"{self.offline_ttl // 60}分钟"
        return f"{self.offline_ttl}秒"

    def _sweep_expired(self):
        # 调用方已持 lock；过期的提醒给发送方回一条“未送达”系统消息
        now = time.time()
        for key in list(self.messages):
            keep = []
            for m in self.messages[key]:
                if now > m.get("expires_at", 0):
                    if m.get("kind") == "notify":
                        sender = m.get("from")
                        if sender in self.messages:
                            self.messages[sender].append({
                                "id": self._new_id(),
                                "kind": "system",
                                "from": "relay",
                                "from_name": "中转",
                                "title": "",
                                "body": f"对方{self._ttl_text()}内未上线，提醒未送达：{m.get('title') or m.get('body', '')}",
                                "action": None,
                                "reply": "",
                                "sent_at": now_iso(),
                                "expires_at": now + 3600,
                            })
                    # 过期的 ack / system 直接丢弃
                else:
                    keep.append(m)
            self.messages[key] = keep

    def _peer_status(self, me_key):
        now = time.time()
        peers = []
        for k, u in self.users.items():
            if k == me_key:
                continue
            peers.append({"key": k, "name": u.get("name", k),
                          "online": (now - self.last_seen.get(k, 0)) <= self.online_window})
        return peers

    def poll(self, token):
        key = self.token_to_key.get(token)
        if not key:
            return None, "bad token"
        with self.lock:
            self.last_seen[key] = time.time()
            self._sweep_expired()
            msgs = self.messages[key]
            self.messages[key] = []
            peers = self._peer_status(key)
            self._save_state()
        return {"messages": msgs, "peers": peers}, None

    def send(self, token, to_key, title, body):
        from_key = self.token_to_key.get(token)
        if not from_key:
            return None, "bad token"
        if to_key not in self.users:
            return None, "unknown recipient"
        title = (title or "").strip()
        body = (body or "").strip()
        if not body:
            return None, "empty body"
        with self.lock:
            self._sweep_expired()
            msg = {
                "id": self._new_id(),
                "kind": "notify",
                "from": from_key,
                "from_name": self.users[from_key].get("name", from_key),
                "title": title,
                "body": body,
                "action": None,
                "reply": "",
                "sent_at": now_iso(),
                "expires_at": time.time() + self.offline_ttl,
            }
            self.messages[to_key].append(msg)
            peer_online = (time.time() - self.last_seen.get(to_key, 0)) <= self.online_window
            self._save_state()
        return {"id": msg["id"], "peer_online": peer_online}, None

    def ack(self, token, to_key, msg_id, action, reply):
        from_key = self.token_to_key.get(token)
        if not from_key:
            return None, "bad token"
        if to_key not in self.users:
            return None, "unknown recipient"
        if action not in ("known", "later", "reply"):
            return None, "bad action"
        with self.lock:
            self._sweep_expired()
            msg = {
                "id": self._new_id(),
                "kind": "ack",
                "from": from_key,
                "from_name": self.users[from_key].get("name", from_key),
                "title": "",
                "body": "",
                "action": action,
                "reply": (reply or "").strip(),
                "msg_id": msg_id,
                "sent_at": now_iso(),
                "expires_at": time.time() + 3600,
            }
            self.messages[to_key].append(msg)
            self._save_state()
        return {"ok": True}, None


def make_handler(relay):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # 不用默认的 stderr 日志
            pass

        def _json(self, code, obj):
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _read_json(self):
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if n <= 0:
                return {}
            raw = self.rfile.read(n)
            try:
                return json.loads(raw.decode("utf-8"))
            except Exception:  # noqa: BLE001
                return None

        def do_GET(self):  # noqa: N802 - http.server 固定命名
            parsed = urlparse(self.path)
            if parsed.path == "/ping":
                self._json(200, {"ok": True, "service": "popup-relay", "now": now_iso()})
                return
            if parsed.path == "/poll":
                token = parse_qs(parsed.query).get("token", [""])[0]
                data, err = relay.poll(token)
                if err:
                    self._json(401, {"ok": False, "error": err})
                    return
                self._json(200, {"ok": True, **data})
                return
            self._json(404, {"ok": False, "error": "not found"})

        def do_POST(self):  # noqa: N802
            parsed = urlparse(self.path)
            body = self._read_json()
            if body is None:
                self._json(400, {"ok": False, "error": "bad json"})
                return
            if parsed.path == "/send":
                data, err = relay.send(body.get("token", ""), body.get("to", ""),
                                       body.get("title", ""), body.get("body", ""))
                if err:
                    code = 401 if err == "bad token" else 400
                    self._json(code, {"ok": False, "error": err})
                    return
                log(f"send {body.get('to')}: {data['id']} online={data['peer_online']}")
                self._json(200, {"ok": True, **data})
                return
            if parsed.path == "/ack":
                data, err = relay.ack(body.get("token", ""), body.get("to", ""),
                                      body.get("msg_id", ""), body.get("action", ""),
                                      body.get("reply", ""))
                if err:
                    code = 401 if err == "bad token" else 400
                    self._json(code, {"ok": False, "error": err})
                    return
                self._json(200, {"ok": True, **data})
                return
            self._json(404, {"ok": False, "error": "not found"})

    return Handler


def main():
    ap = argparse.ArgumentParser(description="弹框提醒 · 中转服务器")
    ap.add_argument("--config", default=DEFAULT_CONFIG, help="relay_config.json 路径")
    ap.add_argument("--port", type=int, default=None, help="覆盖配置里的端口")
    ap.add_argument("--state", default=DEFAULT_STATE, help="队列持久化文件路径")
    args = ap.parse_args()

    cfg_path = args.config
    if not os.path.exists(cfg_path):
        print(f"找不到 {cfg_path}。请先复制 relay_config.example.json 为 relay_config.json，")
        print("把里面两个用户的 token 改成你自己的口令（两边客户端各用一个），再启动。")
        sys.exit(1)
    relay = Relay(cfg_path, args.state)
    port = args.port or relay.port
    ttl_text = (f"{relay.offline_ttl // 60} 分钟" if relay.offline_ttl >= 60
                else f"{relay.offline_ttl} 秒")
    server = ThreadingHTTPServer(("0.0.0.0", port), make_handler(relay))
    log(f"中转已启动：0.0.0.0:{port}，用户：{', '.join(relay.users)}，离线暂存 {ttl_text}")
    log("按 Ctrl+C 停止。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log("已停止。")
        server.shutdown()


if __name__ == "__main__":
    main()
