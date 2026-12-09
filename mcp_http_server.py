#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Remote MCP endpoint over Streamable HTTP, with a paid tier.

Wraps the stdio implementation (mcp_server.py) so the same tools are reachable
at https://buxianliu.com/mcp-http without installing anything.

Access model
------------
* Anonymous  -> free tier, FREE_DAILY calls per day per IP (default 10)
* API key    -> a plan from keys.json, monthly call quota
Design notes: quota is counted only on tools/call (tools/list and initialize
stay free, otherwise clients cannot even connect once a quota is gone). Usage
is stored on disk and survives restarts.

Routes
------
GET  /mcp-http/health              liveness
GET  /mcp-http/pricing             human-readable price list
GET  /mcp-http/quota               remaining quota for the presented key/IP
POST /mcp-http                     JSON-RPC (MCP)
POST /mcp-http/admin/keys          create a key   (X-Admin-Token)
POST /mcp-http/admin/revoke        revoke a key   (X-Admin-Token)

Run: python3 mcp_http_server.py 8011
"""
from __future__ import annotations

import json
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import mcp_server as core  # noqa: E402
import mcp_pay as paymod  # noqa: E402

DEFAULT_PROTOCOL = "2025-06-18"
MAX_BODY = 2 * 1024 * 1024
DATA_DIR = os.environ.get("MCP_DATA_DIR") or os.path.join(HERE, "data")
KEYS_FILE = os.environ.get("MCP_KEYS_FILE") or os.path.join(DATA_DIR, "keys.json")
USAGE_FILE = os.environ.get("MCP_USAGE_FILE") or os.path.join(DATA_DIR, "usage.json")
ADMIN_TOKEN = os.environ.get("MCP_ADMIN_TOKEN", "").strip()

FREE_DAILY = int(os.environ.get("MCP_FREE_DAILY", "10"))
PRICING_URL = "https://buxianliu.com/mcp-http/pricing"
AFDIAN_URL = "https://afdian.com/a/buxianliu"

PLANS = {
    "starter": {"label": "Starter", "price": 39, "quota": 500,
                "blurb": "一个人写号：每周十来篇稿子，够用"},
    "pro": {"label": "Pro", "price": 129, "quota": 3000,
            "blurb": "矩阵号 / 工作室：每条稿子都过一遍"},
}

_lock = threading.Lock()


# ---------------------------------------------------------------- storage
def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def load_keys():
    raw = _read_json(KEYS_FILE, {"keys": {}})
    if isinstance(raw, list):  # tolerate a bare list
        raw = {"keys": {r["key"]: r for r in raw if r.get("key")}}
    raw.setdefault("keys", {})
    return raw


def save_keys(db):
    _write_json(KEYS_FILE, db)


def new_key(plan, email, note="", quota=None):
    """签发一把 key。调用方负责加锁。"""
    key = "ccm_" + secrets.token_urlsafe(24)
    db = load_keys()
    db["keys"][key] = {
        "plan": plan,
        "email": email,
        "note": note,
        "quota": int(quota or PLANS.get(plan, {}).get("quota", 0)),
        "active": True,
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "month": month_key(),
    }
    save_keys(db)
    return key, db


def issue_key(plan, email, note="paid order"):
    with _lock:
        key, _db = new_key(plan, email, note=note)
    return key


def month_key(ts=None):
    t = time.gmtime(ts)
    return "%04d-%02d" % (t.tm_year, t.tm_mon)


def day_key(ts=None):
    t = time.gmtime(ts)
    return "%04d-%02d-%02d" % (t.tm_year, t.tm_mon, t.tm_mday)


def load_usage():
    raw = _read_json(USAGE_FILE, {})
    raw.setdefault("free", {})
    raw.setdefault("keys", {})
    return raw


def save_usage(u):
    _write_json(USAGE_FILE, u)


# ---------------------------------------------------------------- auth
def presented_key(headers, path):
    auth = headers.get("Authorization") or headers.get("X-API-Key") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    if auth and not auth.lower().startswith("bearer"):
        return auth.strip()
    if "?" in path:
        from urllib.parse import parse_qs
        qs = parse_qs(path.split("?", 1)[1])
        for name in ("key", "api_key", "apiKey"):
            if qs.get(name):
                return qs[name][0].strip()
    return ""


def resolve_tier(headers, path):
    """Return (tier, limit, used, label) for this request."""
    key = presented_key(headers, path)
    usage = load_usage()
    if key:
        db = load_keys()
        rec = db["keys"].get(key)
        if rec and rec.get("active", True):
            plan = rec.get("plan", "starter")
            limit = int(rec.get("quota") or PLANS.get(plan, {}).get("quota", 0))
            used = int(usage["keys"].get(key, {}).get(month_key(), 0))
            return ("key", limit, used, "%s key (%s)" % (rec.get("email", ""), plan))
        # unknown key still falls back to free, but flagged
        return ("unknown-key", FREE_DAILY, _free_used(usage, client_ip(headers)), "unknown key")
    return ("free", FREE_DAILY, _free_used(usage, client_ip(headers)), "free tier")


def client_ip(headers):
    fwd = headers.get("X-Forwarded-For") or ""
    if fwd:
        return fwd.split(",")[0].strip()
    return headers.get("X-Real-IP") or "local"


def _free_used(usage, ip):
    return int(usage["free"].get(day_key(), {}).get(ip, 0))


def charge(headers, path):
    """Consume one call. Returns (allowed, tier, limit, used, label, message)."""
    key = presented_key(headers, path)
    usage = load_usage()
    with _lock:
        if key and key not in load_keys()["keys"]:
            # a key was presented but it is not ours: fail loudly rather than
            # silently handing the caller the 10/day free quota
            return (False, "unknown-key", 0, 0, "unknown-key",
                    "Invalid API key. Verify the value, or get one at %s" % PRICING_URL)
        if key and key in load_keys()["keys"]:
            db = load_keys()
            rec = db["keys"][key]
            if not rec.get("active", True):
                return (False, "revoked", 0, 0, "revoked", "This API key has been revoked.")
            plan = rec.get("plan", "starter")
            limit = int(rec.get("quota") or PLANS.get(plan, {}).get("quota", 0))
            mk = month_key()
            bucket = usage["keys"].setdefault(key, {})
            used = int(bucket.get(mk, 0))
            if limit and used >= limit:
                return (False, plan, limit, used, "key",
                        "Monthly quota reached (%d calls). Upgrade: %s" % (limit, PRICING_URL))
            bucket[mk] = used + 1
            save_usage(usage)
            return (True, plan, limit, used + 1, "key", "")

        ip = client_ip(headers)
        dk = day_key()
        day = usage["free"].setdefault(dk, {})
        used = int(day.get(ip, 0))
        if used >= FREE_DAILY:
            return (False, "free", FREE_DAILY, used, "free",
                    "Free tier is %d tool calls per day. A key lifts that: %s" % (FREE_DAILY, PRICING_URL))
        day[ip] = used + 1
        # keep the file from growing forever: drop buckets older than 7 days
        for old in [k for k in usage["free"] if k < day_key(time.time() - 7 * 86400)]:
            usage["free"].pop(old, None)
        save_usage(usage)
        return (True, "free", FREE_DAILY, used + 1, "free", "")


# ---------------------------------------------------------------- json-rpc
def rpc(req: dict, headers=None, path=""):
    method = req.get("method") or ""
    has_id = "id" in req
    mid = req.get("id")

    def ok(payload):
        return {"jsonrpc": "2.0", "id": mid, "result": payload}

    def err(code, message, data=None):
        e = {"code": code, "message": message}
        if data is not None:
            e["data"] = data
        return {"jsonrpc": "2.0", "id": mid, "error": e}

    if method == "initialize":
        params = req.get("params") or {}
        version = params.get("protocolVersion") or DEFAULT_PROTOCOL
        return ok({
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": core.SERVER_NAME, "version": core.SERVER_VERSION},
        })

    if method in ("notifications/initialized", "initialized", "notifications/cancelled"):
        return None

    if method == "ping":
        return ok({}) if has_id else None

    if method == "tools/list":
        return ok({"tools": core.TOOLS})

    if method == "tools/call":
        params = req.get("params") or {}
        name = params.get("name") or ""
        args = params.get("arguments") or {}
        handler = core.HANDLERS.get(name)
        if not handler:
            return err(-32602, "Unknown tool: %s" % name)
        allowed, tier, limit, used, label, message = charge(headers or {}, path)
        if not allowed:
            return err(-32000, message, {"tier": tier, "limit": limit, "used": used,
                                         "upgrade": PRICING_URL})
        try:
            text = handler(args)
        except Exception as exc:  # noqa: BLE001
            return err(-32603, "Tool failed: %r" % exc)
        return ok({
            "content": [{"type": "text", "text": text}],
            "isError": text.startswith("ERROR:"),
            "_meta": {"tier": tier, "used": used, "limit": limit, "label": label},
        })

    if method == "resources/list":
        return ok({"resources": []})

    if method == "prompts/list":
        return ok({"prompts": []})

    return err(-32601, "Method not found: %s" % method)


# ---------------------------------------------------------------- pricing page
def pricing_html():
    rows = "".join(
        '<tr><td><b>%s</b><div class="blurb">%s</div></td>'
        '<td class="num">¥%d<span>/月</span></td>'
        '<td class="num">%s 次<span>/月</span></td>'
        '<td class="num"><a class="btn" style="padding:7px 14px;font-size:14px" href="/mcp-http/buy?plan=%s">开通</a></td></tr>'
        % (p["label"], p["blurb"], p["price"], format(p["quota"], ","), name)
        for name, p in PLANS.items()
    )
    page = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>cn-compliance-mcp — pricing</title>
<style>
body{margin:0;background:#0d1117;color:#e6edf3;font:16px/1.6 -apple-system,Segoe UI,Helvetica,Arial}
.wrap{max-width:760px;margin:0 auto;padding:48px 20px}
h1{font-size:30px;margin:0 0 8px}
p.lead{color:#9da7b3;margin:0 0 28px}
table{width:100%;border-collapse:collapse;margin:24px 0}
th,td{padding:14px 10px;border-bottom:1px solid #21262d;text-align:left;vertical-align:top}
th{color:#9da7b3;font-weight:600;font-size:13px;text-transform:uppercase;letter-spacing:.04em}
.num{text-align:right;white-space:nowrap}
.num span{color:#9da7b3;font-size:13px}
.blurb{color:#9da7b3;font-size:14px;margin-top:2px}
.free{background:#11161d;border:1px solid #21262d;border-radius:10px;padding:16px 18px;margin:18px 0}
a.btn{display:inline-block;background:#238636;color:#fff;padding:11px 20px;border-radius:8px;
text-decoration:none;font-weight:600;margin:8px 12px 8px 0}
code{background:#161b22;padding:2px 6px;border-radius:5px;font-size:14px}
pre{background:#161b22;padding:14px;border-radius:8px;overflow:auto;font-size:13px}
h2{margin-top:36px;font-size:20px}
ul{color:#c9d1d9}
</style></head><body><div class="wrap">
<h1>cn-compliance-mcp · 价格</h1>
<p class="lead">唯一一个把中英文案拿去对照《广告法》和小红书 / 抖音 / 公众号审核规则的 MCP server。
先免费用，用顺手了再按量买 key。</p>

<div class="free">
<b>免费档：不用 key 也能用。</b><br>
每个 IP 每天 @@FREE@@ 次工具调用，不注册、不绑卡，额度 UTC 零点重置。
</div>

<table>
<tr><th>套餐</th><th class="num">价格</th><th class="num">调用量</th><th class="num">下单</th></tr>
@@ROWS@@
</table>

<p style="color:#9da7b3;font-size:14px"><b>微信扫码付款，付完当场出 key</b>，页面直接显示，不用等邮件。要支付宝付款就先邮件联系。</p>

<h2>怎么用 key</h2>
<p>把 key 放在请求头里，端点没变。</p>
<pre>POST https://buxianliu.com/mcp-http
Authorization: Bearer ccm_xxxxxxxxxxxxxxxx
Content-Type: application/json</pre>
<p>或者直接拼在端点后面：<code>https://buxianliu.com/mcp-http?key=ccm_...</code></p>

<h2>查额度</h2>
<pre>curl -H "Authorization: Bearer ccm_xxx" https://buxianliu.com/mcp-http/quota</pre>

<h2>说明</h2>
<ul>
<li>key 按月卖，<b>不自动续费</b>。这个月用完，不会偷偷扣钱，你要再买才续。</li>
<li>只有 <code>tools/call</code> 计额度；<code>initialize</code>、<code>tools/list</code> 和查额度都不计。</li>
<li>两档工具完全一样，付费买的是次数，不是功能。</li>
<li>付款页面会直接给你 key，请当场存好；找不到就邮件 <code>hello@buxianliu.com</code> 附订单号。</li>
<li>境外用户付不了支付宝，可以先邮件联系，走 PayPal。</li>
</ul>
<p style="color:#6b7684;font-size:13px;margin-top:32px">cn-compliance-mcp · @@VER@@</p>
</div></body></html>"""
    return (page.replace("@@FREE@@", str(FREE_DAILY))
                .replace("@@ROWS@@", rows)
                .replace("@@VER@@", core.SERVER_VERSION))


