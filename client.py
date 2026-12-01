#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
弹框提醒 · 客户端 client.py

只用 Python 标准库（tkinter + urllib），Mac / Windows 通用。
两台电脑各装一份，都连同一台中转服务器（relay.py）。

功能（按设计稿）：
  发送窗口：选对方（头像 + 在线状态）、标题、内容、[直接弹] [定时弹]、
            定时时间 + 确认定时、定时列表（可取消）、记录、连接状态。
  弹框：屏幕中间正上方、毛玻璃白卡（半透明）、发件人动图头像、
        内容、回复框、[知道了] [稍后 10 分钟]、右上角 ×。
  回执：对方点知道了 / 稍后 / 回一句话，原路返回，记进发送方的记录。
  稍后：对方点“稍后 10 分钟”，发送方这边 10 分钟后自动再弹一次。
  定时：定时存在本机，到点自动发（软件要开着）。
  离线：对方不在线时中转暂存 30 分钟，对方上线就弹；超时中转会回告未送达。

配置：同目录 config.json（首次运行自动从 config.example.json 复制一份，
请把 relay_url 和 my_token 填好再启动）。

运行：python3 client.py
"""
import json
import os
import platform
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import messagebox
import urllib.request
import urllib.error

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
CONFIG_EXAMPLE = os.path.join(APP_DIR, "config.example.json")
SCHEDULED_PATH = os.path.join(APP_DIR, "scheduled.json")

def _force_light_mode():
    """macOS：强制本程序用浅色外观（Aqua），不受系统深色模式影响。
    必须在创建 tk.Tk() 之前调用。用 AppKit（ctypes），失败时静默跳过。"""
    if platform.system() != "Darwin":
        return
    try:
        import ctypes
        import ctypes.util
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]

        def _cls(name):
            return objc.objc_getClass(name.encode("utf-8"))

        def _sel(name):
            return objc.sel_registerName(name.encode("utf-8"))

        NSApplication = _cls("NSApplication")
        NSAppearance = _cls("NSAppearance")
        NSString = _cls("NSString")
        if not NSApplication or not NSAppearance or not NSString:
            return
        # NSApplication.sharedApplication
        objc.objc_msgSend.restype = ctypes.c_void_p
        objc.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        app = objc.objc_msgSend(NSApplication, _sel("sharedApplication"))
        if not app:
            return
        # NSString "NSAppearanceNameAqua"
        objc.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                      ctypes.c_char_p]
        name_aqua = objc.objc_msgSend(
            NSString, _sel("stringWithUTF8String"), b"NSAppearanceNameAqua")
        if not name_aqua:
            return
        # NSAppearance.appearanceNamed(name_aqua)
        objc.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                      ctypes.c_void_p]
        appearance = objc.objc_msgSend(
            NSAppearance, _sel("appearanceNamed:"), name_aqua)
        if not appearance:
            return
        # [app setAppearance:appearance]
        objc.objc_msgSend(app, _sel("setAppearance:"), appearance)
    except Exception:  # noqa: BLE001 - 强制浅色失败就按原来的配色走
        pass


def _is_dark_mode():
    """macOS 深色模式检测。
    优先读 ~/Library/Preferences/.GlobalPreferences.plist 的
    AppleInterfaceStyle（不用调外部命令，更可靠）；
    读不到再用 defaults 命令兜底。非 macOS 返回 False。"""
    if platform.system() != "Darwin":
        return False
    # 方法一：直接读偏好设置文件
    try:
        import plistlib
        prefs_path = os.path.expanduser(
            "~/Library/Preferences/.GlobalPreferences.plist")
        with open(prefs_path, "rb") as f:
            prefs = plistlib.load(f)
        if prefs.get("AppleInterfaceStyle") == "Dark":
            return True
        # 键不存在 = 浅色；键存在但不是 Dark 也按浅色
        if "AppleInterfaceStyle" in prefs:
            return False
    except Exception:  # noqa: BLE001 - 读不到就走兜底
        pass
    # 方法二：defaults 命令兜底
    try:
        out = subprocess.run(
            ["defaults", "read", "-g", "AppleInterfaceStyle"],
            capture_output=True, text=True, timeout=3)
        return out.stdout.strip() == "Dark"
    except Exception:  # noqa: BLE001 - 读不到就按浅色
        return False


_DARK_MODE = _is_dark_mode()

if _DARK_MODE:
    # 深色模式：深底 + 浅字，和系统外观一致
    BLUE = "#0A84FF"
    BLUE_ACTIVE = "#2E9BFF"
    DARK = "#F5F5F7"        # 主文字
    GRAY = "#AEAEB2"        # 次要文字
    LABEL_FG = "#E5E5E7"    # 小标题
    LOG_FG = "#A1A1A6"      # 记录文字
    LIGHT_BG = "#1C1C1E"    # 窗口底
    CARD = "#2C2C2E"        # 卡片 / 白色面
    FIELD_BG = "#2C2C2E"    # 输入框底
    SOFT = "#2C2C2E"        # 柔和面（对方栏、定时行、回复框）
    TINT = "#1E2A38"        # 浅蓝 tint（定时框）
    BORDER = "#48484A"
    CARD_OUTLINE = "#48484A"
    RED = "#FF6B6B"         # 未连接
    GREEN = "#30D158"       # 在线
    TRANSPARENT = "#2C2C2E"  # Windows 透明色
else:
    # 浅色模式（原设计）
    BLUE = "#2F80ED"
    BLUE_ACTIVE = "#2B6FD6"
    DARK = "#1E1E1E"
    GRAY = "#828282"
    LABEL_FG = "#3C3C3C"
    LOG_FG = "#646464"
    LIGHT_BG = "#F5F7FA"
    CARD = "#FFFFFF"
    FIELD_BG = "#FFFFFF"
    SOFT = "#F7F9FB"
    TINT = "#EBF3FE"
    BORDER = "#D2D7DE"
    CARD_OUTLINE = "#C9D2DC"
    RED = "#C0392B"
    GREEN = "#27A35C"
    TRANSPARENT = "#F5F5F5"


# ---------------------------------------------------------------- 配置
def load_config():
    if not os.path.exists(CONFIG_PATH):
        if os.path.exists(CONFIG_EXAMPLE):
            with open(CONFIG_EXAMPLE, "r", encoding="utf-8") as f:
                example = f.read()
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                f.write(example)
        print("已生成 config.json，请先填好 relay_url 和 my_token 再启动。")
        print("（relay_url 是中转地址，如 http://你的ECS公网IP:8901）")
        sys.exit(0)
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    if not cfg.get("my_token") or cfg["my_token"].startswith("CHANGE-ME"):
        print("请先在 config.json 里把 my_token 改成中转上给你配的口令。")
        sys.exit(0)
    if not cfg.get("relay_url") or "ECS" in cfg.get("relay_url", ""):
        print("请先在 config.json 里把 relay_url 改成中转地址，如 http://1.2.3.4:8901")
        sys.exit(0)
    return cfg


# ---------------------------------------------------------------- 中转接口
class RelayClient:
    def __init__(self, relay_url, token):
        self.relay_url = relay_url.rstrip("/")
        self.token = token

    def _request(self, method, path, payload=None, timeout=8):
        url = self.relay_url + path
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            url, data=data, method=method,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                return json.loads(e.read().decode("utf-8"))
            except Exception:  # noqa: BLE001
                return {"ok": False, "error": f"http {e.code}"}
        except Exception as e:  # noqa: BLE001 - 断网、超时都算未连接
            return None

    def poll(self):
        return self._request("GET", f"/poll?token={self.token}")

    def send(self, to_key, title, body):
        return self._request("POST", "/send",
                             {"token": self.token, "to": to_key,
                              "title": title, "body": body})

    def ack(self, to_key, msg_id, action, reply=""):
        return self._request("POST", "/ack",
                             {"token": self.token, "to": to_key,
                              "msg_id": msg_id, "action": action, "reply": reply})


# ---------------------------------------------------------------- 动图
class AnimatedGif:
    """tkinter 动图：循环播放 GIF 每一帧，失败时退化为静态首字母。"""

    def __init__(self, label, path, size, fallback_text="?"):
        self.label = label
        self.frames = []
        self.index = 0
        self.timer = None
        self.size = size
        try:
            i = 0
            while True:
                frame = tk.PhotoImage(file=path, format=f"gif -index {i}")
                if size and (frame.width() != size or frame.height() != size):
                    # 等比缩到 size（只支持整数倍 subsample；小图一般已是目标尺寸）
                    factor = max(1, round(frame.width() / size))
                    if factor > 1:
                        frame = frame.subsample(factor, factor)
                self.frames.append(frame)
                i += 1
        except tk.TclError:
            pass
        except Exception:  # noqa: BLE001
            self.frames = []
        if not self.frames:
            label.config(text=fallback_text, bg=BLUE, fg="white",
                         font=("TkDefaultFont", 20, "bold"))
            return
        self.label.config(image=self.frames[0])
        self._tick()

    def _tick(self):
        if not self.frames:
            return
        self.index = (self.index + 1) % len(self.frames)
        try:
            self.label.config(image=self.frames[self.index])
        except tk.TclError:
            return
        self.timer = self.label.after(100, self._tick)

    def stop(self):
        if self.timer is not None:
            try:
                self.label.after_cancel(self.timer)
            except tk.TclError:
                pass
            self.timer = None


# ---------------------------------------------------------------- 声音
def play_sound():
    try:
        system = platform.system()
        if system == "Windows":
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        elif system == "Darwin":
            subprocess.Popen(["afplay", "/System/Library/Sounds/Glass.aiff"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen(["canberra-gtk-play", "--id", "message"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001 - 没声音不影响弹框
        pass


# ---------------------------------------------------------------- 弹框
class Popup:
    """一个提醒弹框：屏幕中间正上方、置顶、半透明白卡、动图头像。"""

    WIDTH = 440
    HEIGHT = 218

    def __init__(self, root, cfg, msg, on_ack, on_close):
        self.root = root
        self.cfg = cfg
        self.msg = msg
        self.on_ack = on_ack      # (action, reply) -> None
        self.on_close = on_close  # () -> None
        self.closed = False

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-alpha", 0.96)
        except tk.TclError:
            pass
        # Windows 下用透明色实现圆角；其他系统退化为白底方卡
        if platform.system() == "Windows":
            try:
                self.win.attributes("-transparentcolor", TRANSPARENT)
                bg = TRANSPARENT
            except tk.TclError:
                bg = CARD
        else:
            bg = CARD
        self.win.configure(bg=bg)

        sw = self.win.winfo_screenwidth()
        x = (sw - self.WIDTH) // 2
        y = 28 if platform.system() == "Darwin" else 8
        self.win.geometry(f"{self.WIDTH}x{self.HEIGHT}+{x}+{y}")

        # 圆角卡片底（Canvas 画圆角矩形）
        self.canvas = tk.Canvas(self.win, width=self.WIDTH, height=self.HEIGHT,
                                bg=bg, highlightthickness=0)
        self.canvas.place(x=0, y=0)
        self._round_rect(1, 1, self.WIDTH - 1, self.HEIGHT - 1, 16,
                         fill=CARD, outline=CARD_OUTLINE)

        # 动图头像（发件人的）
        avatar_path = os.path.join(APP_DIR, cfg.get("avatar_peer", ""))
        self.avatar_label = tk.Label(self.win, bg=CARD, bd=0)
        self.avatar_label.place(x=16, y=16, width=96, height=96)
        self.anim = AnimatedGif(self.avatar_label, avatar_path, 96,
                                fallback_text=(msg.get("from_name") or "?")[:1])

        # 名字 + 时间 + ×
        tk.Label(self.win, text=msg.get("from_name", ""), bg=CARD,
                 fg=DARK, font=("TkDefaultFont", 15, "bold")).place(x=124, y=16)
        tk.Label(self.win, text="提醒", bg=CARD, fg=GRAY,
                 font=("TkDefaultFont", 12)).place(x=124, y=42)
        sent = msg.get("sent_at", "")[11:16] if msg.get("sent_at") else ""
        tk.Label(self.win, text=sent, bg=CARD, fg=GRAY,
                 font=("TkDefaultFont", 12), anchor="e").place(
                     x=self.WIDTH - 104, y=18, width=56, height=20)
        tk.Button(self.win, text="✕", bg=CARD, fg=GRAY, bd=0,
                  font=("TkDefaultFont", 13), command=self._close_no_ack).place(
                      x=self.WIDTH - 32, y=12, width=24, height=24)

        # 内容
        body = msg.get("body", "")
        tk.Label(self.win, text=body, bg=CARD, fg=DARK,
                 font=("TkDefaultFont", 14), wraplength=300,
                 justify="left", anchor="nw").place(x=124, y=66, width=300, height=56)

        # 回复行
        self.reply_entry = tk.Entry(self.win, bg=SOFT, fg=DARK,
                                    font=("TkDefaultFont", 13), relief="solid", bd=1,
                                    highlightthickness=0, insertbackground=DARK)
        self.reply_entry.place(x=16, y=128, width=238, height=34)
        self.reply_entry.insert(0, "好的，收到")
        self.reply_entry.bind("<FocusIn>", self._clear_placeholder)
        tk.Button(self.win, text="回复", bg=BLUE, fg="white", bd=0,
                  font=("TkDefaultFont", 13), activebackground=BLUE_ACTIVE,
                  command=self._reply).place(x=262, y=128, width=58, height=34)

        # 知道了 / 稍后
        tk.Button(self.win, text="知道了", bg=BLUE, fg="white", bd=0,
                  font=("TkDefaultFont", 14, "bold"), activebackground=BLUE_ACTIVE,
                  command=self._known).place(x=16, y=170, width=94, height=36)
        snooze = cfg.get("snooze_minutes", 10)
        tk.Button(self.win, text=f"稍后 {snooze} 分钟", bg=CARD, fg=DARK, bd=1,
                  relief="solid", font=("TkDefaultFont", 14),
                  command=self._later).place(x=120, y=170, width=130, height=36)

        play_sound()

    def _round_rect(self, x1, y1, x2, y2, r, **kw):
        c = self.canvas
        c.create_arc(x1, y1, x1 + 2 * r, y1 + 2 * r, start=90, extent=90, **kw)
        c.create_arc(x2 - 2 * r, y1, x2, y1 + 2 * r, start=0, extent=90, **kw)
        c.create_arc(x1, y2 - 2 * r, x1 + 2 * r, y2, start=180, extent=90, **kw)
        c.create_arc(x2 - 2 * r, y2 - 2 * r, x2, y2, start=270, extent=90, **kw)
        c.create_rectangle(x1 + r, y1, x2 - r, y2, **kw)
        c.create_rectangle(x1, y1 + r, x2, y2 - r, **kw)

    def _clear_placeholder(self, event=None):
        if self.reply_entry.get() == "好的，收到":
            self.reply_entry.delete(0, tk.END)

    def _finish(self, action, reply=""):
        if self.closed:
            return
        self.closed = True
        self.anim.stop()
        self.win.destroy()
        self.on_ack(action, reply)
        self.on_close()

    def _known(self):
        self._finish("known")

    def _later(self):
        self._finish("later")

    def _reply(self):
        text = self.reply_entry.get().strip()
        if not text or text == "好的，收到":
            text = "好的，收到"
        self._finish("reply", text)

    def _close_no_ack(self):
        if self.closed:
            return
        self.closed = True
        self.anim.stop()
        self.win.destroy()
        self.on_close()


# ---------------------------------------------------------------- 主窗口
class App:
    def __init__(self, root, cfg):
        self.root = root
        self.cfg = cfg
        self.client = RelayClient(cfg["relay_url"], cfg["my_token"])
        self.peer_key = cfg.get("peer_key", "")
        self.peer_name = cfg.get("peer_name", "对方")
        self.snooze_minutes = int(cfg.get("snooze_minutes", 10))
        self.poll_seconds = int(cfg.get("poll_seconds", 2))
        self.stop = False
        self.connected = False
        self.peer_online = False
        self.popup_queue = queue.Queue()
        self.current_popup = None
        self.sent_msgs = {}  # msg_id -> {"title","body"}（用于稍后重弹）
        self.scheduled = self._load_scheduled()
        self.next_sched_id = 1

        root.title("弹框提醒")
        root.geometry("480x660")
        root.configure(bg=LIGHT_BG)
        root.protocol("WM_DELETE_WINDOW", self._on_quit)
        self._build_ui()
        self._refresh_schedule_list()
        self._log(f"已启动，正在连接中转…（{cfg['relay_url']}）")
        threading.Thread(target=self._poll_loop, daemon=True).start()

    # ---- 界面 ----
    def _build_ui(self):
        r = self.root
        pad = 20
        # 对方
        tk.Label(r, text="对方", bg=LIGHT_BG, fg=LABEL_FG,
                 font=("TkDefaultFont", 13, "bold")).place(x=pad, y=16)
        peer_box = tk.Frame(r, bg=SOFT, highlightbackground=BORDER,
                            highlightthickness=1)
        peer_box.place(x=pad, y=38, width=440, height=40)
        self.peer_avatar = tk.Label(peer_box, bg=SOFT, bd=0)
        self.peer_avatar.place(x=8, y=4, width=32, height=32)
        AnimatedGif(self.peer_avatar,
                    os.path.join(APP_DIR, self.cfg.get("avatar_peer", "")),
                    32, fallback_text=self.peer_name[:1])
        tk.Label(peer_box, text=self.peer_name, bg=SOFT, fg=DARK,
                 font=("TkDefaultFont", 13, "bold")).place(x=46, y=10)
        self.peer_status = tk.Label(peer_box, text="● 连接中…", bg=SOFT,
                                    fg=GRAY, font=("TkDefaultFont", 13))
        self.peer_status.place(x=110, y=10)
        # 标题
        tk.Label(r, text="标题", bg=LIGHT_BG, fg=LABEL_FG,
                 font=("TkDefaultFont", 13, "bold")).place(x=pad, y=92)
        self.title_entry = tk.Entry(r, bg=FIELD_BG, fg=DARK,
                                    font=("TkDefaultFont", 13), relief="solid", bd=1,
                                    highlightbackground=BORDER, highlightthickness=0,
                                    insertbackground=DARK)
        self.title_entry.place(x=pad, y=114, width=440, height=36)
        self.title_entry.insert(0, "提醒")
        # 内容
        tk.Label(r, text="内容", bg=LIGHT_BG, fg=LABEL_FG,
                 font=("TkDefaultFont", 13, "bold")).place(x=pad, y=164)
        self.body_text = tk.Text(r, bg=FIELD_BG, fg=DARK,
                                 font=("TkDefaultFont", 13), relief="solid", bd=1,
                                 height=4, wrap="word", insertbackground=DARK)
        self.body_text.place(x=pad, y=186, width=440, height=86)
        # 发送按钮
        tk.Button(r, text="直接弹", bg=BLUE, fg="white", bd=0,
                  font=("TkDefaultFont", 14, "bold"), activebackground=BLUE_ACTIVE,
                  command=self._send_now).place(x=pad, y=288, width=214, height=42)
        tk.Button(r, text="定时弹", bg=CARD, fg=BLUE, bd=1, relief="solid",
                  highlightbackground=BLUE, font=("TkDefaultFont", 14, "bold"),
                  command=self._schedule_from_button).place(x=254, y=288, width=214, height=42)
        # 定时时间
        time_box = tk.Frame(r, bg=TINT)
        time_box.place(x=pad, y=346, width=440, height=46)
        tk.Label(time_box, text="定时时间", bg=TINT, fg=BLUE,
                 font=("TkDefaultFont", 13, "bold")).place(x=12, y=13)
        self.when_entry = tk.Entry(time_box, bg=CARD, fg=DARK,
                                   font=("TkDefaultFont", 13), relief="solid", bd=1,
                                   justify="center", insertbackground=DARK)
        self.when_entry.place(x=88, y=7, width=180, height=32)
        self.when_entry.insert(0, self._default_when())
        tk.Button(time_box, text="确认定时", bg=BLUE, fg="white", bd=0,
                  font=("TkDefaultFont", 13), activebackground=BLUE_ACTIVE,
                  command=self._schedule_from_button).place(x=280, y=7, width=148, height=32)
        # 定时列表
        tk.Label(r, text="定时列表", bg=LIGHT_BG, fg=LABEL_FG,
                 font=("TkDefaultFont", 13, "bold")).place(x=pad, y=408)
        self.sched_frame = tk.Frame(r, bg=LIGHT_BG)
        self.sched_frame.place(x=pad, y=432, width=440, height=40)
        # 记录
        tk.Label(r, text="记录", bg=LIGHT_BG, fg=LABEL_FG,
                 font=("TkDefaultFont", 13, "bold")).place(x=pad, y=482)
        self.log_text = tk.Text(r, bg=LIGHT_BG, fg=LOG_FG,
                                font=("TkDefaultFont", 13), relief="flat",
                                height=5, wrap="word", state="disabled")
        self.log_text.place(x=pad, y=506, width=440, height=96)
        # 状态栏
        self.status_label = tk.Label(r, text="● 正在连接中转…", bg=LIGHT_BG,
                                     fg=GRAY, font=("TkDefaultFont", 12), anchor="w")
        self.status_label.place(x=pad, y=626, width=440)

    def _default_when(self):
        return (datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")

    # ---- 记录 ----
    def _log(self, text):
        ts = datetime.now().strftime("%H:%M")
        self.log_text.config(state="normal")
        self.log_text.insert(tk.END, f"{ts}  {text}\n")
        self.log_text.see(tk.END)
        self.log_text.config(state="disabled")

    # ---- 发送 ----
    def _read_title_body(self):
        title = self.title_entry.get().strip() or "提醒"
        body = self.body_text.get("1.0", tk.END).strip()
        return title, body

    def _send_now(self):
        title, body = self._read_title_body()
        if not body:
            messagebox.showwarning("内容为空", "先写一句提醒对方的话。")
            return
        res = self.client.send(self.peer_key, title, body)
        if not res or not res.get("ok"):
            self._log(f"发送失败（中转连不上），请检查网络：{title}")
            return
        self.sent_msgs[res["id"]] = {"title": title, "body": body}
        if res.get("peer_online"):
            self._log(f"已发送 → {self.peer_name}")
        else:
            self._log(f"已发送 → {self.peer_name}（对方不在线，已暂存，30分钟内上线会弹）")

    # ---- 定时 ----
    def _load_scheduled(self):
        try:
            with open(SCHEDULED_PATH, "r", encoding="utf-8") as f:
                items = json.load(f)
            if isinstance(items, list):
                return items
        except Exception:  # noqa: BLE001
            pass
        return []

    def _save_scheduled(self):
        try:
            with open(SCHEDULED_PATH, "w", encoding="utf-8") as f:
                json.dump(self.scheduled, f, ensure_ascii=False, indent=1)
        except Exception:  # noqa: BLE001
            pass

    def _schedule_from_button(self):
        title, body = self._read_title_body()
        if not body:
            messagebox.showwarning("内容为空", "先写一句提醒对方的话。")
            return
        when_s = self.when_entry.get().strip()
        try:
            when = datetime.strptime(when_s, "%Y-%m-%d %H:%M")
        except ValueError:
            messagebox.showwarning("时间格式不对", "定时时间写成这样：2026-12-02 15:30")
            return
        if when <= datetime.now():
            messagebox.showwarning("时间已过", "定时时间要写未来的时间。")
            return
        item = {"id": f"s{int(time.time())}", "title": title, "body": body,
                "when": when.strftime("%Y-%m-%d %H:%M")}
        self.scheduled.append(item)
        self.scheduled.sort(key=lambda x: x["when"])
        self._save_scheduled()
        self._refresh_schedule_list()
        self._log(f"已定时 {item['when']} → {self.peer_name}")

    def _refresh_schedule_list(self):
        for w in self.sched_frame.winfo_children():
            w.destroy()
        if not self.scheduled:
            tk.Label(self.sched_frame, text="（暂无定时）", bg=LIGHT_BG, fg=GRAY,
                     font=("TkDefaultFont", 12)).place(x=0, y=8)
            return
        for i, item in enumerate(self.scheduled[:3]):
            row = tk.Frame(self.sched_frame, bg=SOFT,
                           highlightbackground=BORDER, highlightthickness=1)
            row.place(x=0, y=i * 40, width=440, height=36)
            when = item["when"][5:]  # MM-DD HH:MM
            tk.Label(row, text=when, bg=SOFT, fg=BLUE,
                     font=("TkDefaultFont", 13, "bold")).place(x=12, y=8)
            preview = (item["title"] + " " + item["body"])[:18]
            tk.Label(row, text=preview, bg=SOFT, fg=LABEL_FG,
                     font=("TkDefaultFont", 13)).place(x=118, y=8)
            tk.Button(row, text="取消", bg=CARD, fg=GRAY, bd=1, relief="solid",
                      font=("TkDefaultFont", 12),
                      command=lambda it=item: self._cancel_scheduled(it)).place(
                          x=382, y=4, width=46, height=26)
        if len(self.scheduled) > 3:
            tk.Label(self.sched_frame, text=f"还有 {len(self.scheduled) - 3} 条…",
                     bg=LIGHT_BG, fg=GRAY, font=("TkDefaultFont", 12)).place(x=0, y=122)

    def _cancel_scheduled(self, item):
        self.scheduled = [x for x in self.scheduled if x["id"] != item["id"]]
        self._save_scheduled()
        self._refresh_schedule_list()
        self._log(f"已取消定时 {item['when']}")

    def _check_scheduled(self):
        now = datetime.now()
        due = [x for x in self.scheduled
               if datetime.strptime(x["when"], "%Y-%m-%d %H:%M") <= now]
        for item in due:
            res = self.client.send(self.peer_key, item["title"], item["body"])
            if res and res.get("ok"):
                self.sent_msgs[res["id"]] = {"title": item["title"], "body": item["body"]}
                self.scheduled = [x for x in self.scheduled if x["id"] != item["id"]]
                self._save_scheduled()
                self._refresh_schedule_list()
                self._log(f"定时已发送 → {self.peer_name}（{item['when']}）")
            # 发不出去就留着，下个周期再试

    # ---- 轮询 ----
    def _poll_loop(self):
        while not self.stop:
            res = self.client.poll()
            if res is None:
                self.root.after(0, self._set_connected, False)
            else:
                self.root.after(0, self._handle_poll, res)
            time.sleep(self.poll_seconds)

    def _set_connected(self, ok):
        self.connected = ok
        if not ok:
            self.status_label.config(text="● 未连接中转服务器（重试中…）", fg=RED)
            self.peer_status.config(text="● 离线", fg=GRAY)

    def _handle_poll(self, res):
        if not res.get("ok"):
            self._set_connected(False)
            return
        self.connected = True
        for peer in res.get("peers", []):
            if peer.get("key") == self.peer_key:
                self.peer_online = bool(peer.get("online"))
                self.peer_status.config(
                    text="● 在线" if self.peer_online else "● 离线",
                    fg=GREEN if self.peer_online else GRAY)
        self.status_label.config(
            text=f"● 已连接中转服务器 · 对方{'在线' if self.peer_online else '离线'}",
            fg=GRAY)
        for msg in res.get("messages", []):
            kind = msg.get("kind")
            if kind == "notify":
                self.popup_queue.put(msg)
            elif kind == "ack":
                self._handle_ack(msg)
            elif kind == "system":
                self._log(msg.get("body", ""))
        self._check_scheduled()
        self._maybe_show_popup()

    def _handle_ack(self, msg):
        action = msg.get("action")
        who = msg.get("from_name", self.peer_name)
        if action == "known":
            self._log(f"{who}：知道了")
        elif action == "later":
            orig = self.sent_msgs.get(msg.get("msg_id", ""), {})
            if orig:
                when = datetime.now() + timedelta(minutes=self.snooze_minutes)
                item = {"id": f"s{int(time.time())}", "title": orig["title"],
                        "body": orig["body"], "when": when.strftime("%Y-%m-%d %H:%M")}
                self.scheduled.append(item)
                self.scheduled.sort(key=lambda x: x["when"])
                self._save_scheduled()
                self._refresh_schedule_list()
                self._log(f"{who}：稍后 {self.snooze_minutes} 分钟，{when.strftime('%H:%M')} 再弹一次")
            else:
                self._log(f"{who}：稍后 {self.snooze_minutes} 分钟")
        elif action == "reply":
            self._log(f"{who}：{msg.get('reply', '')}")

    # ---- 弹框队列 ----
    def _maybe_show_popup(self):
        if self.current_popup is not None:
            return
        try:
            msg = self.popup_queue.get_nowait()
        except queue.Empty:
            return
        self.current_popup = Popup(self.root, self.cfg, msg,
                                   on_ack=lambda a, r, m=msg: self._send_ack(m, a, r),
                                   on_close=self._popup_closed)

    def _popup_closed(self):
        self.current_popup = None
        self.root.after(200, self._maybe_show_popup)

    def _send_ack(self, msg, action, reply=""):
        self.client.ack(self.peer_key, msg.get("id", ""), action, reply)

    def _on_quit(self):
        self.stop = True
        self.root.destroy()


def main():
    _force_light_mode()  # macOS：先强制浅色外观，再建窗口
    cfg = load_config()
    root = tk.Tk()
    App(root, cfg)
    root.mainloop()


if __name__ == "__main__":
    main()
