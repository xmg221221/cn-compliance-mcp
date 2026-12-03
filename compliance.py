# -*- coding: utf-8 -*-
"""
content-lint 合规预检引擎
面向中文电商 / 直播口播 / 图文内容的「发布前合规体检」。

和 lintlib 的分工：
- lintlib 管「写得行不行」（结构、字数、钩子、平台适配）
- 本模块管「发出去会不会被罚」（广告法绝对化用语、普通食品医疗宣称、
  金融收益承诺、平台导流词、虚假背书）

设计约束与 lintlib 一致：纯标准库、纯函数、确定性输出、零边际成本。
"""
from __future__ import annotations

import re
from typing import Any

# ---------------------------------------------------------------- 词库
# 每条：code / level / name / why（为什么要管）/ words / fixes（建议替换）

RULES: list[dict[str, Any]] = [
    {
        "code": "AD_ABSOLUTE",
        "level": "error",
        "name": "广告法绝对化用语",
        "why": "《广告法》第九条禁止使用「国家级」「最高级」「最佳」等用语，"
               "处罚起点 20 万元，情节严重的可吊销营业执照。",
        "words": [
            "国家级", "最高级", "最佳", "最好", "最优", "最强", "最低价", "最便宜",
            "第一品牌", "全国第一", "销量第一", "排名第一", "行业第一", "全球第一",
            "唯一", "独家", "首创", "顶级", "极品", "顶级品质", "世界级", "天花板",
            "史无前例", "绝无仅有", "空前绝后", "万能", "永久有效", "终身有效",
            "百分百有效", "100%有效", "彻底解决", "彻底根治", "绝对安全", "零风险",
            "国家级认证", "国家免检", "央视上榜品牌", "官方指定",
        ],
        "fixes": {
            "国家级": "具备相关资质", "最高级": "较高品质", "最佳": "较为合适",
            "最好": "比较好", "最优": "较优", "最强": "较强", "最低价": "价格实惠",
            "最便宜": "价格实惠", "第一品牌": "知名品牌", "全国第一": "销量领先",
            "销量第一": "销量靠前", "排名第一": "排名靠前", "行业第一": "行业领先",
            "全球第一": "全球范围可售", "唯一": "少见", "独家": "自有",
            "首创": "较早推出", "顶级": "高端", "极品": "优质", "世界级": "国际水准",
            "天花板": "同类中表现突出", "史无前例": "较为少见", "绝无仅有": "较为少见",
            "万能": "适用面较广", "永久有效": "长期有效", "终身有效": "长期有效",
            "百分百有效": "多数用户反馈有效", "100%有效": "多数用户反馈有效",
            "彻底解决": "有助于改善", "彻底根治": "有助于改善", "绝对安全": "安全性符合标准",
            "零风险": "风险较低", "国家级认证": "通过相关检测", "国家免检": "质量合格",
            "央视上榜品牌": "曾在央视投放广告", "官方指定": "合作品牌",
        },
    },
    {
        "code": "MED_CLAIM",
        "level": "error",
        "name": "普通食品/化妆品宣称医疗功效",
        "why": "普通食品、化妆品不得宣称疾病预防、治疗功能，也不得宣称保健功效。"
               "今年总局公布的案例里，普通食品宣称「改善骨关节」「防近视」被罚 60 万元以上。",
        "words": [
            "治疗", "治愈", "根治", "痊愈", "药到病除", "包治", "疗效",
            "防癌", "抗癌", "抗肿瘤", "防近视", "降血压", "降血糖", "降血脂",
            "降三高", "调节胰岛素", "改善睡眠", "增强免疫力", "提高免疫力",
            "消炎", "杀菌", "杀灭幽门螺旋杆菌", "修复细胞", "抗衰老", "返老还童",
            "丰胸", "壮阳", "减肥", "瘦身", "排毒", "祛斑", "生发",
            "促进生长发育", "长高",
        ],
        "fixes": {
            "治疗": "有助于调理", "治愈": "有助于改善", "根治": "有助于改善",
            "痊愈": "恢复", "药到病除": "用户反馈体验较好", "包治": "适用于部分人群",
            "疗效": "使用体验", "防癌": "注重日常健康管理", "抗癌": "注重日常健康管理",
            "抗肿瘤": "注重日常健康管理", "防近视": "注意用眼习惯",
            "降血压": "配合健康生活方式", "降血糖": "配合健康饮食",
            "降血脂": "配合健康饮食", "降三高": "配合健康生活方式",
            "调节胰岛素": "关注饮食结构", "改善睡眠": "睡前习惯更规律",
            "增强免疫力": "补充日常营养", "提高免疫力": "补充日常营养",
            "消炎": "清洁护理", "杀菌": "清洁", "杀灭幽门螺旋杆菌": "注意饮食卫生",
            "修复细胞": "滋养", "抗衰老": "滋润", "返老还童": "状态更好",
            "丰胸": "版型修饰", "壮阳": "精力充沛", "减肥": "体重管理",
            "瘦身": "版型显瘦", "排毒": "清洁", "祛斑": "提亮肤色",
            "生发": "头皮护理", "促进生长发育": "补充营养", "长高": "营养均衡",
        },
    },
    {
        "code": "FINANCE_PROMISE",
        "level": "error",
        "name": "金融收益承诺",
        "why": "理财、贷款、投资类内容不得承诺收益、暗示保本。这类是监管重点，"
               "平台也会直接下架封号。",
        "words": [
            "稳赚", "稳赚不赔", "保本", "保本保息", "无风险", "零风险高收益",
            "年化收益", "高回报", "翻倍", "躺赚", "日入过万", "月入十万",
            "包赚", "包回本", "内部消息", "必涨",
        ],
        "fixes": {
            "稳赚": "存在波动", "稳赚不赔": "不保证收益", "保本": "不承诺本金安全",
            "保本保息": "不承诺收益", "无风险": "存在市场风险",
            "零风险高收益": "收益与风险并存", "年化收益": "历史表现",
            "高回报": "收益不确定", "翻倍": "存在波动", "躺赚": "需要投入精力",
            "日入过万": "收入因人而异", "月入十万": "收入因人而异",
            "包赚": "不保证收益", "包回本": "不保证回本",
            "内部消息": "公开信息", "必涨": "可能上涨也可能下跌",
        },
    },
    {
        "code": "FAKE_ENDORSE",
        "level": "error",
        "name": "虚假背书 / 无法证明的承诺",
        "why": "「无效退款」「假一赔十」这类承诺若无法兑现即构成虚假宣传；"
               "冒用机构、专家、检测报告名义处罚更重。",
        "words": [
            "无效退款", "假一赔十", "假一赔万", "保证有效", "承诺有效",
            "专家推荐", "医生推荐", "三甲医院推荐", "诺贝尔奖", "中科院研发",
            "专利技术认证", "权威认证", "国际认证",
        ],
        "fixes": {
            "无效退款": "支持七天无理由", "假一赔十": "正品保障", "假一赔万": "正品保障",
            "保证有效": "效果因人而异", "承诺有效": "效果因人而异",
            "专家推荐": "行业人士使用", "医生推荐": "用户反馈",
            "三甲医院推荐": "用户反馈", "诺贝尔奖": "科研背景",
            "中科院研发": "自主研发", "专利技术认证": "已申请专利",
            "权威认证": "通过检测", "国际认证": "符合相关标准",
        },
    },
    {
        "code": "PLATFORM_DIVERT",
        "level": "warn",
        "name": "站外导流",
        "why": "在平台内引导用户去微信、私域、其他平台交易，是各平台最常处罚的行为之一，"
               "轻则限流，重则封号。",
        "words": [
            "加微信", "加v", "加V", "加我微信", "私信我", "私聊我", "扫码进群",
            "进群领", "公众号回复", "关注公众号", "加qq", "加QQ", "vx:", "VX:",
            "微信号", "联系方式见", "线下交易", "走私单",
        ],
        "fixes": {
            "加微信": "在平台内咨询", "加v": "在平台内咨询", "加V": "在平台内咨询",
            "加我微信": "在平台内咨询", "私信我": "在评论区留言",
            "私聊我": "在评论区留言", "扫码进群": "关注本账号",
            "进群领": "关注后查看", "公众号回复": "在本平台查看",
            "关注公众号": "关注本账号", "加qq": "在平台内咨询",
            "加QQ": "在平台内咨询", "vx:": "店铺内咨询", "VX:": "店铺内咨询",
            "微信号": "店铺客服", "联系方式见": "店铺内查看",
            "线下交易": "平台内下单", "走私单": "平台内下单",
        },
    },
    {
        "code": "LIMIT_WORD",
        "level": "warn",
        "name": "极限促销用语",
        "why": "「史上最低」「仅此一天」这类话术，若与实际不符，平台按虚假宣传处理；"
               "即使属实，也容易触发审核。",
        "words": [
            "史上最低", "史上最便宜", "全网最低", "跳楼价", "血亏甩卖",
            "仅此一天", "最后一天", "错过再无", "清仓价", "亏本卖",
            "限时秒杀", "前无古人",
        ],
        "fixes": {
            "史上最低": "优惠价", "史上最便宜": "优惠价", "全网最低": "价格有优势",
            "跳楼价": "促销价", "血亏甩卖": "清仓促销", "仅此一天": "活动期间",
            "最后一天": "活动期间", "错过再无": "活动期间", "清仓价": "清仓促销",
            "亏本卖": "促销价", "限时秒杀": "限时优惠", "前无古人": "较为少见",
        },
    },
    {
        "code": "MEDICAL_DEVICE",
        "level": "warn",
        "name": "医疗器械/药品表述风险",
        "why": "涉及医疗器械、处方药的内容，非资质主体发布即违规；"
               "处方药广告只能出现在指定医学刊物。",
        "words": [
            "处方药", "医疗器械", "国药准字", "OTC", "注射", "手术",
            "临床验证", "临床试验", "有效率",
        ],
        "fixes": {
            "处方药": "相关产品", "医疗器械": "相关产品", "国药准字": "产品资质",
            "OTC": "非处方产品", "注射": "使用", "手术": "相关操作",
            "临床验证": "相关测试", "临床试验": "相关测试", "有效率": "用户反馈比例",
        },
    },
]

