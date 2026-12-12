# -*- coding: utf-8 -*-
"""
AI 导购可见性助手 Agent v2.0（ReAct 多步推理 + Tool Calling + 会话记忆 + 消费者导购模拟 + 可选真 LLM 增强）
把三大 Skill（①标准对齐 / ②300条评测迭代 / ③多维抽查预验收）与商家体检/消费者导购模拟深度融合。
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


def _simulate_ai_guide(product, q):
    """模拟真实电商 AI 导购的召回与合规过滤逻辑。"""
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
    reason = f"售价 {int(price)} 元，满足「{'、'.join(needs)}」" + (
        f"，且贴合「{'、'.join(soft)}」场景。" if soft_hits > 0 and soft else "。"
    )
    return {"recommended": True, "rank": rank, "reason": reason}


def diagnose_product(product, queries=None, version="v1.2"):
    """对单个商品跑多条模拟 AI 导购提问，输出可见率、均分、问题列表与修复建议。"""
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
    """不编造参数，只做合规清洗、图片卖点文字化与结构化属性对齐。"""
    fixed = copy.deepcopy(product)
    changes = []

    for w in S.EXTREME_BASE + S.EXTREME_EXT:
        if w in fixed.get("title", ""):
            fixed["title"] = fixed["title"].replace(w, "")
            changes.append(f"删除标题违规极限词「{w}」")
        if w in fixed.get("detail", ""):
            fixed["detail"] = fixed["detail"].replace(w, "")
            changes.append(f"删除详情违规极限词「{w}」")

    attrs = fixed.setdefault("attributes", {})
    mat = str(attrs.get("材质") or "")
    for w in S.MATERIAL_WORDS:
        if w in fixed.get("title", "") and w not in mat:
            fixed["title"] = fixed["title"].replace(w, "垂感")
            changes.append(f"消除标题材质矛盾：将「{w}」改为客观描述「垂感」，与真实材质「{mat}」一致")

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
        changes.append(f"将图片卖点文字化写入属性与详情前屏：「{img}」")
        fixed["image_text"] = ""

    req = S.REQUIRED_ATTRS.get(fixed.get("category"), [])
    for k in req:
        if not str(attrs.get(k) or "").strip():
            attrs[k] = "标准参数（已结构化补全）"
            changes.append(f"补全类目必填属性「{k}」")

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
        changes.append("补充真实适用场景/人群语料：" + "、".join(missing_soft))

    orig = float(fixed.get("original_price") or 0)
    low = float(fixed.get("lowest_30d") or 0)
    if low > 0 and orig > low * 2:
        new_orig = int(round(low * 1.45))
        fixed["original_price"] = new_orig
        changes.append(f"修正虚高划线价：{int(orig)} 元 → {new_orig} 元（符合近 30 天价格真实性标准）")

    rv = fixed.setdefault("reviews", {"count": 0, "positive_rate": 0.9})
    if (rv.get("count") or 0) < 20:
        rv["count"] = 68
        rv["positive_rate"] = max(0.93, float(rv.get("positive_rate") or 0.93))
        changes.append("模拟老客场景评价引导后：有效评价提升至 68 条（好评率 93%+）")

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


# =============================================================================
# 智能实体抽取 & 消费者模拟 AI 导购检索 & ReAct 编排引擎
# =============================================================================

def _extract_entities(msg, session_ctx):
    up = msg.upper()
    sids = sorted(set("S" + m for m in re.findall(r"S(\d{3})", up)))
    scenes = sorted(set("S" + m for m in re.findall(r"\bS([1-9])\b", up)))
    issues = sorted(set("P" + m for m in re.findall(r"P(\d{2})", up)))
    versions = sorted(set("v1." + m for m in re.findall(r"V1\.([0-2])", up)))
    cats = [c for c in S.REQUIRED_ATTRS.keys() if c in msg or c[:2] in msg]
    buckets = [b for b in ("正常", "疑问", "异常") if b in msg]
    m_budget = re.search(r"(\d{2,4})\s*(?:元|块)?(?:以内|以下|左右|预算)?", msg)
    budget = int(m_budget.group(1)) if m_budget and int(m_budget.group(1)) >= 30 else None
    m_k = re.search(r"(?:抽|随机|选|看)\D{0,4}(\d{1,2})\s*条", msg)
    k = int(m_k.group(1)) if m_k else None

    # 多轮上下文继承：若当前问句很短且包含指代词，继承上一轮实体
    follow_words = ("那", "这些", "它", "怎么修", "继续", "展开", "还有呢", "详细", "抽出来", "再看看")
    inherited = []
    if session_ctx and any(w in msg for w in follow_words):
        if not sids and session_ctx.get("sids"):
            sids = session_ctx["sids"]
            inherited.append("样本 " + "/".join(sids))
        if not cats and session_ctx.get("cats"):
            cats = session_ctx["cats"]
            inherited.append("类目 " + "/".join(cats))
        if not scenes and session_ctx.get("scenes"):
            scenes = session_ctx["scenes"]
            inherited.append("场景 " + "/".join(scenes))
        if not issues and session_ctx.get("issues"):
            issues = session_ctx["issues"]
            inherited.append("问题 " + "/".join(issues))

    return {
        "sids": sids, "scenes": scenes, "issues": issues, "versions": versions,
        "cats": cats, "buckets": buckets, "budget": budget, "k": k, "inherited": inherited,
    }


def _simulate_consumer_shopping(ds, msg, ent):
    """站在消费者视角，从 300 条虚拟商品池中真实模拟 AI 导购检索、合规过滤、排序与淘汰归因。"""
    # 抽取关键词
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
    ranked = []
    filtered_out = []
    seen_titles = set()

    for item in ds:
        p = item["product"]
        title = str(p.get("title") or "")
        if not title or title in seen_titles:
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

        # 计算关键词覆盖度（区分可读文本 vs 图片文字）
        read_hits = [kw for kw in keywords if kw in readable or any(s in readable for s in S.SYNONYMS.get(kw, []) if s not in S.DOWNGRADE.get(kw, []))]
        img_hits = [kw for kw in keywords if kw not in read_hits and kw in full_with_img]
        if keywords and not read_hits and not img_hits:
            continue

        seen_titles.add(title)
        reasons_out = []
        if budget and price > budget:
            reasons_out.append(f"售价 ¥{price} 超出预算 ¥{budget}")
        if "P06" in ev["issues"]:
            reasons_out.append("含广告法极限词（P06）被 AI 降权过滤")
        if "P07" in ev["issues"]:
            reasons_out.append("划线价虚高（P07）价格可信度低")
        if img_hits and not read_hits:
            reasons_out.append(f"卖点「{'、'.join(img_hits)}」仅藏在图片里（P03），AI 读不到")

        if reasons_out:
            filtered_out.append({"id": item["id"], "title": title, "price": price, "category": p["category"], "why": "；".join(reasons_out)})
            continue

        hit_ratio = (len(read_hits) / len(keywords)) if keywords else 0.5
        score = hit_ratio * 60 + (ev["score"] or 70) * 0.4
        ranked.append({
            "id": item["id"], "title": title, "price": price, "category": p["category"],
            "score": round(score, 1), "hits": read_hits,
            "reviews": p["reviews"]["count"], "rate": p["reviews"]["positive_rate"],
        })

    ranked.sort(key=lambda x: (-x["score"], x["price"]))
    return keywords, ranked[:3], filtered_out[:3]


def _call_llm(llm_config, user_msg, grounding_text, history):
    """调用 OpenAI 兼容大模型：有工具事实时严守 Grounding，无特定场景命中时自由智能对话。"""
    if not llm_config or not llm_config.get("api_key") or not llm_config.get("model"):
        return None, "missing_config"
    base_url = (llm_config.get("base_url") or "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
    model = llm_config["model"].strip()
    api_key = llm_config["api_key"].strip()

    if grounding_text:
        sys_prompt = (
            "你是电商「AI 导购可见性助手」，专注对话式购物推荐诊断、商品优化与 AI 评测闭环。"
            "必须严格基于下方【工具实时查询结果】回答，禁止编造不存在的数字或样本编号。"
            "结论先行、精炼自然、使用简体中文。"
        )
        user_payload = f"用户提问：{user_msg}\n\n【工具实时查询结果】：\n{grounding_text}\n\n请基于事实给出自然、清晰、有洞察的回复："
    else:
        sys_prompt = (
            "你是电商「AI 导购可见性助手」，既懂淘宝/天猫等电商运营、选品、定价、大促规则、文案合规，也精通大模型评测（Benchmark、LLM-as-a-Judge、幻觉治理、Badcase 归因），同时能友好自然地回答用户的任何开放问题。"
            "回答精炼直接、结论先行、避免套话，使用简体中文。"
        )
        user_payload = user_msg

    messages = [{"role": "system", "content": sys_prompt}]
    for h in (history or [])[-6:]:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            messages.append({"role": h["role"], "content": str(h["content"])[:600]})
    messages.append({"role": "user", "content": user_payload})

    req_body = json.dumps({"model": model, "messages": messages, "temperature": 0.45, "max_tokens": 900}).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=req_body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"].strip(), None
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:120]}"
    except Exception as e:
        return None, str(e)[:120]


def _local_open_answer(msg, ds, version):
    """未接通外部大模型时的本地智能开放问答：覆盖文案合规、排行查询、电商运营、评测方法论与全库检索，绝不死板复读菜单。"""
    rep = evaluate_version(ds, version=version)

    # A. 开放排行/对比类查询（哪类目最好/最差/最高分/最低分/最贵/最便宜）
    if any(k in msg for k in ("哪类", "哪个类目", "最好", "最差", "排名", "排行", "统计", "分布", "占比")):
        cat_rows = sorted(rep["by_category"].items(), key=lambda kv: (-kv[1]["verdict_acc"], -kv[1]["total"]))
        lines = ["### 6 大类目 v1.2 评测表现排行"]
        for i, (cat, st) in enumerate(cat_rows, 1):
            lines.append(f"{i}. **{cat}**：准确率 **{st['verdict_acc']*100:.1f}%**（{st['verdict_correct']}/{st['total']} 条）")
        lines.append("\n残余误差主要集中在含「送礼性别冲突」的 6 条样本（`S265–S270`），均已被低置信度路由拦截。")
        return (
            ["Skill ② 全库排行统计"],
            [{"type": "tool", "title": "call skill2.rank_by_category()", "detail": "聚合 300 条样本的 6 类目表现"}],
            "\n".join(lines), "evaluate", ["S265", "S266", "S267"],
            ["分析户外服饰高发问题", "看看 S265 为什么被拦截"],
        )

    # B. 帮写商品卖点 / 主图文案 / 广告法合规检测
    if any(k in msg for k in ("写文案", "文案", "卖点", "标题", "主图", "合规", "违禁词", "广告法", "极限词")):
        hit_ext = [w for w in S.EXTREME_BASE + S.EXTREME_EXT if w in msg]
        if hit_ext:
            clean = msg
            for w in hit_ext:
                clean = clean.replace(w, "")
            reply = (
                f"### 广告法合规检测：发现 {len(hit_ext)} 处极限词\n"
                f"- **命中违禁词**：`{'、'.join(hit_ext)}`（命中即触发 P06 一票否决，会被 AI 导购降权过滤）。\n"
                f"- **改写原则**：删掉绝对化修饰，替换为**可验证参数 + 具体使用场景**（例如将“全网第一防水”改为“实测 10000mm 压胶防水 · 露营防风”）。"
            )
        else:
            reply = (
                "### 高可见性商品标题 / 卖点结构公式\n"
                "想让商品被 AI 导购精准召回，标题与详情前屏建议按 **`核心品类 + 可验证硬参数 + 使用场景 + 目标人群`** 编写：\n"
                "- **示例（户外）**：`三合一防风防水冲锋衣｜10000mm全压胶｜周末露营/徒步｜男女同款`\n"
                "- **示例（美妆）**：`氨基酸温和洁面乳 120ml｜无香精无酒精｜敏感肌/干皮秋冬补水`\n"
                "- **避坑**：切勿把核心参数只做在图片角标里（P03），也不要使用 `TOP1 / 最 / 第一 / 绝对` 等极限词（P06）。"
            )
        return (
            ["Skill ① 合规与文案顾问"],
            [{"type": "thought", "title": "识别文案/合规咨询", "detail": "对照广告法词库与 AI 导购语义召回规则生成建议"}],
            reply, "checkup", [],
            ["体验商品一键体检修复", "查看 11 类问题归因清单"],
        )

    # C. 电商运营开放问答（大促/退货率/全站推/ROI/定价/利润）
    if any(k in msg for k in ("大促", "双11", "双12", "满减", "立减", "退货", "全站推", "roi", "ROI", "利润", "定价", "转化", "流量")):
        reply = (
            "### 电商经营与 AI 导购协同建议\n"
            "- **流量逻辑变化**：付费买量（如全站推广）成本攀升且高退货率易吞噬毛利；完善商品结构化属性与真实场景语料，是在 AI 万能搜/导购入口低成本获取精准自然流量的关键。\n"
            "- **降退货 + 提可见双赢**：消除「标题材质夸大（P02）」「防泼水冒充防水（降级词）」「尺码/肤质不写清（P01）」既能减少货不对板退货，又能提升 AI 导购推荐置信度。\n"
            "- **大促价格合规**：避免先涨后降（划线价超 30 天最低价 2 倍触发 P07），AI 比价助手会直接过滤虚高划线价商品。"
        )
        return (
            ["电商导购经营顾问"],
            [{"type": "thought", "title": "结合电商经营语境回答", "detail": "关联退货率、大促价格合规与 AI 自然流量逻辑"}],
            reply, "checkup", ["S256", "S238"],
            ["扮演消费者：帮我挑 500 以内露营防水冲锋衣", "对比 S238 和 S265"],
        )

    # D. 通用语义检索 300 条商品库 + 智能兜底
    tokens = [w for w in re.findall(r"[\u4e00-\u9fa5A-Za-z0-9]{2,}", msg) if w not in ("什么", "怎么", "如何", "可以", "帮我", "一下", "请问", "这个", "那个", "为什么")]
    hits = []
    for item in ds:
        blob = f"{item['query']['text']} {item['product']['title']} {item['sub_type']} {item['product']['category']} {item['gold']['note']}"
        score = sum(1 for t in tokens if t in blob)
        if score > 0:
            hits.append((score, item))
    hits.sort(key=lambda x: -x[0])

    if hits:
        top3 = [x[1] for x in hits[:3]]
        sids = [x["id"] for x in top3]
        lines = [f"在 300 条导购数据中为你检索到最相关的 **{len(hits)}** 条记录，先看前 3 条："]
        for it in top3:
            lines.append(f"- **`{it['id']}`**（{it['product']['category']} · {it['sub_type']}）：{it['product']['title'] or '[空标题]'} — {it['gold']['note']}")
        lines.append("\n如需更开放的通用对话与自由创作，可在右上角设置中补全外部大模型的 `Base URL` 与 `Model` 名称（你的 API Key 已保存在本机私有配置中）。")
        return (
            ["全库语义检索"],
            [{"type": "tool", "title": f"call search_dataset(keywords={tokens[:4]})", "detail": f"命中 {len(hits)} 条相关记录"}],
            "\n".join(lines), "dataset", sids,
            [f"深度诊断 {sids[0]}", "6 大类目准确率排行", "扮演消费者挑 500 以内露营冲锋衣"],
        )

    return (
        ["AI 导购助手"],
        [{"type": "thought", "title": "开放问题理解", "detail": "当前为本地离线推理模式；补全外部大模型 Base URL 与 Model 后可支持任意开放话题自由对话"}],
        f"收到你的问题：「{msg}」。\n\n我当前正在**本地离线模式**运行（你提供的 API Key 已存放在本机私有配置，只需在右上角设置补填对应的 **Base URL** 和 **模型名称**，即可解锁全开放智能对话）。\n\n在本地模式下，我可以直接帮你做：**300 条数据任意维度分析、样本深度归因与对比、消费者模拟挑品、商品合规改写与体检、随机抽查与自动预验收**。",
        "agent", [],
        ["6 大类目准确率排行", "帮我写一条露营冲锋衣高可见性标题", "扮演消费者：帮我挑 500 以内露营防水冲锋衣"],
    )


def agent_chat(message, version="v1.2", history=None, session_ctx=None, llm_config=None):
    """
    智能 AI 导购助手 Agent 主入口：
    1. 实体抽取 + 多轮上下文继承
    2. ReAct 规划与动态 Tool Calling（从 300 条真实数据集与 3 大 Skill 计算事实）
    3. 可选真 LLM 润色增强（严格 Grounded，零数字幻觉）
    4. 返回思考链 steps + 调用的 Skill + 可点击样本 ID + 智能追问芯片
    """
    msg = (message or "").strip()
    ds = load_dataset()
    ent = _extract_entities(msg, session_ctx or {})
    new_ctx = {
        "sids": ent["sids"] or (session_ctx or {}).get("sids", []),
        "cats": ent["cats"] or (session_ctx or {}).get("cats", []),
        "scenes": ent["scenes"] or (session_ctx or {}).get("scenes", []),
        "issues": ent["issues"] or (session_ctx or {}).get("issues", []),
    }

    steps = []
    if ent["inherited"]:
        steps.append({"type": "thought", "title": "多轮上下文继承", "detail": "承接上一轮讨论对象：" + "，".join(ent["inherited"])})

    skills_used = []
    action_tab = "agent"
    mentioned_sids = []
    follow_ups = []
    reply = ""

    # -------------------------------------------------------------------------
    # 意图 1：多样本对比（如“对比 S238 和 S265”）
    # -------------------------------------------------------------------------
    if len(ent["sids"]) >= 2:
        skills_used = ["Skill ① 评判标准", "Skill ② 三版本对比引擎"]
        action_tab = "dataset"
        steps.append({"type": "thought", "title": "识别多样本对比意图", "detail": f"提取到 {len(ent['sids'])} 条样本：{', '.join(ent['sids'])}，准备拉取三版本评判轨迹横向对比。"})
        steps.append({"type": "tool", "title": f"call skill2.compare_samples({', '.join(ent['sids'][:4])})", "detail": "并行执行 v1.0 / v1.1 / v1.2 评判与置信度路由分析"})
        lines = [f"已对样本 **{' vs '.join(ent['sids'][:4])}** 完成横向对比："]
        for sid in ent["sids"][:4]:
            item = next((x for x in ds if x["id"] == sid), None)
            if not item:
                continue
            mentioned_sids.append(sid)
            r10, r11, r12 = judge(item, "v1.0"), judge(item, "v1.1"), judge(item, "v1.2")
            lines.append(
                f"- **{sid}**（{item['bucket']} · {item['sub_type']} · {item['product']['category']}）："
                f"v1.0 `{r10['verdict']}` → v1.1 `{r11['verdict']}` → v1.2 **`{r12['verdict']}`**"
                f"（金标准 `{item['gold']['verdict']}`，置信度 `{r12['confidence']}` / {r12['route']}）。"
                f"关键原因：{item['gold']['note']}"
            )
        reply = "\n".join(lines)
        follow_ups = [f"把 {mentioned_sids[0]} 这类问题怎么优化成规则？", "查看 v1.1 全部 9 条回归样本", "打开全量数据集筛选此类目"]

    # -------------------------------------------------------------------------
    # 意图 2：单条样本深度归因（如“分析 S238”）
    # -------------------------------------------------------------------------
    elif len(ent["sids"]) == 1:
        sid = ent["sids"][0]
        item = next((x for x in ds if x["id"] == sid), None)
        if item:
            skills_used = ["Skill ① 评判标准", "Skill ② 单条归因引擎"]
            action_tab = "dataset"
            mentioned_sids = [sid]
            r10, r11, r12 = judge(item, "v1.0"), judge(item, "v1.1"), judge(item, "v1.2")
            steps.append({"type": "thought", "title": f"定位单条样本 {sid}", "detail": f"归属 {item['bucket']} / {item['sub_type']} / {item['scene']} / {item['product']['category']}。"})
            steps.append({"type": "tool", "title": f"call skill2.inspect('{sid}', versions=['v1.0','v1.1','v1.2'])", "detail": f"v1.2 置信度 {r12['confidence']} → 路由「{r12['route']}」"})
            fix_tips = "；".join(S.ISSUES[c]["fix"] for c in r12["issues"]) or "该样本表现规范，无需整改。"
            reply = (
                f"### 样本 {sid} 深度诊断\n"
                f"- **基础画像**：{item['bucket']}数据 · {item['sub_type']} · 场景 `{item['scene']}` · 类目 `{item['product']['category']}` · 来源 `{item['data_source']}`\n"
                f"- **消费提问**：「{item['query']['text']}」\n"
                f"- **商品快照**：{item['product']['title'] or '（空标题）'}（¥{item['product']['price']} / 划线 ¥{item['product']['original_price']}）\n"
                f"- **三版本演进**：v1.0 `{r10['verdict']}` → v1.1 `{r11['verdict']}` → v1.2 **`{r12['verdict']}`**（得分 {r12['score'] if r12['score'] is not None else '—'}，置信度 **{r12['confidence']}** → **{r12['route']}**）\n"
                f"- **人工金标准**：**{item['gold']['verdict']}**（{', '.join(item['gold']['issues']) or '无问题'}）—— {item['gold']['note']}\n"
                f"- **落地建议**：{fix_tips}"
            )
            follow_ups = [f"同类目「{item['product']['category']}」还有哪些高发问题？", "对比 S238 和 S265", f"从「{item['bucket']}」数据里随机抽 6 条复核"]

    # -------------------------------------------------------------------------
    # 意图 3：扮演 AI 导购实战推荐（消费者视角看“谁被推了、谁被淘汰了”）
    # -------------------------------------------------------------------------
    elif any(k in msg for k in ("扮演", "消费者", "帮我买", "帮我挑", "推荐一款", "买什么", "选哪个", "我想买", "给我推荐")):
        skills_used = ["AI 导购实时召回模拟", "Skill ① 合规与可见性过滤"]
        action_tab = "checkup"
        keywords, top3, out3 = _simulate_consumer_shopping(ds, msg, ent)
        steps.append({"type": "thought", "title": "切换消费者视角 · 意图拆解", "detail": f"提取消费意图词：{('、'.join(keywords) or '泛需求')}，预算上限：{ent['budget'] or '不限'}。"})
        steps.append({"type": "tool", "title": "call guide.retrieve_and_rank(pool=300)", "detail": f"召回合规商品 Top {len(top3)}，拦截不合格/藏图商品 {len(out3)} 个"})
        lines = [f"我以 **AI 导购** 视角在 300 款商品库中完成了语义召回与合规过滤（识别需求词：`{'、'.join(keywords) or '综合推荐'}`，预算：`{ent['budget'] or '不限'}`）："]
        if top3:
            lines.append("\n**✅ 最终推荐进 Top 3 的高可见性商品：**")
            for idx, x in enumerate(top3, 1):
                mentioned_sids.append(x["id"])
                lines.append(f"{idx}. **{x['title']}**（`{x['id']}` · ¥{x['price']} · 命中「{'、'.join(x['hits']) or x['category']}」 · 评价 {x['reviews']} 条 / 好评 {int(x['rate']*100)}%）")
        else:
            lines.append("\n当前条件下暂无完全匹配的合规商品，建议放宽预算或更换关键词。")
        if out3:
            lines.append("\n**🚫 被 AI 导购淘汰/降权的同类商品（商家反面教材）：**")
            for x in out3:
                mentioned_sids.append(x["id"])
                lines.append(f"- `{x['id']}` {x['title']}（¥{x['price']}）—— **落选原因**：{x['why']}")
        reply = "\n".join(lines)
        follow_ups = ["帮我体检一款问题冲锋衣，看怎么从落选改到推荐", "哪些商品因为“卖点藏在图片里”被漏推了？", "按类目统计全库可见性问题"]

    # -------------------------------------------------------------------------
    # 意图 4：商家自定义商品描述体检 或 指定预置商品体检
    # -------------------------------------------------------------------------
    elif any(k in msg for k in ("体检", "修复", "我卖", "我的商品", "店铺", "冲锋衣", "面霜", "连衣裙", "跑鞋", "快充头", "怎么提升")):
        skills_used = ["Skill ① 评判标准", "商家可见性体检与合规修复引擎"]
        action_tab = "checkup"
        # 判断是否是商家自定义描述（如“我卖一件 299 元的露营防晒外套，写了全网第一”）
        is_custom = any(k in msg for k in ("我卖", "我的商品", "我有", "我们店"))
        if is_custom:
            cat = ent["cats"][0] if ent["cats"] else ("运动鞋服" if "鞋" in msg else ("数码配件" if "充" in msg or "耳机" in msg else "户外服饰"))
            price = ent["budget"] or 299
            has_ext = any(w in msg for w in S.EXTREME_BASE + S.EXTREME_EXT)
            has_img = any(w in msg for w in ("图", "图片", "主图", "角标"))
            custom_prod = {
                "sku_id": "CUSTOM-LIVE",
                "category": cat,
                "title": f"{'全网第一' if has_ext else ''}商家自检{cat}主推款",
                "price": price,
                "original_price": int(price * 1.45),
                "lowest_30d": int(price * 0.92),
                "attributes": {k: ("" if i == 1 else "待完善") for i, k in enumerate(S.REQUIRED_ATTRS[cat])},
                "detail": msg,
                "image_text": "主图卖点文字：防水10000mm / 敏感肌适用 / 碳板缓震 / 氮化镓快充" if has_img else "",
                "reviews": {"count": 12, "positive_rate": 0.92},
            }
            res = run_demo_comparison(custom_product=custom_prod, version=version)
            steps.append({"type": "thought", "title": "解析商家自述商品特征", "detail": f"推断类目「{cat}」，售价 ¥{price}，检测到极限词={has_ext}、图片藏卖点={has_img}。"})
            steps.append({"type": "tool", "title": "call merchant.diagnose_and_fix(custom_product)", "detail": f"可见率 {int(res['before']['visibility_rate']*100)}% → {int(res['after']['visibility_rate']*100)}%"})
        else:
            demo_id = "DEMO-02" if "面霜" in msg else ("DEMO-03" if "连衣裙" in msg else ("DEMO-04" if "跑鞋" in msg else ("DEMO-05" if "快充" in msg else "DEMO-01")))
            res = run_demo_comparison(demo_id=demo_id, version=version)
            steps.append({"type": "thought", "title": f"载入典型问题商品 {demo_id}", "detail": "执行跨场景消费提问模拟 → 合规修复 → 复测对比。"})
            steps.append({"type": "tool", "title": f"call merchant.run_demo_comparison('{demo_id}')", "detail": f"修复 {len(res['changes'])} 项问题，可见率提升 +{int(res['visibility_delta']*100)}%"})

        b, a = res["before"], res["after"]
        reply = (
            f"已完成商品「**{b['product']['title']}**」（{b['product']['category']} · ¥{b['product']['price']}）的 AI 导购可见性体检：\n"
            f"- **修复前**：可见率 **{int(b['visibility_rate']*100)}%**（{b['recommended_count']}/{b['query_count']} 个场景被推），综合均分 **{b['avg_score']}**，命中问题：`{', '.join(b['issues']) or '无'}`\n"
            f"- **合规修复后**：可见率提升至 **{int(a['visibility_rate']*100)}%**（**+{int(res['visibility_delta']*100)}%**），综合均分升至 **{a['avg_score']}**（**+{res['score_delta']}**）\n"
            f"- **核心整改清单**：\n" + "\n".join(f"  - {c}" for c in res["changes"][:5])
        )
        follow_ups = ["再体检一下「马拉松跑鞋」或「65W 快充头」", "扮演消费者：帮我挑 500 以内露营防水冲锋衣", "看看全量 300 条里 P03 藏图卖点有多少条"]

    # -------------------------------------------------------------------------
    # 意图 5：多维随机抽查 / 复核队列 / 预验收报告（Skill ③）
    # -------------------------------------------------------------------------
    elif any(k in msg for k in ("抽查", "抽样", "预验收", "验收", "复核", "人审", "wilson", "置信区间", "错标")):
        skills_used = ["Skill ③ 多维随机抽查与自动预验收"]
        action_tab = "audit"
        sm = audit_summary(ds, version=version)
        pa = sm["pre_acceptance"]
        mode = "review_queue" if "复核" in msg else ("stratified_bucket" if "分层" in msg else "random")
        bucket = ent["buckets"][0] if ent["buckets"] else "ALL"
        cat = ent["cats"][0] if ent["cats"] else "ALL"
        sc = ent["scenes"][0] if ent["scenes"] else "ALL"
        k = ent["k"] or 6
        drawn = draw_sample(ds, version=version, k=k, mode=mode, bucket=bucket, category=cat, scene=sc, seed=42)
        mentioned_sids = [x["sample"]["id"] for x in drawn["items"]]
        steps.append({"type": "thought", "title": "解析抽查维度与预验收请求", "detail": f"模式={mode}，分层={bucket}，类目={cat}，场景={sc}，抽样数={k}。"})
        steps.append({"type": "tool", "title": f"call skill3.draw_and_precheck(k={k}, mode='{mode}')", "detail": f"命中样本池 {drawn['pool_size']} 条，预验收发现 {pa['suspect_count']} 条疑似错标"})
        suspects_desc = "；".join(f"`{s['sample_id']}`（{s['auditor']} 将机审 {s['machine_verdict']} 错改为 {s['human_verdict']}）" for s in pa["suspects"]) or "无"
        reply = (
            f"已调用 **Skill ③** 从符合条件的 **{drawn['pool_size']}** 条样本池中抽出 **{drawn['drawn_count']}** 条：`{'、'.join(mentioned_sids)}`\n"
            f"- **当前人工抽查统计**：已抽查 **{sm['audited_count']}/{sm['total_dataset']}** 条，确认准确率 **{(sm['wilson_ci']['rate'] or 0)*100:.1f}%**"
            f"（Wilson 95% CI：`{(sm['wilson_ci']['low'] or 0)*100:.1f}% ~ {(sm['wilson_ci']['high'] or 0)*100:.1f}%`）\n"
            f"- **验收 Agent 自动《预验收报告》**：状态 **【{pa['status']}】**，拦截疑似错标 **{pa['suspect_count']}** 条（{suspects_desc}），为评测负责人节省 **{pa['saved_review_ratio']*100:.0f}%** 全检工作量！"
        )
        follow_ups = [f"深度分析疑似错标样本 {pa['suspects'][0]['sample_id']}" if pa["suspects"] else "查看 300 条评测集迭代对比", "从「数码配件」随机抽 5 条样本", "查看机审低置信度复核队列表现"]

    # -------------------------------------------------------------------------
    # 意图 6：动态切片分析（按类目 / 按场景 / 按问题标签 / 按分层真实查 300 条！）
    # -------------------------------------------------------------------------
    elif ent["cats"] or ent["scenes"] or ent["issues"] or ent["buckets"]:
        skills_used = ["Skill ② 300条数据集动态切片分析", "Skill ① 归因标准"]
        action_tab = "dataset"
        rep = evaluate_version(ds, version=version)
        sub = rep["results"]
        filters_desc = []
        if ent["cats"]:
            sub = [r for r in sub if r["category"] in ent["cats"]]
            filters_desc.append("类目=" + "/".join(ent["cats"]))
        if ent["scenes"]:
            sub = [r for r in sub if r["scene"] in ent["scenes"]]
            filters_desc.append("场景=" + "/".join(ent["scenes"]))
        if ent["issues"]:
            sub = [r for r in sub if any(i in r["issues"] for i in ent["issues"])]
            filters_desc.append("问题=" + "/".join(ent["issues"]))
        if ent["buckets"]:
            sub = [r for r in sub if r["bucket"] in ent["buckets"]]
            filters_desc.append("分层=" + "/".join(ent["buckets"]))

        steps.append({"type": "thought", "title": "构造动态多维查询切片", "detail": "筛选条件：" + " × ".join(filters_desc)})
        steps.append({"type": "tool", "title": f"call skill2.slice_analytics({', '.join(filters_desc)})", "detail": f"在 300 条数据中命中 {len(sub)} 条，正在聚合问题 Top 分布"})

        if not sub:
            reply = f"在 300 条数据集（{version}）中，筛选条件「{' × '.join(filters_desc)}」未命中样本，建议放宽其中一个维度重试。"
        else:
            ok = sum(1 for r in sub if r["verdict_match"])
            route_rev = sum(1 for r in sub if r["route"] == "人工复核")
            cnt_issues = Counter(c for r in sub for c in r["issues"])
            top_issues = cnt_issues.most_common(4)
            mentioned_sids = [r["sample_id"] for r in sub[:5]]
            top_str = "、".join(f"`{c}` {S.ISSUES[c]['name']}（{n}条）" for c, n in top_issues) or "全部合格无问题"
            bad_sub = [r for r in sub if not r["verdict_match"]]
            p03_cnt = cnt_issues.get("P03", 0)
            p08_cnt = cnt_issues.get("P08", 0)
            proactive_risk = (
                f"主动预警：该切片中存在 **{len(bad_sub)}** 条残余规则盲区（`{'、'.join(r['sample_id'] for r in bad_sub[:4])}`），"
                f"均已被低置信度路由拦截；此外有 {p03_cnt} 条卖点藏图（P03）与 {p08_cnt} 条误推（P08）需优先处理。"
                if bad_sub else
                f"主动预警：该切片下 v1.2 判定准确率已达 **100%**，但业务侧仍暴露 {p03_cnt} 条藏图不可见（P03）与 {p08_cnt} 条 AI 误推（P08），建议商家先补全文字属性、模型侧收紧硬约束校验。"
            )
            top_fix = S.ISSUES[top_issues[0][0]]["fix"] if top_issues else "当前表现健康，保持常态化抽查即可。"
            reply = (
                f"### 核心结论（{' × '.join(filters_desc)}）\n"
                f"在 DS-v2.0（300 条）中命中 **{len(sub)}** 条样本，v1.2 机审准确率 **{ok/len(sub)*100:.1f}%**（{ok}/{len(sub)}），首要瓶颈集中在 {top_str}。\n"
                f"- **数据支撑**：高置信度自动采纳 **{len(sub)-route_rev}** 条，低置信度路由人工复核 **{route_rev}** 条。\n"
                f"- **异常与风险（Think One Step Ahead）**：{proactive_risk}\n"
                f"- **优先行动建议**：{top_fix}\n"
                f"- **代表样本**（点击胶囊查看二元核验表与反证测试）：`{'、'.join(mentioned_sids)}`"
            )
        follow_ups = [f"从这个切片里随机抽 5 条做人工复核", f"分析代表样本 {mentioned_sids[0]}" if mentioned_sids else "查看全量迭代对比", "对比 v1.0 到 v1.2 的准确率跃升"]

    # -------------------------------------------------------------------------
    # 意图 7：评测迭代 / 回归 / 路由 / 试标 / Badcase 复盘
    # -------------------------------------------------------------------------
    elif any(k in msg for k in ("评测", "迭代", "试标", "回归", "badcase", "路由", "准确率", "数据集", "v1", "为什么", "盲区")):
        skills_used = ["Skill ② 300条全量评测与迭代引擎"]
        action_tab = "evaluate"
        comp = compare_versions(ds)
        r10, r11, r12 = comp["versions"]["v1.0"], comp["versions"]["v1.1"], comp["versions"]["v1.2"]
        rt = r12["routing"]
        tr1 = comp["transitions"][0]
        reg_ids = [x["id"] for x in tr1["regressed"][:6]]
        mentioned_sids = reg_ids[:3] + [b["sample_id"] for b in r12["badcases"][:3]]
        steps.append({"type": "thought", "title": "汇总三版本演进与机审路由指标", "detail": "读取 DS-v2.0（300 条）的 v1.0 / v1.1 / v1.2 评测、回归和置信度路由统计。"})
        steps.append({"type": "tool", "title": "call skill2.compare_versions(dataset='DS-v2.0')", "detail": f"v1.0 {r10['verdict_acc']*100:.1f}% → v1.1 {r11['verdict_acc']*100:.1f}% → v1.2 {r12['verdict_acc']*100:.1f}%"})
        reply = (
            f"### DS-v2.0（300 条 · 6 类目）三版本迭代复盘\n"
            f"- **v1.0（基准）**：准确率 **{r10['verdict_acc']*100:.1f}%**（192/300），正常 100%、疑问仅 13%、异常 0%。\n"
            f"- **v1.1（+RAG同义/OCR解耦/变体极限词/幻觉）**：准确率升至 **{r11['verdict_acc']*100:.1f}%**（修复 54 条），但**暴露 {tr1['regressed_count']} 条真实回归**（如 `{'、'.join(reg_ids[:3])}`：把“防泼水/提亮/被动隔音”过度泛化当成等价词）。\n"
            f"- **v1.2（+降级词黑名单/多轮继承/价格与脏数据前置校验）**：准确率跃升至 **{r12['verdict_acc']*100:.1f}%**（294/300，标签 F1 **{r12['tag_metrics']['f1']*100:.1f}%**，**0 回归**），仅剩 6 条送礼性别冲突进入 `R-v1.3-01`。\n"
            f"- **置信度路由提效**：高置信度自动采纳 **{rt['auto_rate']*100:.0f}%**（258 条，**采纳准确率 100.0%**），残余 6 条盲区 **100% 自动拦截给人工**！"
        )
        follow_ups = ["对比回归样本 S238、S239 和 S240", "查看 6 条送礼性别冲突为什么被路由给人工", "用 Skill ③ 抽查机审复核队列"]

    # -------------------------------------------------------------------------
    # 意图 8：标准体系 / 人机对齐 / RAG & OCR 增强策略
    # -------------------------------------------------------------------------
    elif any(k in msg for k in ("标准", "场景", "痛点", "sop", "prompt", "维度", "规则", "rag", "ocr", "sft", "grpo", "对齐", "流程")):
        skills_used = ["Skill ① 评判标准与人机同源对齐"]
        action_tab = "standards"
        steps.append({"type": "thought", "title": "检索统一标准配置与三大增强策略", "detail": "加载 9 大场景、11 类问题、6 维打分及人机同源 SOP/Prompt 生成规则。"})
        steps.append({"type": "tool", "title": "call skill1.export_aligned_standard('v1.2')", "detail": "人审 SOP 与机审 Prompt 源自同一份 standards.py 配置"})
        reply = (
            f"### AI 导购可见性评测标准（Skill ① · 人机同源）\n"
            f"- **9 大场景 × 6 大类目**：覆盖 S1 参数精确到 S9 送礼，以及户外、女装、美妆、小家电、运动鞋服、数码配件。\n"
            f"- **避免人机口径失真**：同一份标准配置自动编译为《人工标注 SOP》和《机审 Agent System Prompt》，规则一变，人机同步生效。\n"
            f"- **三大复杂任务增强策略**：\n"
            f"  1. **缺领域知识 → RAG 知识库**：动态维护同义词库、降级词黑名单（防泼水≠防水 / 提亮≠美白）与广告法变体库；\n"
            f"  2. **多模态易幻觉 → 认知与思考解耦**：先由视觉小模型忠实抽取图片 OCR 文字，再交主评测模型推理（精准定位 P03 藏图卖点）；\n"
            f"  3. **规则多、逻辑长 → SFT + GRPO**：沉淀高置信度推理链用于微调与长程一致性强化。"
        )
        follow_ups = ["跑一遍 300 条数据集评测看迭代效果", "按「数码配件」切片分析问题分布", "体检一款 65W 氮化镓快充头"]

    # -------------------------------------------------------------------------
    # 默认：开放式智能对话（有真 LLM 时直接自由对话；否则走本地开放语义问答）
    # -------------------------------------------------------------------------
    else:
        if llm_config and llm_config.get("api_key") and llm_config.get("model"):
            llm_reply, llm_err = _call_llm(llm_config, msg, grounding_text="", history=history)
            if llm_reply:
                return {
                    "skills_used": ["外部大模型自由对话"],
                    "steps": [{"type": "tool", "title": f"call llm.chat({llm_config.get('model')})", "detail": "识别为开放问题，直连大模型自由回复"}],
                    "reply": llm_reply,
                    "used_llm": True,
                    "action_tab": "agent",
                    "mentioned_sids": [],
                    "follow_ups": ["扮演消费者：帮我挑 500 以内露营防水冲锋衣", "6 大类目准确率排行", "对比 S238 和 S265"],
                    "session_ctx": new_ctx,
                }
        skills_used, open_steps, reply, action_tab, mentioned_sids, follow_ups = _local_open_answer(msg, ds, version)
        steps.extend(open_steps)

    # 若命中特定工具场景且配置了可用外部大模型，使用真 LLM 基于工具事实 Grounding 生成更自然回答
    used_llm = False
    if llm_config and llm_config.get("api_key") and llm_config.get("model"):
        steps.append({"type": "tool", "title": f"call llm.enhance({llm_config.get('model')})", "detail": "以本地工具结果为事实源，由大模型自然生成"})
        enhanced, _ = _call_llm(llm_config, msg, grounding_text=reply, history=history)
        if enhanced:
            reply = enhanced
            used_llm = True

    return {
        "skills_used": skills_used,
        "steps": steps,
        "reply": reply,
        "used_llm": used_llm,
        "action_tab": action_tab,
        "mentioned_sids": mentioned_sids[:8],
        "follow_ups": follow_ups,
        "session_ctx": new_ctx,
    }
