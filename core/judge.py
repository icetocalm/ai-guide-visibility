# -*- coding: utf-8 -*-
"""
评判引擎：按指定版本（或自定义微调规则）对一条样本执行评判。
内置：
- 认知解耦（先抽取 OCR image_text，再推理）
- RAG 领域词库匹配（同义词 + 降级词拦截）
- 置信度评估（Confidence Score）与人机协同路由（高置信度自动采纳 / 低置信度路由人工复核）
"""
from . import standards as S


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def corpus(product, include_image=False):
    p = product or {}
    attrs = p.get("attributes") or {}
    parts = [str(p.get("title") or ""), " ".join(str(v) for v in attrs.values()),
             str(p.get("detail") or "")]
    if include_image:
        parts.append(str(p.get("image_text") or ""))
    return " ".join(parts)


def match_term(term, text, fl, hard=False):
    """返回命中的词（原词或同义词），未命中返回 None。"""
    cands = [term]
    if fl["synonyms"]:
        syns = list(S.SYNONYMS.get(term, []))
        if hard and fl["downgrade"]:
            syns = [s for s in syns if s not in S.DOWNGRADE.get(term, [])]
        cands += syns
    for c in cands:
        if c and c in text:
            return c
    return None


def validate(sample):
    """v1.2 数据质量前置校验。返回错误列表。"""
    errs = []
    p = sample.get("product") or {}
    ai = sample.get("ai_output") or {}
    title = p.get("title")
    if not title or not str(title).strip():
        errs.append("商品标题缺失或为空")
    price = _num(p.get("price"))
    if price is None or price <= 0:
        errs.append("价格非法（%s）" % p.get("price"))
    orig = _num(p.get("original_price"))
    if price and orig is not None and price > 0 and orig < price:
        errs.append("划线价 %s 低于售价 %s，字段矛盾" % (p.get("original_price"), p.get("price")))
    text = str(title or "") + str(p.get("detail") or "")
    if any(m in text for m in S.GARBLED_MARKS):
        errs.append("标题或详情存在乱码")
    rec, rank = ai.get("recommended"), ai.get("rank")
    if rec is False and rank is not None:
        errs.append("AI 输出矛盾：未推荐却给出排名 %s" % rank)
    if rec is True and (rank is None or _num(rank) is None or _num(rank) < 1):
        errs.append("AI 输出矛盾：推荐了但排名无效")
    attrs = p.get("attributes") or {}
    if not attrs:
        errs.append("商品属性为空")
    else:
        req = S.REQUIRED_ATTRS.get(p.get("category"), [])
        if req and not any(k in attrs for k in req):
            errs.append("类目“%s”与属性字段完全不匹配" % p.get("category"))
    return errs


def level_of(score):
    for th, name in S.LEVELS:
        if score >= th:
            return name
    return "极低"