# ---------------------------------------------------------------- buy pages
BUY_HEAD = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>开通 cn-compliance-mcp</title>
<style>
body{margin:0;background:#0d1117;color:#e6edf3;font:16px/1.7 -apple-system,Segoe UI,Helvetica,Arial}
.wrap{max-width:680px;margin:0 auto;padding:40px 20px}
h1{font-size:26px;margin:0 0 6px}
p.lead{color:#9da7b3;margin:0 0 24px}
.card{background:#11161d;border:1px solid #21262d;border-radius:10px;padding:18px;margin:14px 0}
a.btn,button.btn{display:inline-block;background:#238636;color:#fff;padding:11px 20px;border-radius:8px;
text-decoration:none;font-weight:600;border:0;font-size:16px;cursor:pointer}
input[type=email]{background:#0d1117;border:1px solid #30363d;color:#e6edf3;border-radius:8px;
padding:10px 12px;width:100%;font-size:15px;box-sizing:border-box}
code{background:#161b22;padding:2px 6px;border-radius:5px;font-size:14px;word-break:break-all}
.big{font-size:19px;padding:14px;background:#161b22;border-radius:8px;word-break:break-all;display:block}
.dim{color:#9da7b3;font-size:14px}
</style></head><body><div class="wrap">
"""


def buy_page(plan_name="", order=None, error=""):
    p = PLANS.get(plan_name) or {}
    if order:
        qr = order.get("qr") or ""
        body = ('<h1>扫码付款 ¥%s</h1>'
                '<p class="lead">%s 月卡 · %s 次调用 · 订单号 <code>%s</code></p>'
                '<div class="card" style="text-align:center">'
                '%s'
                '<p class="dim">用支付宝或微信扫上面的二维码，付完这个页面会自动出 key。</p>'
                '%s</div>'
                '<p id="wait" class="dim">等待付款…</p>'
                '<p id="done" style="display:none"></p>'
                '<script>'
                'var oid=%s;'
                'function poll(){fetch("/mcp-http/pay-status?order_id="+oid)'
                '.then(function(r){return r.json()}).then(function(d){'
                'if(d.status==="paid"&&d.key){document.getElementById("wait").style.display="none";'
                'var e=document.getElementById("done");e.style.display="block";'
                'e.innerHTML="<h2>付款成功，你的 key</h2><span class=\\"big\\">"+d.key+"</span>'
                '<p>把它放到请求头：<code>Authorization: Bearer "+d.key+"</code></p>'
                '<p class=\\"dim\\">已扣满额度的月份自行再买；这个 key 同月内可反复用。</p>";}'
                'else{setTimeout(poll,2500)}}).catch(function(){setTimeout(poll,4000)})}'
                'poll();</script>'
                % (order.get("amount"), PLANS.get(order.get("plan"), {}).get("label", ""),
                   format(int(PLANS.get(order.get("plan"), {}).get("quota", 0)), ","),
                   order.get("order_id"),
                   ('<img src="%s" alt="收款二维码" style="width:240px;height:240px">' % qr) if qr else "",
                   ('<p><a class="btn" href="%s">打开手机支付页</a></p>' % order.get("pay_url")) if order.get("pay_url") else "",
                   json.dumps(order.get("order_id"))))
        return BUY_HEAD + body + '<p class="dim"><a href="/mcp-http/pricing" style="color:#58a6ff">回价格页</a></p></div></body></html>'

    if not p:
        cards = "".join(
            '<div class="card"><b>%s</b>　<span class="dim">¥%d / 月 · %s 次</span>'
            '<p class="dim">%s</p>'
            '<a class="btn" href="/mcp-http/buy?plan=%s">选这个</a></div>'
            % (v["label"], v["price"], format(v["quota"], ","), v["blurb"], k)
            for k, v in PLANS.items()
        )
        return (BUY_HEAD + '<h1>开通</h1><p class="lead">选一个套餐，付款成功当场给 key。</p>'
                + cards + '<p class="dim"><a href="/mcp-http/pricing" style="color:#58a6ff">看完整价格与说明</a></p>'
                + '</div></body></html>')

    body = ('<h1>开通 %s</h1><p class="lead">¥%d / 月 · %s 次工具调用 · 不自动续费</p>'
            '%s'
            '<div class="card"><form method="post" action="/mcp-http/buy">'
            '<input type="hidden" name="plan" value="%s">'
            '<label class="dim">收款后 key 显示在页面上，留个邮箱方便你对账</label>'
            '<p><input type="email" name="email" placeholder="you@example.com" required></p>'
            '<p><button class="btn" type="submit">去付款</button></p>'
            '</form></div>'
            '<p class="dim">支付宝 / 微信扫码。付完不跳转也没关系，回这个页面刷新就能看到 key。</p>'
            '</div></body></html>') % (
        p["label"], p["price"], format(p["quota"], ","),
        ('<p style="color:#f85149">%s</p>' % error) if error else "",
        plan_name)
    return BUY_HEAD + body


def pay_return_page(order_id=""):
    o = paymod.get_order(order_id or "")
    if not o:
        return BUY_HEAD + ('<h1>订单不存在</h1><p class="lead">回价格页重新下单。</p>'
                           '<p><a class="btn" href="/mcp-http/pricing">回价格页</a></p></div></body></html>')
    if o.get("status") == "paid" and o.get("key"):
        return BUY_HEAD + ('<h1>付款成功</h1><p class="lead">%s 月卡 · 订单 %s</p>'
                           '<div class="card">你的 key：<span class="big">%s</span>'
                           '<p>请求头：<code>Authorization: Bearer %s</code></p>'
                           '<p class="dim">请把这串 key 存好，页面关掉不会补发。</p></div>'
                           '<p><a class="btn" href="/mcp-http/pricing">再买一个月</a></p></div></body></html>'
                           % (PLANS.get(o.get("plan"), {}).get("label", ""), o.get("order_id"),
                              o.get("key"), o.get("key")))
    return BUY_HEAD + ('<h1>还没收到付款</h1><p class="lead">订单 %s，状态 %s。</p>'
                       '<p class="dim">付款完成后刷新本页，key 会出现在这里；也可以直接看下单页。</p>'
                       '<p><a class="btn" href="/mcp-http/pay-return?order_id=%s">刷新</a></p></div></body></html>'
                       % (o.get("order_id"), o.get("status", "pending"), o.get("order_id")))



class Handler(BaseHTTPRequestHandler):
    server_version = "cn-compliance-mcp/%s" % core.SERVER_VERSION
    protocol_version = "HTTP/1.1"

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers",
                         "Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version, Authorization, X-API-Key, X-Admin-Token")
        self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id")

    def _raw(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj, extra=None):
        self._raw(code, json.dumps(obj, ensure_ascii=False), extra=extra)

    def _empty(self, code):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self._cors()
        self.end_headers()

    def do_OPTIONS(self):
        self._empty(204)

    def do_GET(self):
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path in ("/mcp-http/health", "/health"):
            self._json(200, {"ok": True, "server": core.SERVER_NAME,
                             "version": core.SERVER_VERSION,
                             "free_daily": FREE_DAILY, "paid_plans": list(PLANS)})
            return
        if path in ("/mcp-http/pricing", "/pricing"):
            self._raw(200, pricing_html(), ctype="text/html; charset=utf-8")
            return
        if path in ("/mcp-http/quota", "/quota"):
            tier, limit, used, label = resolve_tier(self.headers, self.path)
            self._json(200, {"tier": tier, "label": label, "limit": limit,
                             "used": used, "remaining": max(limit - used, 0)})
            return
        if path in ("/mcp-http/buy", "/buy"):
            qs = parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
            plan = (qs.get("plan") or [""])[0]
            self._raw(200, buy_page(plan), ctype="text/html; charset=utf-8")
            return
        if path in ("/mcp-http/pay-return", "/pay-return"):
            qs = parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
            oid = (qs.get("order_id") or [""])[0]
            self._raw(200, pay_return_page(oid), ctype="text/html; charset=utf-8")
            return
        if path in ("/mcp-http/pay-status", "/pay-status"):
            qs = parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
            o = paymod.get_order((qs.get("order_id") or [""])[0])
            if not o:
                self._json(404, {"status": "unknown"})
                return
            self._json(200, {"status": o.get("status"), "key": o.get("key", ""),
                             "plan": o.get("plan"), "amount": o.get("amount")})
            return
        if path in ("/mcp-http", "/"):
            self._json(405, {"error": "Use POST for JSON-RPC. SSE stream is not offered."})
            return
        self._json(404, {"error": "Not found"})

    def _admin_ok(self):
        tok = self.headers.get("X-Admin-Token") or ""
        if not ADMIN_TOKEN:
            self._json(503, {"error": "Admin is not configured (MCP_ADMIN_TOKEN unset)."})
            return False
        if not secrets.compare_digest(tok, ADMIN_TOKEN):
            self._json(403, {"error": "Bad admin token."})
            return False
        return True

    def do_POST(self):
        path = self.path.split("?", 1)[0].rstrip("/")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            self._json(400, {"jsonrpc": "2.0", "id": None,
                             "error": {"code": -32600, "message": "Empty or oversized body"}})
            return

        raw = self.rfile.read(length)
        ctype = (self.headers.get("Content-Type") or "").lower()

        # ---- 支付回调：虎皮椒用 form 提交，验签通过才落单发 key
        if path in ("/mcp-http/pay-notify", "/pay-notify"):
            form = {k: v[0] for k, v in parse_qs(raw.decode("utf-8", "replace")).items()}
            ok, oid = paymod.verify_notify(form)
            if not ok:
                sys.stderr.write("[pay] bad signature for %s\n" % oid)
                self._raw(400, "fail", ctype="text/plain; charset=utf-8")
                return
            issued, o = paymod.mark_paid(oid, issue_key)
            if not issued:
                self._raw(404, "unknown order", ctype="text/plain; charset=utf-8")
                return
            sys.stderr.write("[pay] order %s paid -> %s\n" % (oid, o.get("plan")))
            self._raw(200, "success", ctype="text/plain; charset=utf-8")
            return

        # ---- 下单：浏览器表单（urlencoded）或 JSON 都收
        if path in ("/mcp-http/buy", "/buy"):
            if "application/json" in ctype:
                try:
                    data = json.loads(raw.decode("utf-8"))
                except Exception:
                    data = {}
            else:
                data = {k: v[0] for k, v in parse_qs(raw.decode("utf-8", "replace")).items()}
            plan = str(data.get("plan") or "")
            email = str(data.get("email") or "").strip()
            if plan not in PLANS:
                self._raw(200, buy_page("", error="请选一个套餐"), ctype="text/html; charset=utf-8")
                return
            if not paymod.is_live():
                self._raw(200, buy_page(plan, error="在线支付通道还没开通，先邮件 hello@buxianliu.com 拿 key"),
                          ctype="text/html; charset=utf-8")
                return
            p = PLANS[plan]
            try:
                order = paymod.create_order(plan, email, "%.2f" % p["price"],
                                            "cn-compliance-mcp %s 月卡" % p["label"])
            except Exception as exc:  # noqa: BLE001
                sys.stderr.write("[pay] create failed: %r\n" % exc)
                self._raw(200, buy_page(plan, error="下单失败，稍后再试或邮件联系"),
                          ctype="text/html; charset=utf-8")
                return
            self._raw(200, buy_page(plan, order=order), ctype="text/html; charset=utf-8")
            return

        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            self._json(400, {"jsonrpc": "2.0", "id": None,
                             "error": {"code": -32700, "message": "Parse error"}})
            return

        if path in ("/mcp-http/admin/keys", "/admin/keys"):
            if not self._admin_ok():
                return
            if not isinstance(payload, dict):
                self._json(400, {"error": "Body must be a JSON object."})
                return
            plan = str(payload.get("plan") or "starter")
            if plan not in PLANS:
                self._json(400, {"error": "Unknown plan: %s" % plan})
                return
            key = new_key(plan, str(payload.get("email") or ""),
                          note=str(payload.get("note") or ""),
                          quota=payload.get("quota"))[0]
            db = load_keys()
            self._json(200, {"key": key, "plan": plan,
                             "quota": db["keys"][key]["quota"], "pricing": PRICING_URL})
            return

        if path in ("/mcp-http/admin/revoke", "/admin/revoke"):
            if not self._admin_ok():
                return
            key = str((payload or {}).get("key") or "")
            with _lock:
                db = load_keys()
                if key not in db["keys"]:
                    self._json(404, {"error": "No such key."})
                    return
                db["keys"][key]["active"] = False
                save_keys(db)
            self._json(200, {"key": key, "active": False})
            return

        if isinstance(payload, list):
            out = []
            for item in payload:
                if isinstance(item, dict):
                    res = rpc(item, self.headers, self.path)
                    if res is not None:
                        out.append(res)
            if not out:
                self._empty(202)
                return
            self._json(200, out)
            return

        if not isinstance(payload, dict):
            self._json(400, {"jsonrpc": "2.0", "id": None,
                             "error": {"code": -32600, "message": "Invalid Request"}})
            return

        res = rpc(payload, self.headers, self.path)
        if res is None:
            self._empty(202)
            return
        self._json(200, res)

    def log_message(self, fmt, *args):
        sys.stderr.write("[mcp-http] %s - %s\n" % (self.address_string(), fmt % args))


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8011
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    sys.stderr.write("[mcp-http] listening on 127.0.0.1:%d  free=%d/day admin=%s\n"
                     % (port, FREE_DAILY, "on" if ADMIN_TOKEN else "off"))
    sys.stderr.flush()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