# 平台额外加严的词（在这些平台上更容易被判违规）
PLATFORM_EXTRA: dict[str, list[str]] = {
    "xiaohongshu": ["最", "第一", "绝对", "100%", "包过", "亲测有效", "必买"],
    "douyin": ["最", "第一", "绝对", "全网", "私域", "引流"],
    "wechat": ["分享到朋友圈", "转发领", "集赞", "诱导分享"],
    "toutiao": ["点击领取", "免费领取", "扫码"],
    "baijiahao": ["点击领取", "免费领取"],
}

PLATFORM_NAMES = {
    "toutiao": "今日头条",
    "baijiahao": "百家号",
    "wechat": "公众号",
    "xiaohongshu": "小红书",
    "douyin": "抖音图文",
}

LEVEL_ORDER = {"error": 0, "warn": 1, "info": 2}
LEVEL_SCORE = {"error": 15, "warn": 5, "info": 1}

_CN = re.compile(r"[\u4e00-\u9fff]")


def _context(text: str, idx: int, width: int = 12) -> str:
    lo = max(0, idx - width)
    hi = min(len(text), idx + width)
    return text[lo:hi].replace("\n", " ")


def check(text: str, platform: str = "toutiao") -> dict[str, Any]:
    """对一段文案做合规预检。text 可以是商品标题、正文、口播稿任意一段。"""
    raw = (text or "").strip()
    if not raw:
        raise ValueError("内容为空，至少要有一段文案")
    if len(raw) > 20000:
        raise ValueError("单次最多 20000 字，长稿请分段送检")

    key = (platform or "toutiao").strip().lower()
    if key not in PLATFORM_NAMES:
        raise ValueError(
            f"不支持的平台: {platform}，可选: {', '.join(PLATFORM_NAMES)}"
        )

    low = raw.lower()
    hits: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    for rule in RULES:
        for w in rule["words"]:
            pos = low.find(w.lower())
            if pos < 0:
                continue
            k = (rule["code"], w)
            if k in seen:
                continue
            seen.add(k)
            hits.append({
                "code": rule["code"],
                "level": rule["level"],
                "rule": rule["name"],
                "why": rule["why"],
                "word": w,
                "pos": pos,
                "suggest": rule["fixes"].get(w, ""),
                "context": _context(raw, pos),
            })

    # 平台加严词：只补没命中的，suggest 留空，只提示不改写
    for w in PLATFORM_EXTRA.get(key, []):
        if w in raw and (("PLATFORM_EXTRA", w) not in seen):
            seen.add(("PLATFORM_EXTRA", w))
            pos = raw.find(w)
            hits.append({
                "code": "PLATFORM_EXTRA",
                "level": "warn",
                "rule": f"{PLATFORM_NAMES[key]}重点审核词",
                "why": f"「{w}」在{PLATFORM_NAMES[key]}属于重点审核范围，容易被限流。",
                "word": w,
                "pos": pos,
                "suggest": "",
                "context": _context(raw, pos),
            })

    # 子串去重：命中「国家级认证」时不再单独报「国家级」，否则同一处罚两次分
    hits.sort(key=lambda h: (-len(h["word"]), h["pos"]))
    kept: list[dict[str, Any]] = []
    for h in hits:
        covered = False
        for k in kept:
            if k["pos"] <= h["pos"] and h["pos"] + len(h["word"]) <= k["pos"] + len(k["word"]):
                covered = True
                break
        if not covered:
            kept.append(h)
    hits = kept

    hits.sort(key=lambda h: (LEVEL_ORDER.get(h["level"], 3), h["code"]))

    counts = {
        "error": sum(1 for h in hits if h["level"] == "error"),
        "warn": sum(1 for h in hits if h["level"] == "warn"),
        "info": sum(1 for h in hits if h["level"] == "info"),
    }

    penalty = sum(LEVEL_SCORE.get(h["level"], 1) for h in hits)
    score = max(0, 100 - penalty)

    if counts["error"] > 0:
        verdict = "blocked"
        summary = f"发现 {counts['error']} 处法律级风险，发布前必须改掉"
    elif counts["warn"] > 0:
        verdict = "risky"
        summary = f"发现 {counts['warn']} 处限流风险，建议改完再发"
    else:
        verdict = "safe"
        summary = "没检到已知违规词，可以发"

    # 一键改写预览：只替换有具体建议的词，单字词和纯提示项不动
    fixed = raw
    for h in hits:
        if h["suggest"] and len(h["word"]) >= 2:
            fixed = fixed.replace(h["word"], h["suggest"])

    by_rule: dict[str, int] = {}
    for h in hits:
        by_rule[h["rule"]] = by_rule.get(h["rule"], 0) + 1

    return {
        "ok": True,
        "platform": key,
        "platform_name": PLATFORM_NAMES[key],
        "verdict": verdict,
        "summary": summary,
        "score": score,
        "counts": counts,
        "stats": {"chars": len(raw), "hits": len(hits)},
        "by_rule": by_rule,
        "issues": hits,
        "top_fix": (
            f"先改「{hits[0]['word']}」→「{hits[0]['suggest']}」"
            if hits and hits[0]["suggest"] else
            ("没有硬伤，可以直接发" if not hits else "建议整体重写这段表述")
        ),
        "fixed_text": fixed if fixed != raw else "",
    }


def check_multi(text: str, platforms: list[str] | None = None) -> dict[str, Any]:
    """一次输入，按多个平台各出一份结论。这是给做矩阵号的人用的。"""
    if not (text or "").strip():
        raise ValueError("内容为空，先贴一段文案")
    if len(text) > 20000:
        raise ValueError("单次最多 20000 字，长稿请分段送检")
    plats = platforms or list(PLATFORM_NAMES)
    results = {}
    for p in plats:
        try:
            results[p] = check(text, p)
        except ValueError as exc:
            results[p] = {"ok": False, "error": str(exc)}
    worst = "safe"
    for p, r in results.items():
        v = r.get("verdict")
        if v == "blocked":
            worst = "blocked"
            break
        if v == "risky":
            worst = "risky"
    return {
        "ok": True,
        "platforms": results,
        "worst": worst,
        "blocked_on": [p for p, r in results.items() if r.get("verdict") == "blocked"],
        "risky_on": [p for p, r in results.items() if r.get("verdict") == "risky"],
    }
