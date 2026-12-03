#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CN Compliance MCP server.

Exposes a Chinese content compliance checker over the Model Context Protocol
(stdio transport, newline-delimited JSON-RPC 2.0). Zero third-party deps.

Tools
-----
check_chinese_content_compliance  check copy against PRC Advertising Law + platform rules
list_banned_words                 dump the word list / replacement suggestions

Run:  python mcp_server.py
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import compliance  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "cn-compliance"
SERVER_VERSION = "0.1.0"

PLATFORMS = ["xiaohongshu", "douyin", "wechat", "toutiao", "baijiahao", "all"]

ICON = {"safe": "PASS", "risky": "RISKY", "blocked": "BLOCKED"}

TOOLS = [
    {
        "name": "check_chinese_content_compliance",
        "description": (
            "Check Chinese marketing copy, product titles, captions or livestream scripts "
            "against PRC Advertising Law (广告法) and platform review rules BEFORE publishing. "
            "Flags absolute/ superlative claims (最好, 第一, 100%有效), medical claims on ordinary "
            "food, financial return promises, banned redirect phrases, and fake endorsements. "
            "Returns a verdict (blocked/risky/safe), a 0-100 score, each offending word with the "
            "legal reason and a suggested replacement, plus a rewritten draft. "
            "Use this whenever the user is about to publish Chinese content on Xiaohongshu, "
            "Douyin, WeChat Official Accounts, Toutiao or Baijiahao and asks whether it will "
            "get limited, flagged, or fined."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "The Chinese copy to check. Up to 20,000 characters.",
                },
                "platform": {
                    "type": "string",
                    "enum": PLATFORMS,
                    "description": (
                        "Target platform. 'all' checks every platform at once and reports the "
                        "worst verdict. Defaults to xiaohongshu."
                    ),
                    "default": "xiaohongshu",
                },
            },
            "required": ["text"],
        },
    },
    {
        "name": "list_banned_words",
        "description": (
            "List the banned/restricted Chinese words this checker knows about, grouped by rule, "
            "with the reason and a safe replacement for each. Useful when the user asks "
            "'which words can I not use in Chinese ads' or wants to pre-screen their own vocabulary."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "rule": {
                    "type": "string",
                    "description": (
                        "Optional substring filter on the rule name, e.g. '广告法' or '医疗'. "
                        "Omit to get every rule."
                    ),
                }
            },
        },
    },
]

# ----------------------------------------------------------------- formatting

def _fmt_single(res: dict) -> str:
    name = res.get("platform_name") or res.get("platform")
    out = [
        "## %s — %s (score %s/100)" % (name, ICON.get(res.get("verdict"), "?"), res.get("score")),
        "",
        "**%s**" % res.get("summary", ""),
    ]

    issues = res.get("issues") or []
    if issues:
        out += [
            "",
            "| word | level | rule | replace with |",
            "| --- | --- | --- | --- |",
        ]
        for h in issues[:15]:
            out.append(
                "| %s | %s | %s | %s |"
                % (h["word"], h["level"], h["rule"], h.get("suggest") or "—")
            )
        out += ["", "### Why these are a problem"]
        for h in issues[:8]:
            out.append("- **%s** — %s" % (h["word"], h.get("why", "")))
            ctx = (h.get("context") or "").strip()
            if ctx:
                out.append("  - in context: …%s…" % ctx)
            if h.get("suggest"):
                out.append("  - replace with: **%s**" % h["suggest"])

    fixed = (res.get("fixed_text") or "").strip()
    if fixed:
        out += [
            "",
            "### Rewritten draft (auto-replaced)",
            "",
            "```text",
            fixed[:1500],
            "```",
            "",
            "_Word-level substitutions only. Re-read each swapped sentence — "
            "grammar may need a pass before this is publishable._",
        ]

    out.append("")
    out.append("_top_fix: %s_" % res.get("top_fix", ""))
    return "\n".join(out)


