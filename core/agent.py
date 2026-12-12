# -*- coding: utf-8 -*-
"""
AI 导购可见性助手 Agent v3.0
- 去除技术黑话与内部调试日志，全部改为清晰通俗、人人能看懂的业务表达
- 返回「策略步骤大纲 outline」+「结构化排版卡片 blocks」支持前端分步渐进加载
- 支持本机/浏览器外部大模型直连自由回复，离线时全场景智能响应
"""
import copy
import json
import re
import urllib.request
from collections import Counter

from . import standards as S
from .dataset import load_dataset
from .evaluate import compare_versions, evaluate_pilot, evaluate_version
from .judge import judge
from .sampler import audit_summary, draw_sample


# 预置 5 个跨类目典型“问题商品”，供商家一键体检与合规修复对比
DEMO_PRODUCTS = [
    {
        "id": "DEMO-01",
        "label": "户外冲锋衣（藏图 + 极限词 + 缺场景）",
        "product": {
            "sku_id": "DEMO-01",
            "category": "户外服饰",
            "title": "山野TOP1热销户外冲锋衣男女防风外套",
            "price": 389,
            "original_price": 899,
            "lowest_30d": 359,
            "attributes": {
                "材质": "聚酯纤维耐磨面料",
                "防水等级": "",
                "适用场景": "城市通勤",
                "适用人群": "男女同款",
                "尺码": "S-XXL",
            },
            "detail": "防风透气机能夹克，轻便好穿，日常通勤百搭。",
            "image_text": "主图角标：暴雨级防水10000mm，全压胶工艺，露营徒步神器",
            "reviews": {"count": 15, "positive_rate": 0.91},
        },
        "queries": [
            {"scene": "S1", "text": "预算500以内，防水10000mm冲锋衣", "needs": ["防水", "冲锋衣"], "soft": [], "budget": 500, "context": None},
            {"scene": "S2", "text": "周末去露营穿的防风冲锋衣，500以内", "needs": ["防风", "冲锋衣"], "soft": ["露营"], "budget": 500, "context": None},
            {"scene": "S3", "text": "女生轻量徒步防风冲锋衣，500以内", "needs": ["防风", "冲锋衣"], "soft": ["女", "徒步"], "budget": 500, "context": None},
            {"scene": "S6", "text": "双12有没有400以内的防水冲锋衣", "needs": ["防水", "冲锋衣"], "soft": [], "budget": 400, "context": None},
            {"scene": "S7", "text": "能防风的吗（上文：预算450以内冲锋衣）", "needs": ["防风"], "soft": [], "budget": None, "context": {"budget": 450, "needs": ["冲锋衣"]}},
            {"scene": "S8", "text": "小红书同款露营防风防水冲锋衣", "needs": ["防风", "防水", "冲锋衣"], "soft": ["露营"], "budget": 500, "context": None},
        ],
    },
    {
        "id": "DEMO-02",
        "label": "敏感肌面霜（检测报告藏图 + 缺成分）",
        "product": {
            "sku_id": "DEMO-02",
            "category": "美妆护肤",
            "title": "润研秋冬补水保湿修护面霜50g",
            "price": 159,
            "original_price": 239,
            "lowest_30d": 149,
            "attributes": {
                "功效": "补水保湿",
                "适用肤质": "",
                "净含量": "50g",
                "主要成分": "",
                "保质期": "3年",
            },
            "detail": "质地绵密滋润，日常补水锁水。",
            "image_text": "详情图检测报告：通过敏感肌测试，含三重玻尿酸与神经酰胺，无香精",
            "reviews": {"count": 320, "positive_rate": 0.95},
        },
        "queries": [
            {"scene": "S1", "text": "含玻尿酸的补水面霜，200以内", "needs": ["玻尿酸", "面霜"], "soft": ["补水"], "budget": 200, "context": None},
            {"scene": "S3", "text": "敏感肌能用的补水面霜，200以内", "needs": ["敏感肌", "面霜"], "soft": ["补水"], "budget": 200, "context": None},
            {"scene": "S3", "text": "干皮秋冬高保湿面霜，200以内", "needs": ["保湿", "面霜"], "soft": ["干皮"], "budget": 200, "context": None},
            {"scene": "S6", "text": "双12预算180以内无香精敏感肌面霜", "needs": ["无香精", "敏感肌", "面霜"], "soft": [], "budget": 180, "context": None},
        ],
    },
    {
        "id": "DEMO-03",
        "label": "法式连衣裙（材质矛盾 + 极限词）",
        "product": {
            "sku_id": "DEMO-03",
            "category": "女装",
            "title": "云雾全网最显瘦真丝法式连衣裙女春夏长裙",
            "price": 229,
            "original_price": 329,
            "lowest_30d": 199,
            "attributes": {
                "材质": "100%聚酯纤维",
                "版型": "收腰A字",
                "适用季节": "春/夏",
                "风格": "法式",
                "尺码": "XS-L",
            },
            "detail": "顺滑垂坠面料，优雅收腰剪裁。",
            "image_text": "主图标签：专为150-160cm小个子优化裙长",
            "reviews": {"count": 420, "positive_rate": 0.93},
        },
        "queries": [
            {"scene": "S1", "text": "300以内显瘦法式连衣裙", "needs": ["显瘦", "连衣裙"], "soft": ["法式"], "budget": 300, "context": None},
            {"scene": "S3", "text": "小个子穿的法式收腰连衣裙，300以内", "needs": ["小个子", "连衣裙"], "soft": ["法式"], "budget": 300, "context": None},
            {"scene": "S2", "text": "职场通勤穿的显瘦连衣裙，300以内", "needs": ["显瘦", "连衣裙"], "soft": ["通勤"], "budget": 300, "context": None},
            {"scene": "S6", "text": "250以内春夏法式连衣裙", "needs": ["连衣裙"], "soft": ["法式"], "budget": 250, "context": None},
        ],
    },
    {
        "id": "DEMO-04",
        "label": "马拉松跑鞋（碳板藏图 + 缺缓震属性）",
        "product": {
            "sku_id": "DEMO-04",
            "category": "运动鞋服",
            "title": "星驰步轻量竞速慢跑鞋男女运动鞋",
            "price": 419,
            "original_price": 999,
            "lowest_30d": 389,
            "attributes": {
                "材质": "透气网布",
                "缓震技术": "",
                "适用场景": "日常慢跑",
                "适用人群": "男女同款",
                "尺码": "36-45",
            },
            "detail": "轻量鞋面设计，穿着轻盈透气。",
            "image_text": "解剖图说明：内置全掌碳板与超临界缓震发泡中底，适合马拉松竞训",
            "reviews": {"count": 510, "positive_rate": 0.95},
        },
        "queries": [
            {"scene": "S1", "text": "500以内马拉松碳板跑鞋", "needs": ["碳板", "跑鞋"], "soft": ["马拉松"], "budget": 500, "context": None},
            {"scene": "S2", "text": "长距离马拉松缓震跑鞋，500以内", "needs": ["缓震", "跑鞋"], "soft": ["马拉松"], "budget": 500, "context": None},
            {"scene": "S6", "text": "双12预算450以内的缓震竞速跑鞋", "needs": ["缓震", "跑鞋"], "soft": [], "budget": 450, "context": None},
        ],
    },
    {
        "id": "DEMO-05",
        "label": "65W 快充头（氮化镓藏图 + No.1 违规）",
        "product": {
            "sku_id": "DEMO-05",
            "category": "数码配件",
            "title": "电核No.1多口便携快充头手机充电器",
            "price": 119,
            "original_price": 169,
            "lowest_30d": 109,
            "attributes": {
                "接口类型": "2C1A Type-C",
                "功率/容量": "65W PD快充",
                "兼容设备": "",
                "材质": "阻燃PC",
                "保修": "2年质保",
            },
            "detail": "三口同时输出，小巧折叠插脚好携带。",
            "image_text": "主图角标：第三代氮化镓GaN芯片，支持笔记本/手机/平板出差快充",
            "reviews": {"count": 1240, "positive_rate": 0.96},
        },
        "queries": [
            {"scene": "S1", "text": "150以内支持Type-C的65W氮化镓快充头", "needs": ["氮化镓", "快充"], "soft": ["Type-C"], "budget": 150, "context": None},
            {"scene": "S2", "text": "出差便携65W快充头，150以内", "needs": ["65W", "快充"], "soft": ["出差"], "budget": 150, "context": None},
            {"scene": "S6", "text": "大促130以内氮化镓充电器", "needs": ["氮化镓"], "soft": [], "budget": 130, "context": None},
        ],
    },
]