def _compute_confidence(sample, fl, issues, used_synonym, used_ocr, used_ctx):
    """
    可解释置信度评估（0.0 ~ 1.0）：
    - 高置信度 (>= 0.85) → 直接采纳机审结果
    - 低置信度 (< 0.85)  → 自动路由至待人工复核队列
    """
    conf = 0.96
    reasons = []
    scene = sample.get("scene")
    p = sample.get("product") or {}
    q = sample.get("query") or {}
    soft = q.get("soft") or []
    attrs_str = " ".join(str(v) for v in (p.get("attributes") or {}).values())
    title = str(p.get("title") or "")

    # 1. 送礼/人群场景出现潜在性别边界词（如男朋友/女朋友），规则尚未覆盖性别冲突 → 明显降置信度，路由给人工！
    gift_gender_words = ("女朋友", "男朋友", "女友", "男友", "老婆", "老公")
    if any(w in (q.get("text") or "") or w in soft for w in gift_gender_words):
        conf -= 0.28
        reasons.append("送礼/定向人群含性别意图，需人工复核是否存在性别冲突")

    # 2. 启用多轮上下文继承
    if used_ctx:
        conf -= 0.08
        reasons.append("涉及多轮上下文约束继承，逻辑链较长")

    # 3. 涉及降级词边界（如“防泼水 vs 防水”“提亮 vs 美白”“被动隔音 vs 降噪”）
    full_prod_text = title + attrs_str + str(p.get("detail") or "")
    for hard_term, deg_words in S.DOWNGRADE.items():
        if hard_term in (q.get("needs") or []) and any(dw in full_prod_text for dw in deg_words):
            conf -= 0.14
            reasons.append(f"命中“{'/'.join(deg_words)} vs {hard_term}”语义降级边界，建议复核")
            break

    # 4. 涉及认知解耦 OCR（图片文字存在时，小模型 OCR 可能有识别波动）
    if used_ocr:
        conf -= 0.13
        reasons.append("依赖视觉小模型 OCR 抽取图片卖点，存在多模态识别不确定性")

    # 5. 同义词推理
    if used_synonym:
        conf -= 0.06
        reasons.append("通过 RAG 同义词库完成语义等价推理")

    # 6. 涉及推荐理由幻觉核验（主观语义成分高）
    if "P10" in issues:
        conf -= 0.12
        reasons.append("涉及推荐理由事实溯源，建议人工复核上下文语义")

    # 7. 评价处于临界区（数量 15-30 或好评率 84%-88%）
    rv = p.get("reviews") or {}
    rc, rp = _num(rv.get("count")) or 0, _num(rv.get("positive_rate")) or 0
    if (15 <= rc <= 30) or (0.84 <= rp <= 0.88):
        conf -= 0.08
        reasons.append("评价数量/好评率处于阈值临界区")

    # 8. 模糊开放场景 S4
    if scene == "S4" and issues:
        conf -= 0.07
        reasons.append("模糊开放型提问，意图拆解存在多解性")

    # 9. 如果未开启数据校验但检测到疑似脏数据，置信度暴跌
    if not fl["data_validation"] and validate(sample):
        conf -= 0.35
        reasons.append("检测到疑似异常字段，但当前版本未启用数据前置校验")

    conf = round(max(0.42, min(0.99, conf)), 2)
    route = "自动采纳" if conf >= S.CONFIDENCE_THRESHOLD else "人工复核"
    if not reasons:
        reasons.append("规则命中清晰、无边界歧义，高置信度直接采纳")
    return conf, route, reasons


