# cn-compliance-mcp

> **Catch the Chinese words that get ads fined ¥200,000 — before you publish.**

An MCP server that checks Chinese marketing copy against **PRC Advertising Law (广告法)** and the
review rules of **Xiaohongshu, Douyin, WeChat Official Accounts, Toutiao and Baijiahao**.

Built for people shipping Chinese content from outside China — and for the AI agents writing it.

[![Listed on Glama](https://glama.ai/mcp/servers/xmg221221/cn-compliance-mcp/badge)](https://glama.ai/mcp/servers/xmg221221/cn-compliance-mcp)
[![No dependencies](https://img.shields.io/badge/dependencies-0-brightgreen)](pyproject.toml)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)](pyproject.toml)

---

## Use it now — hosted, no install

Point any MCP client that speaks HTTP at `https://buxianliu.com/mcp-http`.

- **Free:** 10 tool calls per day per IP, no signup. `initialize` and `tools/list` never count.
- **Paid, monthly, no auto-renew:** **¥39 for 500 checks** · **¥129 for 3,000** — WeChat Pay, and the
  key is issued on the payment page itself.
- Price list / checkout: <https://buxianliu.com/mcp-http/pricing> · <https://buxianliu.com/mcp-http/buy>

The local server below stays free and unchanged. The paid tier buys volume and daily-updated platform
rules — never extra tools.

---

## Why this exists

- 《广告法》第九条 bans superlative and "national-level" claims outright. The statutory fine **starts
  at ¥200,000 (≈US$28k)** and can escalate to revocation of the business licence.
- Platform review is a *separate* layer. Xiaohongshu and Douyin maintain their own tightening lists,
  and 站外导流 (telling readers to add your WeChat) is among the most-punished behaviours on every
  mainland platform — shadowban first, account ban second.
- Frontier LLMs write fluent, natural Chinese. They have **no reliable sense** of which words are
  legally toxic on the mainland. Ask any model for "an amazing Xiaohongshu post about my serum" and
  it will happily produce 全网最好 + 100%有效 + 彻底根治.

This server hands the model the actual list, checks the draft, and returns a rewritten version.

## Install

Zero dependencies. Python 3.9+. Just point your MCP client at `mcp_server.py`.

**Cursor** — `~/.cursor/mcp.json`

```json
{
  "mcpServers": {
    "cn-compliance": {
      "command": "python3",
      "args": ["/absolute/path/to/mcp-cn-compliance/mcp_server.py"]
    }
  }
}
```

**Claude Desktop** — `claude_desktop_config.json`

```json
{
  "mcpServers": {
    "cn-compliance": {
      "command": "python3",
      "args": ["/absolute/path/to/mcp-cn-compliance/mcp_server.py"]
    }
  }
}
```

Windows: use the full interpreter path, e.g. `C:\\Python313\\python.exe`, and escaped backslashes in
`args`.

## Tools

### `check_chinese_content_compliance`

| arg | type | notes |
| --- | --- | --- |
| `text` | string | Chinese copy, up to 20,000 chars |
| `platform` | enum | `xiaohongshu` (default) · `douyin` · `wechat` · `toutiao` · `baijiahao` · `all` |

Returns a verdict — `blocked` / `risky` / `safe` — a 0–100 score, every offending word with its legal
reason and a suggested replacement, and an auto-rewritten draft.

`platform: "all"` checks the same copy against every platform and reports the worst verdict plus the
strictest platform in detail. Useful for matrix accounts publishing one draft to five places.

### `list_banned_words`

Dumps the rule set grouped by legal basis, with safe alternatives. Optional `rule` substring filter,
e.g. `list_banned_words(rule="广告法")`.

### `get_platform_rules`

| arg | type | notes |
| --- | --- | --- |
| `platform` | enum | `xiaohongshu` (default) · `douyin` · `wechat` · `toutiao` · `baijiahao` |

Returns the rule set that applies on **one** platform, split into two layers:

- the platform's own tightening list — words that get a post throttled or rejected even though no
  statute is broken (e.g. `私域` and `引流` on Douyin)
- the statutory rules that apply everywhere, each with its code and legal basis

Use it when the model needs to *explain* a platform's rules before or instead of checking a draft.

### `rewrite_copy`

| arg | type | notes |
| --- | --- | --- |
| `text` | string | Chinese copy, up to 20,000 chars |
| `platform` | enum | `xiaohongshu` (default) · `douyin` · `wechat` · `toutiao` · `baijiahao` |

Swaps each offending word for a safe alternative and returns the rewritten draft. Deliberately
**no verdict and no score** — for when the risk is already known and the only remaining question is
wording. Keeps the rewrite loop from re-litigating the check on every pass.

### `explain_violation`

| arg | type | notes |
| --- | --- | --- |
| `word` | string | e.g. `国家级`, `100%有效`, `加微信` |

Explains a single word or phrase: which rule covers it, the statutory or platform basis, its risk
level, the safest replacement, and the platforms that tighten it further. Handles the
"为什么「国家级」不能用" question with a citable reason instead of a bare refusal.

### `check_batch`

| arg | type | notes |
| --- | --- | --- |
| `items` | array of string | up to 50 drafts per call |
| `platform` | enum | `xiaohongshu` (default) · `douyin` · `wechat` · `toutiao` · `baijiahao` · `all` |

Screens a list of drafts in one round-trip and returns a verdict table (`#`, verdict, score, first
hits) plus a summary of which items are blocked. Built for content calendars and matrix accounts,
where calling the checker once per caption wastes a tool call per item.

## What's new in 0.3.0

- **Remote endpoint with a real paid tier.** `https://buxianliu.com/mcp-http` takes anonymous
  callers on a 10-calls/day free quota, and API keys on a monthly quota (¥39 / 500 calls,
  ¥129 / 3,000 calls, WeChat Pay, key issued on the payment page). Price list:
  <https://buxianliu.com/mcp-http/pricing>
- Everything else unchanged: same six tools, same word list, still zero dependencies.

## Remote endpoint (no install)

Point an MCP client that speaks HTTP at `https://buxianliu.com/mcp-http`:

```json
{
  "mcpServers": {
    "cn-compliance": {
      "type": "http",
      "url": "https://buxianliu.com/mcp-http"
    }
  }
}
```

Anonymous use is free up to **10 tool calls per day per IP**; `initialize` and `tools/list` never
count against it, so a client can always connect and see the tool list. Past the limit a call fails
with a JSON-RPC error that carries the upgrade link instead of silently degrading.

With a key, add it as a header (or append `?key=` to the URL):

```
POST https://buxianliu.com/mcp-http
Authorization: Bearer ccm_xxxxxxxxxxxxxxxx
```

Check what is left of your quota at any time:

```
curl -H "Authorization: Bearer ccm_xxx" https://buxianliu.com/mcp-http/quota
```

Keys are monthly and never auto-renew — a month runs out, nothing is charged, you buy another card
if you still need it. Paid buys volume, not extra tools.

## What's new in 0.2.0

Four tools added on top of the 0.1.0 core — `get_platform_rules`, `rewrite_copy`,
`explain_violation`, `check_batch` — so the server can explain, rewrite and batch-screen, not only
judge. Same word list, same zero dependencies.

## Example

Input (Xiaohongshu):

> 这款面膜是全网最好的，拥有国家级认证，100%有效，三天彻底解决痘痘，无效退款！加微信 abc123 领取试用装。

Output:

```
## 小红书 — BLOCKED (score 20/100)

**发现 5 处法律级风险，发布前必须改掉**

| word | level | rule | replace with |
| --- | --- | --- | --- |
| 100%有效 | error | 广告法绝对化用语 | 多数用户反馈有效 |
| 国家级认证 | error | 广告法绝对化用语 | 通过相关检测 |
| 彻底解决 | error | 广告法绝对化用语 | 有助于改善 |
| 最好 | error | 广告法绝对化用语 | 比较好 |
| 无效退款 | error | 虚假背书 / 无法证明的承诺 | 支持七天无理由 |
| 加微信 | warn | 站外导流 | 在平台内咨询 |
```

Each row carries the underlying legal reason and the surrounding context, so the model can explain
*why* rather than just refusing.

## Design notes

- **Substring de-duplication.** Hitting 国家级认证 does not also report 国家级 — otherwise one phrase
  is penalised twice.
- **Longest match wins.** Overlapping hits keep the longest span at the earliest position.
- **Tiering.** `error` = statutory risk, `warn` = throttling risk, `info` = style advice. The score
  is `100 − 15·errors − 5·warns − 1·infos`, floored at 0.
- **Auto-rewrite is a draft, not a final.** Substitutions are word-level; grammar around them may
  need a human pass. The checker optimises for *legally safe*, not *elegant*.

## Scope and honesty

This is a **pre-publication screening tool**, not legal advice. It catches the patterns that account
for most routine violations and罚单. It cannot know whether a specific claim is substantiated by your
own test reports — if you claim 通过相关检测 you still need the report.

## Cloud version

The rule set here is the free, offline core. The hosted version adds:

- daily-updated platform rule changes (platforms tighten lists without notice)
- category packs — 美妆 / 母婴 / 食品 / 保健食品 / 医疗器械 / 金融
- batch screening and a plain HTTP API for pipelines

→ **https://buxianliu.com**

## License

MIT.
