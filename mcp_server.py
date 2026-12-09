#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CN Compliance MCP server.

Exposes a Chinese content compliance checker over the Model Context Protocol
(stdio transport, newline-delimited JSON-RPC 2.0). Zero third-party deps.

Tools
-----
check_chinese_content_compliance  check copy against PRC Advertising Law + platform rules
list_banned_words                 dump the word list / replacement suggestions
get_platform_rules                rules that apply on one platform, with legal basis
rewrite_copy                      rewrite only: swap offending words, no verdict
explain_violation                 why one specific word is banned or restricted
check_batch                      screen a list of drafts in one call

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
SERVER_VERSION = "0.3.0"

PLATFORMS = ["xiaohongshu", "douyin", "wechat", "toutiao", "baijiahao", "all"]
PLATFORM_ONLY = ["xiaohongshu", "douyin", "wechat", "toutiao", "baijiahao"]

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
    {
        "name": "get_platform_rules",
        "description": (
            "Return the rules that apply on ONE Chinese platform, without checking any copy. "
            "Splits them into the platform's own tightened review words (the ones that cause "
            "shadow-banning or throttling rather than fines) and the statutory rules that apply "
            "everywhere, each with its code and legal basis. Use this when the user asks what a "
            "specific platform penalises, or when you need to explain the basis of a rule before "
            "checking a draft."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "platform": {
                    "type": "string",
                    "enum": PLATFORM_ONLY,
                    "description": "The platform whose rule set you want. Defaults to xiaohongshu.",
                    "default": "xiaohongshu",
                }
            },
        },
    },
    {
        "name": "rewrite_copy",
        "description": (
            "Rewrite Chinese marketing copy into a publishable draft by swapping each offending "
            "word for a safe alternative. Same word list as the checker, but returns NO verdict "
            "and NO score — use it when the user already knows the copy has a problem and only "
            "wants the compliant version, or when you need to iterate on wording without "
            "re-litigating the risk assessment."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "The Chinese copy to rewrite. Up to 20,000 characters.",
                },
                "platform": {
                    "type": "string",
                    "enum": PLATFORM_ONLY,
                    "description": (
                        "Rewrite against this platform's word list. Defaults to xiaohongshu, "
                        "which is the strictest of the five."
                    ),
                    "default": "xiaohongshu",
                },
            },
            "required": ["text"],
        },
    },
    {
        "name": "explain_violation",
        "description": (
            "Explain one specific Chinese word or phrase: which rule bans or restricts it, the "
            "statutory or platform basis, its risk level, the safest replacement, and which "
            "platforms tighten it further. Use this for '为什么「国家级」不能用' style questions, "
            "or when you need to quote the legal basis in a reply instead of a bare verdict."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "word": {
                    "type": "string",
                    "description": "The Chinese word or phrase to explain, e.g. '国家级' or '100%有效'.",
                }
            },
            "required": ["word"],
        },
    },
    {
        "name": "check_batch",
        "description": (
            "Check a list of Chinese drafts in one call and return a verdict table plus the "
            "individual failures, so a publishing schedule can be screened in one round-trip "
            "instead of one tool call per item. Accepts up to 50 items. Use it when the user "
            "pastes several captions, titles or a whole content calendar."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "The Chinese drafts to check, up to 50 per call.",
                },
                "platform": {
                    "type": "string",
                    "enum": PLATFORMS,
                    "description": "Target platform for every item. Defaults to xiaohongshu.",
                    "default": "xiaohongshu",
                },
            },
            "required": ["items"],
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

def _fmt_batch(args: dict) -> str:
    items = args.get("items")
    if isinstance(items, str):
        items = [ln for ln in items.split("\n") if ln.strip()]
    if not isinstance(items, list) or not items:
        return "ERROR: `items` is empty — pass a list of Chinese drafts."
    if len(items) > 50:
        return "ERROR: %d items, the cap is 50 per call. Split the list." % len(items)
    platform = (args.get("platform") or "xiaohongshu").strip().lower()

    rows, blocked, risky, failed = [], [], [], []
    for i, raw in enumerate(items, 1):
        text = (raw or "").strip()
        if not text:
            rows.append("| %d | empty | — | — |" % i)
            failed.append(i)
            continue
        try:
            if platform == "all":
                res = compliance.check_multi(text)
                verdict = res.get("worst")
                score = "—"
                hits = [h for p in (res.get("platforms") or {}).values()
                        for h in (p.get("issues") or [])]
            else:
                res = compliance.check(text, platform)
                verdict = res.get("verdict")
                score = res.get("score")
                hits = res.get("issues") or []
        except ValueError as exc:
            rows.append("| %d | error | — | %s |" % (i, exc))
            failed.append(i)
            continue
        head_words, seen_w = [], set()
        for h in hits:
            w = h.get("word")
            if w and w not in seen_w:
                seen_w.add(w)
                head_words.append(w)
        head = "、".join(head_words[:4]) or "—"
        rows.append("| %d | %s | %s | %s |" % (i, ICON.get(verdict, verdict), score, head))
        if verdict == "blocked":
            blocked.append(i)
        elif verdict == "risky":
            risky.append(i)

    out = [
        "## Batch check — %d item(s) on %s" % (len(items), platform),
        "",
        "| # | verdict | score | first hits |",
        "| --- | --- | --- | --- |",
    ] + rows

    out += ["", "**Summary:** %d blocked, %d risky, %d clean." % (
        len(blocked), len(risky), len(items) - len(blocked) - len(risky) - len(failed))]
    if blocked:
        out.append("Blocked: " + ", ".join("#%d" % i for i in blocked))
    if risky:
        out.append("Risky: " + ", ".join("#%d" % i for i in risky))
    if failed:
        out.append("Skipped: " + ", ".join("#%d" % i for i in failed))
    out += [
        "",
        "_Fix the blocked ones first. Per-word reasons and rewrites: re-run "
        "`check_chinese_content_compliance` on a single item, or `rewrite_copy` for the fix._",
    ]
    return "\n".join(out)