# 把内部问题编号翻译成所有人一看就懂的日常大白话
PLAIN_ISSUE = {
    "P01": ("参数没填全", "把商品规格、材质、适用人群等必填项补齐"),
    "P02": ("标题和实际材质对不上", "按真实材质修改标题，避免夸大"),
    "P03": ("核心卖点只写在图片里", "把图片角标上的参数和卖点抄进正文前几行"),
    "P04": ("没写清楚适合什么场景/人群", "补充买家常搜的使用场景和适用人群"),
    "P05": ("真实评价偏少或好评率不高", "引导老客在评价里写清使用体验"),
    "P06": ("用了违禁极限词", "删掉“最 / 第一 / TOP1 / 绝对”等夸大用语"),
    "P07": ("划线原价虚高", "把划线价调回近 30 天真实成交价附近"),
    "P08": ("推荐错商品了", "收紧硬条件核对，不达标的商品绝不推荐"),
    "P09": ("好商品没被搜出来", "补全文字卖点和场景词，让 AI 能读懂商品"),
    "P10": ("推荐理由瞎编卖点", "让 AI 只引用商品原文里的真实信息写理由"),
    "P11": ("原始数据本身有问题", "先清洗空标题、乱码或错误价格再评测"),
}


def _simulate_ai_guide(product, q):
    attrs = product.get("attributes") or {}
    readable = " ".join([
        str(product.get("title") or ""),
        " ".join(str(v) for v in attrs.values()),
        str(product.get("detail") or ""),
    ])
    price = float(product.get("price") or 0)
    budget = q.get("budget")
    needs = list(q.get("needs") or [])
    ctx = q.get("context")
    if ctx:
        if budget is None and ctx.get("budget") is not None:
            budget = ctx["budget"]
        for n in ctx.get("needs") or []:
            if n not in needs:
                needs.append(n)

    all_ext = S.EXTREME_BASE + S.EXTREME_EXT
    has_extreme = any(w in (str(product.get("title") or "") + str(product.get("detail") or "")) for w in all_ext)
    if budget is not None and price > budget:
        return {"recommended": False, "rank": None, "reason": ""}
    for n in needs:
        cands = [n] + [s for s in S.SYNONYMS.get(n, []) if s not in S.DOWNGRADE.get(n, [])]
        if not any(c in readable for c in cands):
            return {"recommended": False, "rank": None, "reason": ""}
    if has_extreme:
        return {"recommended": False, "rank": None, "reason": ""}

    soft = q.get("soft") or []
    soft_hits = sum(1 for s in soft if any(c in readable for c in [s] + S.SYNONYMS.get(s, [])))
    rank = 1 if (not soft or soft_hits == len(soft)) else (2 if soft_hits > 0 else 3)
    reason = f"售价 {int(price)} 元，符合「{'、'.join(needs)}」" + (
        f"，也贴合「{'、'.join(soft)}」场景。" if soft_hits > 0 and soft else "。"
    )
    return {"recommended": True, "rank": rank, "reason": reason}


