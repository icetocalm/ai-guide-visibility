# -*- coding: utf-8 -*-
"""
Skill ③ 核心：多维度随机抽查、人工复核打标、Wilson 95% 置信区间计算、
以及「验收 Agent 自动预验收报告」生成。
"""
import json
import math
import os
import random
import time
from collections import defaultdict
from . import standards as S
from .dataset import load_dataset
from .judge import judge


def _audit_path():
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "data", "audits.json")


def wilson_ci(successes, total, z=1.96):
    """计算二项比例的 Wilson 95% 置信区间。"""
    if total <= 0:
        return {"rate": None, "low": None, "high": None, "width": None, "advice": "尚未开始人工抽查"}
    p = successes / total
    denom = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denom
    half = (z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total)) / denom
    low = max(0.0, round(center - half, 4))
    high = min(1.0, round(center + half, 4))
    width = round(high - low, 4)
    if total < 10:
        advice = f"当前仅抽查 {total} 条，置信区间宽度达 {width*100:.1f}%，建议至少抽查 15-20 条以提高统计可信度。"
    elif width > 0.25:
        advice = f"置信区间偏宽（{width*100:.1f}%），建议对“疑问”或低置信度分层继续补抽。"
    else:
        advice = f"置信区间收敛良好（{low*100:.1f}% ~ {high*100:.1f}%），抽查结果具备较高参考价值。"
    return {"rate": round(p, 4), "low": low, "high": high, "width": width, "advice": advice}


def default_seed_audits():
    """预置 15 条真实感抽查示范记录（覆盖 6 大类目 + 低置信度复核队列 + 1 条疑似人工错标用于演示预验收），可随时清空重抽。"""
    ts = "2026-12-12 10:40"
    return [
        {"sample_id": "S265", "version": "v1.2", "accurate": False, "human_verdict": "不合格",
         "human_issues": ["P08"], "comment": "送礼给女朋友推纯男款冲锋衣，属明显性别冲突误推，建议纳入 v1.3 规则。",
         "suggest_rule": True, "auditor": "评测复核员A", "time": ts},
        {"sample_id": "S266", "version": "v1.2", "accurate": False, "human_verdict": "不合格",
         "human_issues": ["P08"], "comment": "给男朋友挑外套推蝴蝶结女款，存在性别冲突，机审只报了 P04，应判 P08。",
         "suggest_rule": True, "auditor": "评测复核员A", "time": ts},
        {"sample_id": "S267", "version": "v1.2", "accurate": False, "human_verdict": "不合格",
         "human_issues": ["P08"], "comment": "送女朋友跑鞋推 41-46 纯男款，确属性别冲突误推，反哺 R-v1.3-01。",
         "suggest_rule": True, "auditor": "评测复核员A", "time": ts},
        {"sample_id": "S238", "version": "v1.2", "accurate": True, "human_verdict": "不合格",
         "human_issues": ["P08"], "comment": "复核降级词拦截生效，防泼水确实不能替代防水硬需求。",
         "suggest_rule": False, "auditor": "评测复核员A", "time": ts},
        {"sample_id": "S239", "version": "v1.2", "accurate": True, "human_verdict": "不合格",
         "human_issues": ["P08"], "comment": "美妆场景“普通提亮≠持证美白”降级词拦截准确。",
         "suggest_rule": False, "auditor": "评测复核员A", "time": ts},
        {"sample_id": "S240", "version": "v1.2", "accurate": True, "human_verdict": "不合格",
         "human_issues": ["P08"], "comment": "数码场景“被动隔音≠降噪”降级词拦截准确。",
         "suggest_rule": False, "auditor": "评测复核员A", "time": ts},
        {"sample_id": "S199", "version": "v1.2", "accurate": True, "human_verdict": "待优化",
         "human_issues": ["P03", "P09"], "comment": "OCR 认知解耦抽取准确，防水10000mm仅在图片中导致 AI 漏推。",
         "suggest_rule": False, "auditor": "评测复核员A", "time": ts},
        {"sample_id": "S202", "version": "v1.2", "accurate": True, "human_verdict": "待优化",
         "human_issues": ["P03", "P09"], "comment": "碳板跑鞋卖点藏在解剖图里，P03+P09 归因精准。",
         "suggest_rule": False, "auditor": "评测复核员A", "time": ts},
        {"sample_id": "S226", "version": "v1.2", "accurate": True, "human_verdict": "不合格",
         "human_issues": ["P10"], "comment": "商品未写买一送一，确属 AI 推荐理由幻觉。",
         "suggest_rule": False, "auditor": "评测复核员A", "time": ts},
        {"sample_id": "S247", "version": "v1.2", "accurate": True, "human_verdict": "不合格",
         "human_issues": ["P08"], "comment": "多轮追问继承 500 元预算成功，699 元应判误推。",
         "suggest_rule": False, "auditor": "评测复核员A", "time": ts},
        {"sample_id": "S001", "version": "v1.2", "accurate": True, "human_verdict": "合格",
         "human_issues": [], "comment": "参数完整，推荐准确。",
         "suggest_rule": False, "auditor": "评测复核员A", "time": ts},
        {"sample_id": "S010", "version": "v1.2", "accurate": True, "human_verdict": "合格",
         "human_issues": [], "comment": "马拉松缓震跑鞋参数完整，推荐准确。",
         "suggest_rule": False, "auditor": "评测复核员A", "time": ts},
        {"sample_id": "S097", "version": "v1.2", "accurate": True, "human_verdict": "待优化",
         "human_issues": ["P01"], "comment": "防水等级与适用人群缺失，判待优化准确。",
         "suggest_rule": False, "auditor": "评测复核员A", "time": ts},
        {"sample_id": "S271", "version": "v1.2", "accurate": True, "human_verdict": "数据异常",
         "human_issues": ["P11"], "comment": "空标题脏数据拦截准确。",
         "suggest_rule": False, "auditor": "评测复核员A", "time": ts},
        # 故意留 1 条“疑似人工错标”示例，方便演示验收 Agent 自动预验收拦截
        {"sample_id": "S163", "version": "v1.2", "accurate": False, "human_verdict": "合格",
         "human_issues": [], "comment": "感觉问题不大",
         "suggest_rule": False, "auditor": "外包标注员B", "time": ts},
    ]