def _fmt_platform_rules(args: dict) -> str:
    key = (args.get("platform") or "xiaohongshu").strip().lower()
    if key not in compliance.PLATFORM_NAMES:
        return "ERROR: unsupported platform %r. Choose one of: %s" % (key, ", ".join(PLATFORM_ONLY))
    name = compliance.PLATFORM_NAMES[key]
    extra = compliance.PLATFORM_EXTRA.get(key) or []

    out = ["## %s — what this platform actually penalises" % name, ""]
    out.append("### Platform review words (distribution risk, no statute behind them)")
    if extra:
        out += [
            "",
            "Flagged in review on %s even when no law is broken: %s" % (name, "、".join(extra)),
            "",
            "_These are the platform's own tightening list. A hit here usually means limited "
            "reach or a rejected post, not a fine._",
        ]
    else:
        out += ["", "No platform-specific list recorded for %s — only the statutory rules below apply." % name]

    out += [
        "",
        "### Statutory rules (apply on every platform)",
        "",
        "| code | level | rule | basis |",
        "| --- | --- | --- | --- |",
    ]
    for r in compliance.RULES:
        why = (r.get("why") or "").replace("\n", " ")
        if len(why) > 110:
            why = why[:107] + "..."
        out.append("| `%s` | %s | %s | %s |" % (r["code"], r["level"], r["name"], why))

    out += [
        "",
        'Next: pass a draft to `check_chinese_content_compliance` with platform="%s".' % key,
    ]
    return "\n".join(out)


def _fmt_rewrite(args: dict) -> str:
    text = (args.get("text") or "").strip()
    if not text:
        return "ERROR: `text` is empty — pass the Chinese copy you want rewritten."
    key = (args.get("platform") or "xiaohongshu").strip().lower()
    try:
        res = compliance.check(text, key)
    except ValueError as exc:
        return "ERROR: %s" % exc

    name = res.get("platform_name") or key
    issues = res.get("issues") or []
    if not issues:
        return (
            "## %s — nothing to change\n\n"
            "None of the banned or restricted words in this rule set appear in the copy. "
            "Returned unchanged:\n\n```text\n%s\n```" % (name, text[:1500])
        )

    out = [
        "## %s — rewritten draft" % name,
        "",
        "%d word(s) swapped. No verdict and no score here on purpose — "
        "use the checker if you need the risk assessment." % len(issues),
        "",
        "| original | replacement | rule |",
        "| --- | --- | --- |",
    ]
    for h in issues[:15]:
        out.append("| %s | %s | %s |" % (h["word"], h.get("suggest") or "—", h["rule"]))

    out += [
        "",
        "```text",
        (res.get("fixed_text") or "").strip()[:1500],
        "```",
        "",
        "_Word-level substitutions only; re-read each swapped sentence for grammar._",
    ]
    return "\n".join(out)


def _fmt_explain(args: dict) -> str:
    word = (args.get("word") or "").strip()
    if not word:
        return "ERROR: `word` is empty — pass the Chinese word you want explained."

    matches = []
    for r in compliance.RULES:
        hit = [w for w in r["words"] if word == w or word in w or w in word]
        if hit:
            matches.append((r, hit))

    extras = []
    for plat, words in compliance.PLATFORM_EXTRA.items():
        for w in words:
            if word == w or word in w or w in word:
                extras.append((compliance.PLATFORM_NAMES.get(plat, plat), w))

    if not matches and not extras:
        return (
            "No rule in this set covers %r. That does not make it safe — the list covers the "
            "patterns behind most routine violations, not every phrase. Dump the full list with "
            "`list_banned_words` before concluding anything." % word
        )

    out = ["## %s" % word, ""]
    for r, hit in matches[:3]:
        out += [
            "### %s  `%s`  (%s)" % (r["name"], r["code"], r["level"]),
            "",
            "**Basis:** %s" % (r.get("why") or "—"),
            "",
        ]
        fixes = r.get("fixes") or {}
        rows = [(w, fixes.get(w)) for w in hit[:6]]
        if any(fx for _w, fx in rows):
            out += ["| matched | write instead |", "| --- | --- |"]
            for w, fx in rows:
                out.append("| %s | %s |" % (w, fx or "—"))
            out.append("")
        else:
            out += ["Matched: " + "、".join(hit[:6]), ""]

    if extras:
        names = []
        for pname, _w in extras:
            if pname not in names:
                names.append(pname)
        out += [
            "**Also on the platform tightening lists:** " + ", ".join(names),
            "",
            "_A platform hit is usually a reach limit, not a fine._",
        ]
    return "\n".join(out)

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
    "get_platform_rules": _fmt_platform_rules,
    "rewrite_copy": _fmt_rewrite,
    "explain_violation": _fmt_explain,
    "check_batch": _fmt_batch,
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