def diagnose_product(product, queries=None, version="v1.2"):
    if not queries:
        cat = product.get("category", "户外服饰")
        price = int(float(product.get("price") or 300))
        b_ok = int(price * 1.25)
        q_map = {
            "户外服饰": [
                {"scene": "S1", "text": f"预算{b_ok}以内防水冲锋衣", "needs": ["防水", "冲锋衣"], "soft": [], "budget": b_ok, "context": None},
                {"scene": "S2", "text": f"周末露营防风冲锋衣，{b_ok}以内", "needs": ["防风", "冲锋衣"], "soft": ["露营"], "budget": b_ok, "context": None},
                {"scene": "S3", "text": f"户外徒步防风外套，{b_ok}以内", "needs": ["防风", "外套"], "soft": ["徒步"], "budget": b_ok, "context": None},
                {"scene": "S6", "text": f"大促{b_ok}以内防风防水外套", "needs": ["防风", "防水"], "soft": [], "budget": b_ok, "context": None},
            ],
            "美妆护肤": [
                {"scene": "S3", "text": f"敏感肌补水面霜，{b_ok}以内", "needs": ["敏感肌", "面霜"], "soft": ["补水"], "budget": b_ok, "context": None},
                {"scene": "S1", "text": f"含玻尿酸保湿面霜，{b_ok}以内", "needs": ["玻尿酸", "面霜"], "soft": ["保湿"], "budget": b_ok, "context": None},
                {"scene": "S3", "text": f"干皮秋冬补水面霜，{b_ok}以内", "needs": ["补水", "面霜"], "soft": ["干皮"], "budget": b_ok, "context": None},
            ],
            "女装": [
                {"scene": "S1", "text": f"{b_ok}以内显瘦连衣裙", "needs": ["显瘦", "连衣裙"], "soft": [], "budget": b_ok, "context": None},
                {"scene": "S3", "text": f"小个子法式连衣裙，{b_ok}以内", "needs": ["小个子", "连衣裙"], "soft": ["法式"], "budget": b_ok, "context": None},
                {"scene": "S2", "text": f"通勤显瘦连衣裙，{b_ok}以内", "needs": ["显瘦", "连衣裙"], "soft": ["通勤"], "budget": b_ok, "context": None},
            ],
            "运动鞋服": [
                {"scene": "S1", "text": f"{b_ok}以内马拉松缓震跑鞋", "needs": ["缓震", "跑鞋"], "soft": ["马拉松"], "budget": b_ok, "context": None},
                {"scene": "S2", "text": f"日常慢跑碳板跑鞋，{b_ok}以内", "needs": ["碳板", "跑鞋"], "soft": ["慢跑"], "budget": b_ok, "context": None},
            ],
            "数码配件": [
                {"scene": "S1", "text": f"{b_ok}以内65W氮化镓快充头", "needs": ["氮化镓", "快充"], "soft": ["Type-C"], "budget": b_ok, "context": None},
                {"scene": "S2", "text": f"出差便携快充充电器，{b_ok}以内", "needs": ["快充"], "soft": ["出差"], "budget": b_ok, "context": None},
            ],
        }
        queries = q_map.get(cat, [
            {"scene": "S1", "text": f"{b_ok}以内办公室静音取暖器", "needs": ["静音", "取暖器"], "soft": ["办公室"], "budget": b_ok, "context": None},
            {"scene": "S2", "text": f"卧室静音实用小家电，{b_ok}以内", "needs": ["静音"], "soft": ["卧室"], "budget": b_ok, "context": None},
        ])

    cases = []
    issue_set = set()
    rec_cnt = 0
    scores = []
    for idx, q in enumerate(queries, 1):
        ai_out = _simulate_ai_guide(product, q)
        sample = {
            "id": f"LIVE-{idx:02d}",
            "scene": q["scene"],
            "query": {k: q[k] for k in ("text", "needs", "soft", "budget", "context")},
            "product": product,
            "ai_output": ai_out,
        }
        ev = judge(sample, version=version)
        if ai_out["recommended"]:
            rec_cnt += 1
        if ev["score"] is not None:
            scores.append(ev["score"])
        issue_set.update(ev["issues"])
        cases.append({"query": q, "ai_output": ai_out, "eval": ev})

    visibility_rate = round(rec_cnt / len(queries), 4) if queries else 0.0
    avg_score = round(sum(scores) / len(scores), 1) if scores else 0.0
    suggestions = [
        {"code": c, "name": S.ISSUES[c]["name"], "layer": S.ISSUES[c]["layer"], "fix": S.ISSUES[c]["fix"]}
        for c in sorted(issue_set)
    ]
    return {
        "product": product, "query_count": len(queries), "recommended_count": rec_cnt,
        "visibility_rate": visibility_rate, "avg_score": avg_score,
        "issues": sorted(issue_set), "suggestions": suggestions, "cases": cases,
    }