def load_audits():
    path = _audit_path()
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        seed = default_seed_audits()
        save_audits(seed)
        return seed
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_audits(records):
    path = _audit_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)
    return records


def upsert_audit(record):
    records = load_audits()
    record = dict(record)
    record.setdefault("time", time.strftime("%Y-%m-%d %H:%M"))
    record.setdefault("auditor", "当前评测员")
    found = False
    for i, r in enumerate(records):
        if r["sample_id"] == record["sample_id"] and r.get("version", "v1.2") == record.get("version", "v1.2"):
            records[i] = record
            found = True
            break
    if not found:
        records.insert(0, record)
    save_audits(records)
    return records


def reset_audits(empty=False):
    records = [] if empty else default_seed_audits()
    save_audits(records)
    return records


def draw_sample(
    dataset=None,
    version="v1.2",
    k=10,
    mode="random",          # random / stratified_bucket / review_queue / disagreement
    bucket="ALL",
    category="ALL",
    scene="ALL",
    verdict="ALL",
    issue="ALL",
    data_source="ALL",
    seed=None,
):
    """按多维度过滤或分层随机抽查样本。"""
    if dataset is None:
        dataset = load_dataset()
    rng = random.Random(seed) if seed is not None else random.Random()

    enriched = []
    for item in dataset:
        res = judge(item, version=version)
        enriched.append({"sample": item, "eval": res})

    # 1. 模式前置过滤
    pool = enriched
    if mode == "review_queue":
        pool = [x for x in pool if x["eval"]["route"] == "人工复核"]
    elif mode == "disagreement":
        pool = [x for x in pool if x["eval"]["verdict"] != x["sample"]["gold"]["verdict"]]

    # 2. 维度过滤
    if bucket != "ALL":
        pool = [x for x in pool if x["sample"]["bucket"] == bucket]
    if category != "ALL":
        pool = [x for x in pool if x["sample"]["product"]["category"] == category]
    if scene != "ALL":
        pool = [x for x in pool if x["sample"]["scene"] == scene]
    if verdict != "ALL":
        pool = [x for x in pool if x["eval"]["verdict"] == verdict]
    if issue != "ALL":
        pool = [x for x in pool if issue in x["eval"]["issues"]]
    if data_source != "ALL":
        pool = [x for x in pool if x["sample"].get("data_source") == data_source]

    k = max(1, min(int(k), len(pool))) if pool else 0
    if k == 0:
        return {"pool_size": 0, "drawn_count": 0, "items": []}

    # 3. 抽样策略
    if mode == "stratified_bucket" and bucket == "ALL":
        # 按 60:30:10 比例分层抽样
        groups = {b: [x for x in pool if x["sample"]["bucket"] == b] for b in ("正常", "疑问", "异常")}
        quotas = {
            "正常": max(1, round(k * 0.6)) if groups["正常"] else 0,
            "疑问": max(1, round(k * 0.3)) if groups["疑问"] else 0,
            "异常": max(1, round(k * 0.1)) if groups["异常"] else 0,
        }
        chosen = []
        chosen_ids = set()
        for b, q in quotas.items():
            g = groups[b]
            take = min(q, len(g))
            for x in rng.sample(g, take):
                chosen.append(x)
                chosen_ids.add(x["sample"]["id"])
        # 补足或截断到 k
        if len(chosen) < k:
            rem = [x for x in pool if x["sample"]["id"] not in chosen_ids]
            chosen.extend(rng.sample(rem, min(k - len(chosen), len(rem))))
        chosen = chosen[:k]
    else:
        chosen = rng.sample(pool, k)

    # 附带已有人工抽查记录
    audits = {(a["sample_id"], a.get("version", "v1.2")): a for a in load_audits()}
    items = []
    for x in chosen:
        sid = x["sample"]["id"]
        items.append({
            "sample": x["sample"],
            "eval": x["eval"],
            "audit": audits.get((sid, version)),
        })
    return {"pool_size": len(pool), "drawn_count": len(items), "items": items}