def _fmt_multi(res: dict) -> str:
    plats = res.get("platforms") or {}
    out = [
        "## Multi-platform check — worst verdict: **%s**" % res.get("worst", "?"),
        "",
        "| platform | verdict | score | hard errors | warnings |",
        "| --- | --- | --- | --- | --- |",
    ]
    for key, r in plats.items():
        if not r.get("ok"):
            out.append("| %s | error | — | — | — |" % key)
            continue
        c = r.get("counts") or {}
        out.append(
            "| %s | %s | %s | %s | %s |"
            % (r.get("platform_name", key), ICON.get(r.get("verdict"), "?"),
               r.get("score"), c.get("error", 0), c.get("warn", 0))
        )

    blocked = res.get("blocked_on") or []
    risky = res.get("risky_on") or []
    if blocked:
        out += ["", "Blocked on: " + ", ".join(blocked)]
    if risky:
        out += ["", "Risky on: " + ", ".join(risky)]

    # show the strictest platform in detail
    strict = blocked[0] if blocked else (risky[0] if risky else None)
    if strict and plats.get(strict, {}).get("ok"):
        out += ["", "---", "", "### Strictest platform in detail: %s" % strict, ""]
        out.append(_fmt_single(plats[strict]))
    return "\n".join(out)


def _fmt_rules(rule_filter: str = "") -> str:
    f = (rule_filter or "").strip()
    rows = [r for r in compliance.RULES if not f or f in r["name"] or f in r["code"]]
    if not rows:
        return "No rule matched %r. Available: %s" % (
            f, " / ".join(r["name"] for r in compliance.RULES)
        )
    out = ["## Banned words (%d rules)" % len(rows)]
    for r in rows:
        out += [
            "",
            "### %s  `%s`  (%s)" % (r["name"], r["code"], r["level"]),
            r.get("why", ""),
            "",
            "Words: " + "、".join(r["words"]),
        ]
        fixes = r.get("fixes") or {}
        if fixes:
            pairs = ["%s → %s" % (k, v) for k, v in list(fixes.items())[:12]]
            out.append("")
            out.append("Safer alternatives: " + "; ".join(pairs))
    return "\n".join(out)


# ----------------------------------------------------------------- tool calls

def _call_check(args: dict) -> str:
    text = (args.get("text") or "").strip()
    if not text:
        return "ERROR: `text` is empty — pass the Chinese copy you want checked."
    platform = (args.get("platform") or "xiaohongshu").strip().lower()
    try:
        if platform == "all":
            return _fmt_multi(compliance.check_multi(text))
        return _fmt_single(compliance.check(text, platform))
    except ValueError as exc:
        return "ERROR: %s" % exc


def _call_rules(args: dict) -> str:
    return _fmt_rules(args.get("rule") or "")


HANDLERS = {
    "check_chinese_content_compliance": _call_check,
    "list_banned_words": _call_rules,
}


# ----------------------------------------------------------------- transport

def _log(msg: str) -> None:
    print("[cn-compliance] %s" % msg, file=sys.stderr, flush=True)


def _send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _result(msg_id, payload: dict) -> None:
    _send({"jsonrpc": "2.0", "id": msg_id, "result": payload})


def _error(msg_id, code: int, message: str) -> None:
    _send({"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}})


def handle(req: dict) -> None:
    method = req.get("method") or ""
    msg_id = req.get("id")
    is_notification = "id" not in req

    if method == "initialize":
        _result(msg_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })
        return

    if method in ("notifications/initialized", "initialized"):
        return

    if method == "ping":
        if not is_notification:
            _result(msg_id, {})
        return

    if method == "tools/list":
        _result(msg_id, {"tools": TOOLS})
        return

    if method == "tools/call":
        params = req.get("params") or {}
        name = params.get("name") or ""
        args = params.get("arguments") or {}
        fn = HANDLERS.get(name)
        if not fn:
            _result(msg_id, {
                "content": [{"type": "text", "text": "Unknown tool: %s" % name}],
                "isError": True,
            })
            return
        try:
            text = fn(args)
            _result(msg_id, {"content": [{"type": "text", "text": text}]})
        except Exception as exc:  # noqa: BLE001
            _log("tool failed: %r" % exc)
            _result(msg_id, {
                "content": [{"type": "text", "text": "Tool raised: %s" % exc}],
                "isError": True,
            })
        return

    if not is_notification:
        _error(msg_id, -32601, "Method not found: %s" % method)


def main() -> int:
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # pragma: no cover
        pass
    _log("started, %d rules, %d tools" % (len(compliance.RULES), len(TOOLS)))
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            _log("bad json, skipped")
            continue
        try:
            handle(req)
        except Exception as exc:  # noqa: BLE001
            _log("handler crashed: %r" % exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