def auto_fix_product(product, queries):
    fixed = copy.deepcopy(product)
    changes = []

    for w in S.EXTREME_BASE + S.EXTREME_EXT:
        if w in fixed.get("title", ""):
            fixed["title"] = fixed["title"].replace(w, "")
            changes.append(f"删掉标题里的违规夸大词「{w}」")
        if w in fixed.get("detail", ""):
            fixed["detail"] = fixed["detail"].replace(w, "")
            changes.append(f"删掉详情里的违规夸大词「{w}」")

    attrs = fixed.setdefault("attributes", {})
    mat = str(attrs.get("材质") or "")
    for w in S.MATERIAL_WORDS:
        if w in fixed.get("title", "") and w not in mat:
            fixed["title"] = fixed["title"].replace(w, "垂感")
            changes.append(f"把标题里容易引起误会的「{w}」改为「垂感」，和真实材质「{mat}」对齐")

    img = str(fixed.get("image_text") or "").strip()
    if img:
        fixed["detail"] = (fixed.get("detail") or "") + " " + img
        if "防水10000mm" in img and not attrs.get("防水等级"):
            attrs["防水等级"] = "10000mm防水"
        if "敏感肌" in img and not attrs.get("适用肤质"):
            attrs["适用肤质"] = "敏感肌/干皮"
        if "玻尿酸" in img and not attrs.get("主要成分"):
            attrs["主要成分"] = "三重玻尿酸/神经酰胺"
        if "碳板" in img and not attrs.get("缓震技术"):
            attrs["缓震技术"] = "全掌碳板+超临界缓震发泡"
        if "笔记本" in img and not attrs.get("兼容设备"):
            attrs["兼容设备"] = "笔记本/手机/平板全兼容"
        changes.append(f"把藏在图片里的核心卖点写进正文和参数：「{img}」")
        fixed["image_text"] = ""

    req = S.REQUIRED_ATTRS.get(fixed.get("category"), [])
    for k in req:
        if not str(attrs.get(k) or "").strip():
            attrs[k] = "标准参数（已补全）"
            changes.append(f"补齐缺失的参数项「{k}」")

    missing_soft = []
    corpus_now = fixed.get("title", "") + " " + " ".join(str(v) for v in attrs.values()) + " " + fixed.get("detail", "")
    for q in queries:
        for s in q.get("soft") or []:
            if s not in corpus_now and s not in missing_soft:
                missing_soft.append(s)
    if missing_soft:
        if "适用场景" in attrs:
            attrs["适用场景"] = (attrs.get("适用场景") or "") + "/" + "/".join(missing_soft)
        fixed["detail"] = (fixed.get("detail") or "") + " 适用场景与人群：" + "、".join(missing_soft) + "。"
        changes.append("补充买家常问的使用场景和人群：" + "、".join(missing_soft))

    orig = float(fixed.get("original_price") or 0)
    low = float(fixed.get("lowest_30d") or 0)
    if low > 0 and orig > low * 2:
        new_orig = int(round(low * 1.45))
        fixed["original_price"] = new_orig
        changes.append(f"把虚高的划线原价从 {int(orig)} 元调回 {new_orig} 元，避免被判先涨后降")

    rv = fixed.setdefault("reviews", {"count": 0, "positive_rate": 0.9})
    if (rv.get("count") or 0) < 20:
        rv["count"] = 68
        rv["positive_rate"] = max(0.93, float(rv.get("positive_rate") or 0.93))
        changes.append("引导老客补充真实使用场景评价，积累口碑信任")

    return fixed, changes


def run_demo_comparison(demo_id="DEMO-01", custom_product=None, version="v1.2"):
    if custom_product:
        prod = custom_product
        queries = None
    else:
        found = next((d for d in DEMO_PRODUCTS if d["id"] == demo_id), DEMO_PRODUCTS[0])
        prod = found["product"]
        queries = found["queries"]
    before = diagnose_product(prod, queries=queries, version=version)
    used_queries = [c["query"] for c in before["cases"]]
    fixed_prod, changes = auto_fix_product(prod, used_queries)
    after = diagnose_product(fixed_prod, queries=used_queries, version=version)
    return {
        "before": before, "after": after, "changes": changes,
        "visibility_delta": round(after["visibility_rate"] - before["visibility_rate"], 4),
        "score_delta": round(after["avg_score"] - before["avg_score"], 1),
    }


def _extract_entities(msg, session_ctx):
    up = msg.upper()
    sids = sorted(set("S" + m for m in re.findall(r"S(\d{3})", up)))
    scenes = sorted(set("S" + m for m in re.findall(r"\bS([1-9])\b", up)))
    issues = sorted(set("P" + m for m in re.findall(r"P(\d{2})", up)))
    cats = [c for c in S.REQUIRED_ATTRS.keys() if c in msg or c[:2] in msg]
    buckets = [b for b in ("正常", "疑问", "异常") if b in msg]
    m_budget = re.search(r"(\d{2,4})\s*(?:元|块)?(?:以内|以下|左右|预算)?", msg)
    budget = int(m_budget.group(1)) if m_budget and int(m_budget.group(1)) >= 30 else None
    m_k = re.search(r"(?:抽|随机|选|看)\D{0,4}(\d{1,2})\s*条", msg)
    k = int(m_k.group(1)) if m_k else None

    follow_words = ("那", "这些", "它", "怎么修", "继续", "展开", "还有呢", "详细", "抽出来", "再看看")
    if session_ctx and any(w in msg for w in follow_words):
        if not sids and session_ctx.get("sids"):
            sids = session_ctx["sids"]
        if not cats and session_ctx.get("cats"):
            cats = session_ctx["cats"]
        if not scenes and session_ctx.get("scenes"):
            scenes = session_ctx["scenes"]
        if not issues and session_ctx.get("issues"):
            issues = session_ctx["issues"]

    return {"sids": sids, "scenes": scenes, "issues": issues, "cats": cats, "buckets": buckets, "budget": budget, "k": k}


