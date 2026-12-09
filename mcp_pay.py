# -*- coding: utf-8 -*-
"""收款：送客户去虎皮椒（支付宝 / 微信），回调落单后自动签发 API key。

设计约束
--------
* appid/secret 不写进仓库，读站点容器上已有的 data/pay.json（同一账号、同一域名，
  所以 notify_url 也在白名单里）。
* 订单与 key 全部落在 data/mcp-orders.json，服务重启不丢。
* 回调签名校验失败一律不落单，也不发 key。
* 没有配置通道时**不**伪造收银台，直接告诉客户先联系站长。
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import time
import urllib.parse
import urllib.request

DATA_DIR = os.environ.get("MCP_DATA_DIR") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "data")
ORDERS_FILE = os.environ.get("MCP_ORDERS_FILE") or os.path.join(DATA_DIR, "mcp-orders.json")
PAY_CONF = os.environ.get("MCP_PAY_CONF") or "/opt/content-lint/data/pay.json"
BASE_URL = os.environ.get("MCP_BASE_URL", "https://buxianliu.com")


def config() -> dict:
    try:
        with open(PAY_CONF, encoding="utf-8") as fh:
            d = json.load(fh)
    except Exception:
        return {}
    return d if d.get("appid") and d.get("appsecret") else {}


def is_live() -> bool:
    return bool(config())


def sign(params: dict, secret: str) -> str:
    items = sorted((k, v) for k, v in params.items() if k != "hash" and v not in ("", None))
    raw = "&".join("%s=%s" % (k, v) for k, v in items) + secret
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- orders
def load_orders() -> dict:
    try:
        with open(ORDERS_FILE, encoding="utf-8") as fh:
            d = json.load(fh)
    except Exception:
        d = {}
    d.setdefault("orders", {})
    return d


def save_orders(d: dict) -> None:
    os.makedirs(os.path.dirname(ORDERS_FILE), exist_ok=True)
    tmp = ORDERS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, ORDERS_FILE)


def get_order(order_id: str) -> dict | None:
    return load_orders()["orders"].get(order_id)


def mark_paid(order_id: str, issue) -> tuple[bool, dict]:
    """幂等：已发过 key 的订单不重复发。issue(plan, email) -> key。"""
    d = load_orders()
    o = d["orders"].get(order_id)
    if not o:
        return False, {"error": "unknown order"}
    if o.get("status") == "paid" and o.get("key"):
        return True, o
    o["status"] = "paid"
    o["paid_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if not o.get("key"):
        o["key"] = issue(o.get("plan", "starter"), o.get("email", ""))
    save_orders(d)
    return True, o


# ---------------------------------------------------------------- xunhupay
def create_order(plan: str, email: str, amount: str, title: str) -> dict:
    cfg = config()
    if not cfg:
        raise RuntimeError("online payment is not configured")
    order_id = "MCP" + str(int(time.time())) + secrets.token_hex(3)
    params = {
        "version": "1.1",
        "appid": cfg["appid"],
        "trade_order_id": order_id,
        "total_fee": amount,
        "title": title[:60],
        "time": str(int(time.time())),
        "notify_url": BASE_URL + "/mcp-http/pay-notify",
        "return_url": BASE_URL + "/mcp-http/pay-return?order_id=" + order_id,
        "callback_url": BASE_URL + "/mcp-http/pay-return?order_id=" + order_id,
        "nonce_str": secrets.token_hex(8),
        "type": "WAP",
        "wap_url": BASE_URL,
        "wap_name": "cn-compliance-mcp",
    }
    params["hash"] = sign(params, cfg["appsecret"])
    gateway = cfg.get("gateway", "https://api.xunhupay.com/payment/do.html")
    url = gateway + "?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
    req = urllib.request.Request(url, headers={"User-Agent": "cn-compliance-mcp/0.3"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8", "replace")
    data = json.loads(raw)
    if data.get("errcode") not in (0, "0"):
        raise RuntimeError("gateway refused: %s" % (data.get("errmsg") or raw[:120]))

    d = load_orders()
    d["orders"][order_id] = {
        "order_id": order_id,
        "plan": plan,
        "email": email,
        "amount": amount,
        "title": title,
        "status": "pending",
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "qr": data.get("url_qrcode", ""),
        "pay_url": data.get("url", ""),
    }
    save_orders(d)
    return d["orders"][order_id]


def verify_notify(form: dict) -> tuple[bool, str]:
    cfg = config()
    if not cfg:
        return False, ""
    order_id = str(form.get("trade_order_id") or "")
    got = str(form.get("hash") or "").lower()
    if not got:
        return False, order_id
    flat = {k: v if isinstance(v, str) else str(v) for k, v in form.items()}
    return got == sign(flat, cfg["appsecret"]), order_id
