#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成中转配置 relay_config.json（只在没有时生成，已有则直接显示现有口令）。
在 ECS 上跑一次，拿到两个口令，分别填进两边客户端的 config.json。
用法：python3 setup_relay.py
"""
import json
import os
import secrets

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "relay_config.json")


def main():
    if os.path.exists(CONFIG):
        with open(CONFIG, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        print("relay_config.json 已存在，口令如下（直接用，不用重建）：")
    else:
        cfg = {
            "port": 8901,
            "offline_ttl_seconds": 1800,
            "online_window_seconds": 30,
            "users": {
                "jason": {"name": "Jason", "token": secrets.token_hex(12)},
                "lou": {"name": "Dr.Lou", "token": secrets.token_hex(12)},
            },
        }
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
        print("已生成 relay_config.json，口令如下：")
    for key, user in cfg["users"].items():
        print(f"  {user['name']}（{key}）：{user['token']}")
    print("把这两个口令分别填进两边客户端 config.json 的 my_token 里。")


if __name__ == "__main__":
    main()
