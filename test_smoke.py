# -*- coding: utf-8 -*-
"""Smoke test: speak MCP over stdio to mcp_server.py and print what comes back."""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

MSGS = [
    {"jsonrpc": "2.0", "id": 1, "method": "initialize",
     "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "smoke", "version": "0.0.1"}}},
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
     "params": {"name": "check_chinese_content_compliance",
                "arguments": {
                    "text": "这款面膜是全网最好的，拥有国家级认证，100%有效，三天彻底解决痘痘，无效退款！加微信 abc123 领取试用装。",
                    "platform": "xiaohongshu"}}},
    {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
     "params": {"name": "check_chinese_content_compliance",
                "arguments": {
                    "text": "这是一款日常保湿面膜，适合干性皮肤，连续使用四周后多数人反馈肤感更柔软。",
                    "platform": "all"}}},
    {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
     "params": {"name": "list_banned_words", "arguments": {"rule": "广告法"}}},
]

payload = "\n".join(json.dumps(m, ensure_ascii=False) for m in MSGS) + "\n"

proc = subprocess.run(
    [sys.executable, os.path.join(HERE, "mcp_server.py")],
    input=payload, capture_output=True, text=True, encoding="utf-8", timeout=60,
)

print("=== STDERR ===")
print((proc.stderr or "").strip()[-400:])

print("\n=== RESPONSES ===")
for line in (proc.stdout or "").splitlines():
    line = line.strip()
    if not line:
        continue
    try:
        d = json.loads(line)
    except json.JSONDecodeError:
        print("BAD LINE:", line[:120])
        continue
    rid = d.get("id")
    if rid == 1:
        print("[1] initialize ->", json.dumps(d.get("result"), ensure_ascii=False)[:220])
    elif rid == 2:
        tools = (d.get("result") or {}).get("tools") or []
        print("[2] tools/list ->", [t["name"] for t in tools])
    else:
        txt = ((d.get("result") or {}).get("content") or [{}])[0].get("text", "")
        print("\n[%s] tool result:" % rid)
        print(txt[:1400])