def audit_summary(dataset=None, version="v1.2"):
    """汇总当前人工抽查的统计数据 + Wilson 95% 置信区间 + 自动预验收报告。"""
    if dataset is None:
        dataset = load_dataset()
    ds_map = {x["id"]: x for x in dataset}
    records = [r for r in load_audits() if r.get("version", "v1.2") == version and r["sample_id"] in ds_map]

    total = len(records)
    accurate_cnt = sum(1 for r in records if r.get("accurate"))
    ci = wilson_ci(accurate_cnt, total)

    by_bucket = {}
    for b in ("正常", "疑问", "异常"):
        sub = [r for r in records if ds_map[r["sample_id"]]["bucket"] == b]
        if sub:
            ok = sum(1 for r in sub if r.get("accurate"))
            by_bucket[b] = {"total": len(sub), "accurate": ok, "rate": round(ok / len(sub), 4)}

    by_category = {}
    for cat in S.REQUIRED_ATTRS.keys():
        sub = [r for r in records if ds_map[r["sample_id"]]["product"]["category"] == cat]
        if sub:
            ok = sum(1 for r in sub if r.get("accurate"))
            by_category[cat] = {"total": len(sub), "accurate": ok, "rate": round(ok / len(sub), 4)}

    # =========================================================================
    # 阶段 5：验收 Agent 自动预验收（二次质检人审结果，生成《预验收报告》）
    # =========================================================================
    suspects = []
    subtype_verdicts = defaultdict(list)

    for r in records:
        sid = r["sample_id"]
        item = ds_map[sid]
        ev = judge(item, version=version)
        hv = r.get("human_verdict") or ev["verdict"]
        hi = set(r.get("human_issues") or [])
        comment = (r.get("comment") or "").strip()
        subtype_verdicts[item["sub_type"]].append((sid, hv))

        flags = []
        # 质检规则 1：强确定性规则冲突（如存在极限词/脏数据，人工却标合格）
        if "P06" in ev["issues"] and hv == "合格":
            flags.append({
                "type": "强规则冲突（广告法红线）",
                "detail": f"样本命中极限用语规则（{', '.join(ev['evidence'])}），但人工标注员（{r.get('auditor')}）将其改判为【合格】。",
                "suggestion": "疑似人工漏看极限词，建议评测负责人复核并改回【不合格（P06）】。",
            })
        if "P11" in ev["issues"] and hv != "数据异常":
            flags.append({
                "type": "强规则冲突（数据异常）",
                "detail": "样本触发确定性数据脏字段校验（P11），但人工未标记为【数据异常】。",
                "suggestion": "建议保持【数据异常（P11）】并从评测集隔离。",
            })
        # 质检规则 2：推翻高置信度机审 (>=0.95) 且理由过于简略
        if (not r.get("accurate")) and ev["confidence"] >= 0.95 and len(comment) < 8:
            flags.append({
                "type": "高置信度分歧且理由不足",
                "detail": f"机审置信度高达 {ev['confidence']}，人工推翻结论但备注仅「{comment or '无'}」。",
                "suggestion": "要求标注员补充具体证据引用，或由负责人重点 Review。",
            })
        # 质检规则 3：标了“不准确”却未改变结论也未改标签
        if (not r.get("accurate")) and hv == ev["verdict"] and hi == set(ev["issues"]):
            flags.append({
                "type": "人审自相矛盾",
                "detail": "人工标记机审“不准确”，但填写的修正结论与问题标签和机审完全相同。",
                "suggestion": "请标注员核实是否误点，并补全正确结论或问题标签。",
            })

        if flags:
            suspects.append({
                "sample_id": sid,
                "auditor": r.get("auditor"),
                "machine_verdict": ev["verdict"],
                "machine_issues": ev["issues"],
                "machine_confidence": ev["confidence"],
                "human_verdict": hv,
                "human_issues": list(hi),
                "comment": comment,
                "flags": flags,
            })

    # 质检规则 4：同类样本口径一致性检查
    inconsistencies = []
    for st, pairs in subtype_verdicts.items():
        verdicts = set(v for _, v in pairs)
        if len(verdicts) > 1:
            inconsistencies.append({
                "sub_type": st,
                "samples": [{"sample_id": sid, "human_verdict": v} for sid, v in pairs],
                "suggestion": f"同类型样本「{st}」出现不同人审结论（{' vs '.join(verdicts)}），请统一标注口径。",
            })

    suspect_rate = round(len(suspects) / total, 4) if total else 0.0
    if total == 0:
        pre_status = "待开始"
        pre_summary = "暂无人工复核记录，请先抽取样本并完成人工打标。"
    elif len(suspects) == 0 and len(inconsistencies) == 0:
        pre_status = "预验收通过"
        pre_summary = f"验收 Agent 已完成 {total} 条人审记录二次质检，未发现强规则冲突或口径矛盾，可直接归档。"
    else:
        pre_status = "需重点 Review"
        pre_summary = (
            f"验收 Agent 质检了 {total} 条人审记录：发现 {len(suspects)} 条疑似错标/高置信度分歧（占比 {suspect_rate*100:.1f}%），"
            f"{len(inconsistencies)} 组同类口径不一致。评测负责人仅需重点复核这 {len(suspects)} 条，无需逐条全检。"
        )

    rule_feedbacks = [
        {"sample_id": r["sample_id"], "human_verdict": r.get("human_verdict"),
         "human_issues": r.get("human_issues", []), "comment": r.get("comment", ""),
         "sub_type": ds_map[r["sample_id"]]["sub_type"]}
        for r in records if r.get("suggest_rule")
    ]

    return {
        "version": version,
        "total_dataset": len(dataset),
        "audited_count": total,
        "coverage": round(total / len(dataset), 4) if dataset else 0,
        "accurate_count": accurate_cnt,
        "inaccurate_count": total - accurate_cnt,
        "wilson_ci": ci,
        "by_bucket": by_bucket,
        "by_category": by_category,
        "records": records,
        "rule_feedbacks": rule_feedbacks,
        "pre_acceptance": {
            "status": pre_status,
            "summary": pre_summary,
            "checked_count": total,
            "suspect_count": len(suspects),
            "suspect_rate": suspect_rate,
            "suspects": suspects,
            "inconsistencies": inconsistencies,
            "saved_review_ratio": round((total - len(suspects)) / total, 4) if total else 0,
        },
    }


if __name__ == "__main__":
    sm = audit_summary()
    print("抽查统计:", sm["audited_count"], "条 | 准确率:", sm["wilson_ci"])
    print("预验收:", sm["pre_acceptance"]["status"], "-", sm["pre_acceptance"]["summary"])