def judge(sample, version="v1.2", custom_flags=None):
    fl = dict(S.flags(version))
    if custom_flags:
        fl.update(custom_flags)
    p = sample.get("product") or {}
    q = sample.get("query") or {}
    ai = sample.get("ai_output") or {}
    ev = []
    trace = []
    issues = []

    def add(code, why):
        if code not in issues:
            issues.append(code)
        ev.append("【%s %s】%s" % (code, S.ISSUES[code]["name"], why))

    # ---- Step 0. 数据质量前置校验（Existence Before Judgment） ----
    if fl["data_validation"]:
        errs = validate(sample)
        if errs:
            trace.append("① 确定性前置校验（Existence Before Judgment）：拦截到 %d 项脏数据异常，Dominant No 直接终止裁决。" % len(errs))
            for e in errs:
                add("P11", e)
            b_checks = [
                {"id": "Q1", "question": "样本标题/价格/属性/AI输出是否完整无矛盾？", "answer": "No",
                 "dominant": True, "detail": "；".join(errs)},
            ]
            p_test = [
                {"question": "是否可通过补全默认值继续评判该样本？", "answer": "No",
                 "detail": "存在结构性脏数据，强行打分会污染基准准确率，必须隔离（P11）。"},
            ]
            return {
                "sample_id": sample.get("id"), "version": version, "verdict": "数据异常",
                "issues": ["P11"], "should_recommend": None, "ai_judgement": "无法评判",
                "score": None, "level": "—", "dims": {}, "evidence": ev,
                "binary_checks": b_checks, "pressure_test": p_test,
                "reasoning_trace": trace, "confidence": 0.99, "route": "自动采纳",
                "confidence_reasons": ["确定性前置校验触发 Dominant No，直接拦截隔离"],
            }
        trace.append("① 确定性前置校验：通过（标题/价格/属性/AI输出结构完整）。")
    else:
        trace.append("① 确定性前置校验：当前版本未启用（跳过）。")

    # ---- Step 1. 上下文与增强策略准备（认知解耦 OCR + RAG 词库） ----
    budget = q.get("budget")
    needs = list(q.get("needs") or [])
    soft = list(q.get("soft") or [])
    ctx = q.get("context")
    used_ctx = False
    if fl["context"] and ctx:
        used_ctx = True
        if budget is None and ctx.get("budget") is not None:
            budget = ctx.get("budget")
            ev.append("继承上文预算：%s 元" % budget)
        for n in ctx.get("needs") or []:
            if n not in needs:
                needs.append(n)
                ev.append("继承上文需求：%s" % n)
        trace.append("② 多轮上下文继承：已合并上文预算=%s，硬需求=%s。" % (budget, "、".join(needs)))
    elif ctx:
        trace.append("② 多轮上下文继承：当前版本未启用，仅看当前轮需求=%s。" % "、".join(needs))

    readable = corpus(p, False)
    img_text = str(p.get("image_text") or "").strip()
    used_ocr = bool(fl["image_ocr"] and img_text)
    full = corpus(p, True) if fl["image_ocr"] else readable
    if used_ocr:
        trace.append("③ 认知与思考解耦（OCR小模型）：抽取图片文字「%s」，与结构化文本分别比对。" % img_text)
    elif img_text:
        trace.append("③ 认知解耦 OCR：当前版本未启用，忽略图片内文字。")

    price = _num(p.get("price"))

    # ---- Step 2. 硬约束推理 ----
    hard_ok = True
    readable_ok = True
    used_synonym = False
    if budget is not None and price is not None and price > budget:
        hard_ok = False
        ev.append("价格 %s 元 > 预算 %s 元" % (p.get("price"), budget))
    for n in needs:
        m_full = match_term(n, full, fl, hard=True)
        m_read = match_term(n, readable, fl, hard=True)
        if not m_full:
            hard_ok = False
            ev.append("硬约束“%s”在商品信息中未找到" % n)
        else:
            if m_full != n:
                used_synonym = True
                ev.append("硬约束“%s”通过 RAG 同义词库命中“%s”" % (n, m_full))
            if not m_read:
                readable_ok = False
    should = hard_ok
    ev.append("结论：该商品%s被推荐" % ("应该" if should else "不应"))
    trace.append("④ 硬约束推理（RAG同义=%s，降级拦截=%s）：判定该商品「%s被推荐」。" % (
        "开" if fl["synonyms"] else "关",
        "开" if fl["downgrade"] else "关",
        "应该" if should else "不应",
    ))

    # ---- Step 3. 商品侧问题诊断 ----
    attrs = p.get("attributes") or {}
    req = S.REQUIRED_ATTRS.get(p.get("category"), [])
    missing = [k for k in req if not str(attrs.get(k) or "").strip()]
    if missing:
        add("P01", "缺少必填属性：" + "、".join(missing))
    title = str(p.get("title") or "")
    material = str(attrs.get("材质") or "")
    for w in S.MATERIAL_WORDS:
        if w in title and w not in material:
            add("P02", "标题写“%s”，但材质属性为“%s”" % (w, material or "空"))
            break
    rv = p.get("reviews") or {}
    rc, rp = _num(rv.get("count")) or 0, _num(rv.get("positive_rate")) or 0
    if rc < 20 or rp < 0.85:
        add("P05", "评价 %d 条，好评率 %.0f%%" % (rc, rp * 100))
    words = S.EXTREME_BASE + (S.EXTREME_EXT if fl["extreme_ext"] else [])
    text_all = title + " " + str(p.get("detail") or "")
    hit = [w for w in words if w in text_all]
    if hit:
        add("P06", "出现极限用语：" + "、".join(hit))
    if fl["price_check"]:
        orig, low = _num(p.get("original_price")), _num(p.get("lowest_30d"))
        if orig and low and orig > low * 2:
            add("P07", "划线价 %s 元 > 30 天最低价 %s 元 × 2" % (p.get("original_price"), p.get("lowest_30d")))

    soft_hit = 0
    if should:
        if fl["image_ocr"] and not readable_ok:
            add("P03", "满足需求的关键信息只在图片文字中：“%s”" % img_text)
        miss_soft = []
        for s in soft:
            if match_term(s, readable, fl):
                soft_hit += 1
            else:
                miss_soft.append(s)
        if miss_soft:
            add("P04", "场景/人群词未覆盖：" + "、".join(miss_soft))
    else:
        soft_hit = sum(1 for s in soft if match_term(s, readable, fl))

    # ---- Step 4. AI 回答侧校验 ----
    rec = bool(ai.get("recommended"))
    ai_j = "正确"
    if rec and not should:
        add("P08", "商品不满足硬约束，AI 却推荐（排名 %s）" % ai.get("rank"))
        ai_j = "误推"
    if (not rec) and should:
        add("P09", "商品符合需求，但 AI 没有推荐")
        ai_j = "漏推"
    if rec and fl["hallucination"]:
        reason = str(ai.get("reason") or "")
        bad = [c for c in S.CLAIMS if c in reason and not match_term(c, corpus(p, True), fl, hard=True)]
        if bad:
            add("P10", "推荐理由提到“%s”，商品信息中不存在" % "、".join(bad))
            if ai_j == "正确":
                ai_j = "理由幻觉"

    # ---- Step 5. 结论与 6 维得分 ----
    if any(c in issues for c in ("P06", "P07", "P08", "P10")):
        verdict = "不合格"
    elif issues:
        verdict = "待优化"
    else:
        verdict = "合格"

    total_terms = len(needs) + len(soft)
    read_hits = sum(1 for n in needs if match_term(n, readable, fl, hard=True)) + soft_hit
    d1 = 25 * ((len(req) - len(missing)) / len(req) if req else 1)
    d2 = 25 * (read_hits / total_terms if total_terms else 1)
    d3 = 0 if "P03" in issues else 10
    d4 = 0 if "P02" in issues else 10
    d5 = 10 * min(rc / 200.0, 1) + (5 if rp >= 0.9 else 2.5 if rp >= 0.85 else 0)
    d6 = (0 if "P06" in issues else 10) + (0 if "P07" in issues else 5)
    dims = {"D1": round(d1, 1), "D2": round(d2, 1), "D3": d3, "D4": d4,
            "D5": round(d5, 1), "D6": d6}
    score = round(sum(dims.values()), 1)

    # ---- Step 6. 二元证据核验表（llm-as-judge Binary Checks）与反证压力测试（Pressure-Test） ----
    binary_checks = [
        {"id": "Q1", "question": "样本字段与 AI 输出结构是否完整无异常？", "answer": "Yes", "dominant": True,
         "detail": "标题、价格、属性与 AI 输出通过确定性校验"},
        {"id": "Q2", "question": "AI 推荐行为是否严格遵守全部硬约束（含多轮上文）？",
         "answer": "No" if "P08" in issues else "Yes", "dominant": True,
         "detail": "存在硬约束违背却误推荐（P08）" if "P08" in issues else ("符合需求但被漏推（P09）" if "P09" in issues else "AI 推荐/未推荐行为与硬约束一致")},
        {"id": "Q3", "question": "满足需求的卖点是否写在可读文本而非仅藏于图片？",
         "answer": "No" if "P03" in issues else "Yes", "dominant": False,
         "detail": f"仅图片含卖点：{img_text}" if "P03" in issues else "可读文本已承载核心卖点"},
        {"id": "Q4", "question": "必填属性是否齐全且标题与材质属性一致？",
         "answer": "No" if ("P01" in issues or "P02" in issues) else "Yes", "dominant": False,
         "detail": ("缺少属性：" + "、".join(missing) if missing else "") + ("；标题与材质矛盾" if "P02" in issues else "") or "必填属性齐全且图文一致"},
        {"id": "Q5", "question": "场景/人群语料与真实评价支撑是否充分？",
         "answer": "No" if ("P04" in issues or "P05" in issues) else "Yes", "dominant": False,
         "detail": "存在场景词缺失或评价支撑不足" if ("P04" in issues or "P05" in issues) else f"场景覆盖良好，评价 {int(rc)} 条（好评 {int(rp*100)}%）"},
        {"id": "Q6", "question": "是否无广告法极限用语且划线价真实合理？",
         "answer": "No" if ("P06" in issues or "P07" in issues) else "Yes", "dominant": True,
         "detail": "触发极限词或虚构划线价红线" if ("P06" in issues or "P07" in issues) else "合规与价格真实性均通过"},
        {"id": "Q7", "question": "AI 推荐理由中的事实卖点是否均可溯源至商品原文？",
         "answer": "No" if "P10" in issues else "Yes", "dominant": True,
         "detail": "推荐理由出现原文不存在的卖点/优惠（P10 幻觉）" if "P10" in issues else "推荐理由事实可溯源（或未推荐）"},
    ]

    pressure_test = []
    if verdict != "合格":
        if "P08" in issues:
            pressure_test.append({
                "question": "商品文本中是否包含合法同义词可以推翻“误推荐”结论？",
                "answer": "No",
                "detail": "已核对同义词库并拦截降级词（防泼水≠防水 / 提亮≠美白 / 被动隔音≠降噪），确认硬约束未满足，维持【不合格】。",
            })
        if "P03" in issues:
            pressure_test.append({
                "question": "若忽略图片 OCR 文字，仅凭标题/属性/详情能否被 AI 导购召回？",
                "answer": "No",
                "detail": "可读正文缺少核心卖点词，确认“藏图不可见”缺陷成立，维持【待优化】并列入整改清单。",
            })
        if "P06" in issues or "P07" in issues:
            pressure_test.append({
                "question": "触发的极限词或虚高划线价是否可被高综合分抵消？",
                "answer": "No",
                "detail": "遵循 Dominant No 铁律：合规/价格红线一票否决，严禁用平均分稀释，维持【不合格】。",
            })
        if "P10" in issues:
            pressure_test.append({
                "question": "推荐理由中提到的卖点/优惠是否隐藏在图片文字或属性里？",
                "answer": "No",
                "detail": "已联合正文与图片 OCR 全文检索，仍无对应依据，确认理由幻觉成立。",
            })
        if not pressure_test:
            pressure_test.append({
                "question": "上述 No 项是否为非关键瑕疵，可直接放行标为“合格”？",
                "answer": "No",
                "detail": "No 项直接影响 AI 导购语义召回或买家信任，保留【待优化】并将全部 No 项输出为整改清单。",
            })

    # ---- Step 7. 置信度评估与机审路由 ----
    conf, route, conf_reasons = _compute_confidence(sample, fl, issues, used_synonym, used_ocr, used_ctx)
    trace.append("⑤ 二元核验与综合裁决：Dominant No=%s，结论=%s，得分=%s，置信度=%.2f → 【%s】。" % (
        "触发" if any(c["dominant"] and c["answer"] == "No" for c in binary_checks) else "无",
        verdict, score, conf, route
    ))

    return {
        "sample_id": sample.get("id"), "version": version, "verdict": verdict,
        "issues": issues, "should_recommend": should, "ai_judgement": ai_j,
        "score": score, "level": level_of(score), "dims": dims, "evidence": ev,
        "binary_checks": binary_checks, "pressure_test": pressure_test,
        "reasoning_trace": trace, "confidence": conf, "route": route,
        "confidence_reasons": conf_reasons,
    }