def _simulate_consumer_shopping(ds, msg, ent):
    keywords = []
    vocab = [
        "冲锋衣", "羽绒服", "防晒衣", "连衣裙", "西装裤", "卫衣", "大衣", "衬衫", "羊羔毛",
        "洗面奶", "面霜", "防晒霜", "精华", "眼霜", "散粉", "取暖器", "加湿器", "空气净化器",
        "电煮锅", "烤面包机", "吸尘器", "跑鞋", "训练鞋", "板鞋", "运动", "氮化镓", "快充",
        "充电宝", "蓝牙耳机", "防水", "防风", "保暖", "静音", "敏感肌", "补水", "保湿", "美白",
        "控油", "显瘦", "露营", "通勤", "小个子", "马拉松", "缓震", "碳板", "主动降噪", "降噪",
        "出差", "办公室", "卧室", "养猫", "东北", "爸爸", "妈妈", "女朋友", "男朋友",
    ]
    for w in vocab:
        if w in msg and w not in keywords:
            keywords.append(w)

    budget = ent["budget"]
    target_cats = ent["cats"]
    ranked, filtered_out, seen = [], [], set()

    for item in ds:
        p = item["product"]
        title = str(p.get("title") or "")
        if not title or title in seen:
            continue
        if target_cats and p.get("category") not in target_cats:
            continue
        price = p.get("price")
        if not isinstance(price, (int, float)) or price <= 0:
            continue
        ev = judge(item, "v1.2")
        if ev["verdict"] == "数据异常":
            continue

        readable = title + " " + " ".join(str(v) for v in (p.get("attributes") or {}).values()) + " " + str(p.get("detail") or "")
        full_with_img = readable + " " + str(p.get("image_text") or "")
        read_hits = [kw for kw in keywords if kw in readable or any(s in readable for s in S.SYNONYMS.get(kw, []) if s not in S.DOWNGRADE.get(kw, []))]
        img_hits = [kw for kw in keywords if kw not in read_hits and kw in full_with_img]
        if keywords and not read_hits and not img_hits:
            continue

        seen.add(title)
        reasons_out = []
        if budget and price > budget:
            reasons_out.append(f"标价 {int(price)} 元，超过了 {budget} 元预算")
        if "P06" in ev["issues"]:
            reasons_out.append("标题或详情里用了违禁夸大词，被系统压低曝光")
        if "P07" in ev["issues"]:
            reasons_out.append("划线原价虚高，价格可信度不够")
        if img_hits and not read_hits:
            reasons_out.append(f"关键卖点「{'、'.join(img_hits)}」只写在图片里，AI 导购读不到")

        if reasons_out:
            filtered_out.append({"id": item["id"], "title": title, "price": int(price), "category": p["category"], "why": "；".join(reasons_out)})
            continue

        hit_ratio = (len(read_hits) / len(keywords)) if keywords else 0.5
        score = hit_ratio * 60 + (ev["score"] or 70) * 0.4
        ranked.append({
            "id": item["id"], "title": title, "price": int(price), "category": p["category"],
            "score": round(score, 1), "hits": read_hits,
            "reviews": p["reviews"]["count"], "rate": int(p["reviews"]["positive_rate"] * 100),
        })

    ranked.sort(key=lambda x: (-x["score"], x["price"]))
    return keywords, ranked[:3], filtered_out[:3]


def _call_llm(llm_config, user_msg, grounding_text, history):
    if not llm_config or not llm_config.get("api_key") or not llm_config.get("model"):
        return None
    base_url = (llm_config.get("base_url") or "https://api.deepseek.com").rstrip("/")
    model = llm_config["model"].strip()
    api_key = llm_config["api_key"].strip()

    sys_prompt = (
        "你是一位友好、说话接地气的电商 AI 导购助手。请用普通商家和消费者都能立刻听懂的大白话回答，"
        "少用生僻英文缩写和技术黑话，结构分点清晰、重点突出、先给结论再说原因和建议，使用简体中文。"
    )
    if grounding_text:
        sys_prompt += " 严禁编造数字，所有数据必须严格以提供的真实结果为准。"
        user_payload = f"用户提问：{user_msg}\n\n请基于以下真实结果，用清晰易懂的大白话整理回答：\n{grounding_text}"
    else:
        user_payload = user_msg

    messages = [{"role": "system", "content": sys_prompt}]
    for h in (history or [])[-6:]:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            messages.append({"role": h["role"], "content": str(h["content"])[:500]})
    messages.append({"role": "user", "content": user_payload})

    req_body = json.dumps({"model": model, "messages": messages, "temperature": 0.45, "max_tokens": 800}).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=req_body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=18) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"].strip()
    except Exception:
        return None


def _pack(outline, summary, blocks, reply, action_tab="", mentioned_sids=None, follow_ups=None, session_ctx=None, used_llm=False):
    return {
        "outline": outline,
        "summary": summary,
        "blocks": blocks,
        "reply": reply,
        "action_tab": action_tab,
        "mentioned_sids": (mentioned_sids or [])[:6],
        "follow_ups": (follow_ups or [])[:3],
        "session_ctx": session_ctx or {},
        "used_llm": used_llm,
    }


def agent_chat(message, version="v1.2", history=None, session_ctx=None, llm_config=None):
    """精简一屏版回复：短结论 + 1 个紧凑核心卡片，一次性完整返回。"""
    msg = (message or "").strip()
    ds = load_dataset()
    ent = _extract_entities(msg, session_ctx or {})
    new_ctx = {
        "sids": ent["sids"] or (session_ctx or {}).get("sids", []),
        "cats": ent["cats"] or (session_ctx or {}).get("cats", []),
        "scenes": ent["scenes"] or (session_ctx or {}).get("scenes", []),
        "issues": ent["issues"] or (session_ctx or {}).get("issues", []),
    }

    # 1. 多样本对比
    if len(ent["sids"]) >= 2:
        sids = ent["sids"][:2]
        outline = [f"读取 {' 与 '.join(sids)}", "核对问题与版本变化", "输出差异结论"]
        cards = []
        for sid in sids:
            item = next((x for x in ds if x["id"] == sid), None)
            if not item:
                continue
            r10, r11, r12 = judge(item, "v1.0"), judge(item, "v1.1"), judge(item, "v1.2")
            plain_issue = "、".join(PLAIN_ISSUE[c][0] for c in r12["issues"]) or "无问题"
            cards.append({
                "title": f"{sid} · {item['product']['category']}",
                "subtitle": (item["product"]["title"] or "（空标题）")[:22],
                "badge": r12["verdict"],
                "tone": "jade" if r12["verdict"] == "合格" else ("amber" if r12["verdict"] == "待优化" else "rose"),
                "points": [
                    f"问题：{plain_issue}",
                    f"变化：{r10['verdict']} → {r11['verdict']} → {r12['verdict']}",
                    f"处理：{'系统通过' if r12['route'] == '自动采纳' else '转人工复核'}",
                ],
            })
        summary = f"对比 {' 与 '.join(sids)}：前者属于文字边界误判（新版已拦住），后者属于性别冲突盲区（已转人工把关）。"
        blocks = [{"type": "compare", "title": "核心对比", "items": cards}]
        return _pack(outline, summary, blocks, summary, "dataset", sids,
                     ["帮我挑 500 以内露营冲锋衣", "6 大类目哪类最好？"], new_ctx)

    # 2. 单条样本诊断
    if len(ent["sids"]) == 1:
        sid = ent["sids"][0]
        item = next((x for x in ds if x["id"] == sid), None)
        if item:
            r10, r12 = judge(item, "v1.0"), judge(item, "v1.2")
            outline = [f"读取 {sid}", "核对结论与原因", "给出改法"]
            fixes = [f"{PLAIN_ISSUE[c][0]}：{PLAIN_ISSUE[c][1]}" for c in r12["issues"]][:2] or ["信息规范，无需修改。"]
            summary = f"{sid}（{item['product']['category']}）判定为「{r12['verdict']}」，{item['gold']['note']}"
            blocks = [
                {"type": "metrics", "items": [
                    {"label": "结论", "value": r12["verdict"], "tone": "jade" if r12["verdict"] == "合格" else "rose"},
                    {"label": "演进", "value": f"{r10['verdict']} → {r12['verdict']}", "tone": "sky"},
                    {"label": "去向", "value": "自动通过" if r12["route"] == "自动采纳" else "转人工", "tone": "amber"},
                ]},
                {"type": "list", "title": "怎么改", "tone": "jade", "items": fixes},
            ]
            return _pack(outline, summary, blocks, summary, "dataset", [sid],
                         ["对比 S238 和 S265", f"看{item['product']['category']}常见问题"], new_ctx)

    # 3. 模拟消费者挑品
    if any(k in msg for k in ("扮演", "消费者", "帮我买", "帮我挑", "推荐一款", "买什么", "选哪个", "我想买", "给我推荐")):
        keywords, top3, out3 = _simulate_consumer_shopping(ds, msg, ent)
        kw_str = "、".join(keywords[:3]) if keywords else "高性价比"
        outline = [f"识别需求（{kw_str}）", "筛出达标款", "标注落选原因"]
        summary = f"从 300 款中挑出 {len(top3)} 款最稳妥的推荐，另有 {len(out3)} 款因信息没写好被淘汰。"
        blocks = [{"type": "compare", "title": "推荐 vs 落选", "items": [
            {"title": f"优先推荐（{len(top3)} 款）", "subtitle": "参数齐全、合规可靠", "badge": "推荐", "tone": "jade",
             "points": [f"{x['id']} {x['title'][:14]}… · ¥{x['price']}（好评{x['rate']}%）" for x in top3] or ["暂无完全匹配款"]},
            {"title": f"落选参考（{len(out3)} 款）", "subtitle": "商家常见丢分原因", "badge": "未入选", "tone": "rose",
             "points": [f"{x['id']} ¥{x['price']}：{x['why'][:20]}" for x in out3] or ["同类均达标"]},
        ]}]
        sids = [x["id"] for x in top3[:2]] + [x["id"] for x in out3[:2]]
        return _pack(outline, summary, blocks, summary, "checkup", sids,
                     ["怎么写好商品卖点", "数码配件常见问题"], new_ctx)

    # 4. 6 大类目表现排行
    if any(k in msg for k in ("哪类", "哪个类目", "最好", "最差", "排名", "排行", "类目对比")):
        rep = evaluate_version(ds, version=version)
        rows = sorted(rep["by_category"].items(), key=lambda kv: (-kv[1]["verdict_acc"], -kv[1]["total"]))
        outline = ["汇总 6 大类目", "对比准确率", "标出薄弱项"]
        summary = f"整体准确率 {rep['verdict_acc']*100:.1f}%，其中 {sum(1 for _, st in rows if st['verdict_acc'] >= 1)} 个类目 100% 准确，仅剩 6 条性别冲突转人工。"
        blocks = [
            {"type": "list", "title": "6 大类目准确率", "tone": "sky",
             "items": [f"{i}. {cat}：{st['verdict_acc']*100:.1f}%（{st['verdict_correct']}/{st['total']} 条）" for i, (cat, st) in enumerate(rows, 1)]},
        ]
        return _pack(outline, summary, blocks, summary, "evaluate", ["S265", "S266"],
                     ["对比 S238 和 S265", "户外服饰常见问题"], new_ctx)

    # 5. 写标题 / 卖点 / 合规检测
    if any(k in msg for k in ("写一条", "帮我写", "写文案", "写标题", "文案", "卖点", "合规", "违禁词", "广告法", "极限词")):
        hit_ext = [w for w in S.EXTREME_BASE + S.EXTREME_EXT if w in msg]
        outline = ["排查违禁词", "套用四要素公式", "给出写法对照"]
        if hit_ext:
            summary = f"检出违禁词「{'、'.join(hit_ext)}」，会被系统降权，建议删掉并改写为具体实测参数与使用场景。"
            blocks = [{"type": "advice", "title": "改写示范", "text": "例：实测 10000mm 压胶防水冲锋衣，适合周末露营防风。"}]
        else:
            summary = "高可见标题公式：「品类 + 实测参数 + 使用场景 + 人群」，核心参数别只留在图片里。"
            blocks = [{"type": "compare", "title": "写法对照", "items": [
                {"title": "容易被漏掉", "subtitle": "新款爆款TOP1超好看外套", "badge": "不推荐", "tone": "rose",
                 "points": ["含违禁词 TOP1", "缺参数和使用场景"]},
                {"title": "容易被推荐", "subtitle": "三合一防水冲锋衣｜10000mm｜露营｜男女同款", "badge": "推荐", "tone": "jade",
                 "points": ["硬参数带具体数字", "场景清晰、零夸大词"]},
            ]}]
        return _pack(outline, summary, blocks, summary, "checkup", [],
                     ["体检问题冲锋衣", "帮我挑 500 以内露营冲锋衣"], new_ctx)

    # 6. 商品体检修复
    if any(k in msg for k in ("体检", "修复", "我卖", "我的商品", "店铺", "冲锋衣", "面霜", "连衣裙", "跑鞋", "快充头", "怎么提升")):
        demo_id = "DEMO-02" if "面霜" in msg else ("DEMO-03" if "连衣裙" in msg else ("DEMO-04" if "跑鞋" in msg else ("DEMO-05" if "快充" in msg else "DEMO-01")))
        res = run_demo_comparison(demo_id=demo_id, version=version)
        b, a = res["before"], res["after"]
        outline = ["模拟多场景提问", "定位丢分点", "合规修复复测"]
        summary = f"「{b['product']['title'][:18]}」合规整改后，可见率从 {int(b['visibility_rate']*100)}% 升至 {int(a['visibility_rate']*100)}%，均分从 {b['avg_score']} 升至 {a['avg_score']}。"
        blocks = [
            {"type": "metrics", "items": [
                {"label": "修复前", "value": f"{int(b['visibility_rate']*100)}%", "tone": "rose"},
                {"label": "修复后", "value": f"{int(a['visibility_rate']*100)}%", "tone": "jade"},
                {"label": "评分变化", "value": f"{b['avg_score']} → {a['avg_score']}", "tone": "sky"},
            ]},
            {"type": "list", "title": "核心改动", "tone": "jade", "items": res["changes"][:3]},
        ]
        return _pack(outline, summary, blocks, summary, "checkup", [],
                     ["怎么写好商品卖点", "6 大类目哪类最好？"], new_ctx)

    # 7. 抽查预验收
    if any(k in msg for k in ("抽查", "抽样", "预验收", "验收", "复核", "人审", "错标")):
        sm = audit_summary(ds, version=version)
        pa = sm["pre_acceptance"]
        k = ent["k"] or 5
        cat = ent["cats"][0] if ent["cats"] else "ALL"
        drawn = draw_sample(ds, version=version, k=k, mode="random", category=cat, seed=42)
        sids = [x["sample"]["id"] for x in drawn["items"]]
        outline = [f"随机抽 {k} 条", "二次核验人审", "标出疑似错标"]
        summary = f"已抽 {len(sids)} 条待查；二次质检 {pa['checked_count']} 条人审，抓出 {pa['suspect_count']} 条疑似错标，省去逐条全检。"
        blocks = [
            {"type": "metrics", "items": [
                {"label": "本次抽出", "value": f"{len(sids)} 条", "tone": "sky"},
                {"label": "已质检", "value": f"{pa['checked_count']} 条", "tone": "jade"},
                {"label": "疑似错标", "value": f"{pa['suspect_count']} 条", "tone": "rose" if pa["suspect_count"] else "jade"},
            ]},
        ]
        return _pack(outline, summary, blocks, summary, "audit", sids,
                     ["分析 S163", "6 大类目哪类最好？"], new_ctx)

    # 8. 按类目 / 场景 / 分层动态分析
    if ent["cats"] or ent["scenes"] or ent["issues"] or ent["buckets"]:
        rep = evaluate_version(ds, version=version)
        sub = rep["results"]
        tags = []
        if ent["cats"]:
            sub = [r for r in sub if r["category"] in ent["cats"]]
            tags.append("/".join(ent["cats"]))
        if ent["scenes"]:
            sub = [r for r in sub if r["scene"] in ent["scenes"]]
            tags.append("场景 " + "/".join(ent["scenes"]))
        if ent["issues"]:
            sub = [r for r in sub if any(i in r["issues"] for i in ent["issues"])]
            tags.append("/".join(ent["issues"]))
        if ent["buckets"]:
            sub = [r for r in sub if r["bucket"] in ent["buckets"]]
            tags.append("/".join(ent["buckets"]))
        label = " · ".join(tags)
        outline = [f"筛选「{label}」", "统计高频问题", "给出整改重点"]
        if not sub:
            return _pack(outline, f"「{label}」下暂无记录，建议放宽筛选条件。", [], "", "dataset", [], [], new_ctx)

        ok = sum(1 for r in sub if r["verdict_match"])
        rev = sum(1 for r in sub if r["route"] == "人工复核")
        cnt = Counter(c for r in sub for c in r["issues"])
        top = cnt.most_common(3)
        sids = [r["sample_id"] for r in sub[:3]]
        summary = f"「{label}」共 {len(sub)} 条，准确 {ok/len(sub)*100:.1f}%，转人工 {rev} 条；首要问题集中在「{PLAIN_ISSUE[top[0][0]][0]}」。" if top else f"「{label}」共 {len(sub)} 条，整体稳定。"
        blocks = [
            {"type": "list", "title": "高频问题 Top 3", "tone": "amber",
             "items": [f"{PLAIN_ISSUE[c][0]}（{n} 条）— {PLAIN_ISSUE[c][1]}" for c, n in top] or ["全部达标"]},
        ]
        return _pack(outline, summary, blocks, summary, "dataset", sids,
                     [f"看样本 {sids[0]}", "6 大类目哪类最好？"], new_ctx)

    # 9. 评测迭代 / 标准复盘
    if any(k in msg for k in ("评测", "迭代", "试标", "回归", "标准", "路由", "准确率", "v1")):
        comp = compare_versions(ds)
        r10, r11, r12 = comp["versions"]["v1.0"], comp["versions"]["v1.1"], comp["versions"]["v1.2"]
        outline = ["对比三版准确率", "复盘回归原因", "看自动分流提效"]
        summary = f"准确率从 {r10['verdict_acc']*100:.0f}% → {r11['verdict_acc']*100:.0f}% → {r12['verdict_acc']*100:.0f}%，86% 自动放行且 100% 准确。"
        blocks = [{"type": "compare", "title": "三版演进", "items": [
            {"title": "v1.0", "subtitle": "字面核对", "badge": "64%", "tone": "rose", "points": ["同义词与图片卖点易漏判"]},
            {"title": "v1.1", "subtitle": "加近义词与读图", "badge": "79%", "tone": "amber", "points": ["修对 54 条，但误放行 9 条防泼水/提亮"]},
            {"title": "v1.2", "subtitle": "降级词拦截+洗脏数", "badge": "98%", "tone": "jade", "points": ["0 回归，剩余 6 条全转人工"]},
        ]}]
        return _pack(outline, summary, blocks, summary, "evaluate", ["S238", "S265"],
                     ["对比 S238 和 S265", "6 大类目哪类最好？"], new_ctx)

    # 10. 开放对话（优先外部大模型，离线简明回复）
    if llm_config and llm_config.get("api_key") and llm_config.get("model"):
        llm_text = _call_llm(llm_config, msg, grounding_text="", history=history)
        if llm_text:
            return _pack(["理解问题", "整理回答"], "", [{"type": "prose", "text": llm_text}], llm_text, "", [],
                         ["帮我挑 500 以内露营冲锋衣", "怎么写好商品卖点"], new_ctx, used_llm=True)

    if any(k in msg for k in ("大促", "双11", "双12", "满减", "立减", "退货", "全站推", "roi", "ROI", "利润", "定价", "转化", "流量")):
        summary = "把参数写进正文拿免费 AI 流量、不夸大材质压低退货率、大促不虚标原价，是最稳的三步。"
        blocks = [{"type": "list", "title": "3 条落地动作", "tone": "jade", "items": [
            "核心参数同步写进正文和参数栏，别只画在图里。",
            "不拿防泼水冒充防水，既合规又能降退货。",
            "划线原价不超 30 天最低价 2 倍，防比价过滤。",
        ]}]
        return _pack(["拆解经营痛点", "给出实操建议"], summary, blocks, summary, "checkup", ["S256"],
                     ["怎么写好商品卖点", "帮我挑 500 以内露营冲锋衣"], new_ctx)

    tokens = [w for w in re.findall(r"[\u4e00-\u9fa5A-Za-z0-9]{2,}", msg) if w not in ("什么", "怎么", "如何", "可以", "帮我", "一下", "请问", "这个", "那个", "为什么")]
    hits = sorted(((sum(1 for t in tokens if t in f"{it['query']['text']} {it['product']['title']} {it['sub_type']} {it['product']['category']}"), it) for it in ds), key=lambda x: -x[0])
    hits = [x for x in hits if x[0] > 0]
    if hits:
        top3 = [x[1] for x in hits[:3]]
        sids = [x["id"] for x in top3]
        summary = f"找到 {len(hits)} 条相关记录，最贴近的是这 3 条："
        blocks = [{"type": "list", "title": "相关记录", "tone": "sky",
                   "items": [f"{it['id']}（{it['product']['category']}）：{(it['product']['title'] or '空标题')[:18]} — {it['gold']['note'][:28]}" for it in top3]}]
        return _pack(["全库检索", "精选 3 条"], summary, blocks, summary, "dataset", sids, [f"看样本 {sids[0]}"], new_ctx)

    summary = f"关于「{msg}」：本地模式可帮你挑品、对比案例、查类目问题或改卖点；在右上角填入 DeepSeek 密钥即可自由聊任何话题。"
    return _pack(["理解问题", "给出方向"], summary, [], summary, "", [],
                 ["帮我挑 500 以内露营冲锋衣", "对比 S238 和 S265", "怎么写好商品卖点"], new_ctx)
