# -*- coding: utf-8 -*-
"""
Skill ② 核心：评测集批量评判、小样本试标校准、机审置信度路由、版本迭代对比与 Badcase 聚类归因。
"""
import time
from collections import Counter
from . import standards as S
from .judge import judge
from .dataset import load_dataset

# 小样本试标集（30 条 = 10% 抽样试标：10 正常 + 16 疑问覆盖全边界 + 4 异常）
PILOT_IDS = [
    "S001", "S010", "S013", "S073", "S097", "S101", "S121", "S133", "S154", "S163",
    "S181", "S185", "S186", "S199", "S202", "S203", "S214", "S217", "S226", "S229",
    "S238", "S239", "S240", "S247", "S256", "S265",
    "S271", "S274", "S289", "S298",
]


def _f1(pred_list, gold_list):
    tp = fp = fn = 0
    for pr, gd in zip(pred_list, gold_list):
        ps, gs = set(pr), set(gd)
        tp += len(ps & gs)
        fp += len(ps - gs)
        fn += len(gs - ps)
    p = tp / (tp + fp) if (tp + fp) else 1.0
    r = tp / (tp + fn) if (tp + fn) else 1.0
    f1 = 2 * p * r / (p + r) if (p + r) else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f1, 4),
            "tp": tp, "fp": fp, "fn": fn}


def evaluate_version(dataset, version="v1.2", custom_flags=None):
    t0 = time.perf_counter()
    results = []
    for item in dataset:
        r = judge(item, version=version, custom_flags=custom_flags)
        gold = item["gold"]
        verdict_match = (r["verdict"] == gold["verdict"])
        issues_match = (set(r["issues"]) == set(gold["issues"]))
        exact_match = verdict_match and issues_match
        results.append({
            **r,
            "bucket": item["bucket"],
            "sub_type": item["sub_type"],
            "scene": item["scene"],
            "category": item["product"]["category"],
            "data_source": item.get("data_source", "原始采集"),
            "gold_verdict": gold["verdict"],
            "gold_issues": gold["issues"],
            "gold_note": gold["note"],
            "verdict_match": verdict_match,
            "issues_match": issues_match,
            "exact_match": exact_match,
        })
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

    n = len(results)
    v_ok = sum(1 for r in results if r["verdict_match"])
    e_ok = sum(1 for r in results if r["exact_match"])
    tag_metrics = _f1([r["issues"] for r in results], [r["gold_issues"] for r in results])

    # 按数据分层（正常 / 疑问 / 异常）
    by_bucket = {}
    for b in ("正常", "疑问", "异常"):
        sub = [r for r in results if r["bucket"] == b]
        if sub:
            ok = sum(1 for r in sub if r["verdict_match"])
            ex = sum(1 for r in sub if r["exact_match"])
            by_bucket[b] = {
                "total": len(sub), "verdict_correct": ok,
                "verdict_acc": round(ok / len(sub), 4),
                "exact_acc": round(ex / len(sub), 4),
            }

    # 按场景 & 类目
    by_scene = {}
    for sc in S.SCENES:
        sid = sc["id"]
        sub = [r for r in results if r["scene"] == sid]
        if sub:
            ok = sum(1 for r in sub if r["verdict_match"])
            by_scene[sid] = {"name": sc["name"], "total": len(sub),
                             "verdict_correct": ok, "verdict_acc": round(ok / len(sub), 4)}

    by_category = {}
    for cat in S.REQUIRED_ATTRS.keys():
        sub = [r for r in results if r["category"] == cat]
        if sub:
            ok = sum(1 for r in sub if r["verdict_match"])
            by_category[cat] = {"total": len(sub), "verdict_correct": ok,
                                "verdict_acc": round(ok / len(sub), 4)}

    # 机审置信度路由统计
    auto_items = [r for r in results if r["route"] == "自动采纳"]
    review_items = [r for r in results if r["route"] == "人工复核"]
    auto_ok = sum(1 for r in auto_items if r["verdict_match"])
    wrong_items = [r for r in results if not r["verdict_match"]]
    wrong_caught_by_route = sum(1 for r in wrong_items if r["route"] == "人工复核")

    routing = {
        "threshold": S.CONFIDENCE_THRESHOLD,
        "auto_count": len(auto_items),
        "auto_rate": round(len(auto_items) / n, 4) if n else 0,
        "auto_acc": round(auto_ok / len(auto_items), 4) if auto_items else 1.0,
        "review_count": len(review_items),
        "review_rate": round(len(review_items) / n, 4) if n else 0,
        "wrong_total": len(wrong_items),
        "wrong_caught": wrong_caught_by_route,
        "wrong_catch_rate": round(wrong_caught_by_route / len(wrong_items), 4) if wrong_items else 1.0,
    }

    # 问题聚类（基于当前版本的预测标签，面向业务/模型团队的全局归因报告）
    issue_counts = Counter()
    for r in results:
        for code in r["issues"]:
            issue_counts[code] += 1
    issue_cluster = []
    for code, info in S.ISSUES.items():
        cnt = issue_counts.get(code, 0)
        issue_cluster.append({
            "code": code, "name": info["name"], "layer": info["layer"],
            "effect": info["effect"], "count": cnt,
            "rate": round(cnt / n, 4) if n else 0,
            "fix": info["fix"],
        })
    issue_cluster.sort(key=lambda x: -x["count"])

    # 结论分布
    verdict_dist = {v: sum(1 for r in results if r["verdict"] == v) for v in S.VERDICTS}

    # 可见率（在应被推荐且非数据异常的样本中，被 AI 推荐进前 3 的比例）
    should_items = [r for r in results if r["should_recommend"] is True]
    visible_hits = sum(1 for r in should_items if r["ai_judgement"] != "漏推")
    visibility_rate = round(visible_hits / len(should_items), 4) if should_items else 0.0

    # Badcase（机审与金标准不一致）
    badcases = [r for r in results if not r["exact_match"]]

    return {
        "version": version,
        "elapsed_ms": elapsed_ms,
        "total": n,
        "verdict_correct": v_ok,
        "verdict_acc": round(v_ok / n, 4) if n else 0,
        "exact_correct": e_ok,
        "exact_acc": round(e_ok / n, 4) if n else 0,
        "tag_metrics": tag_metrics,
        "visibility_rate": visibility_rate,
        "verdict_dist": verdict_dist,
        "by_bucket": by_bucket,
        "by_scene": by_scene,
        "by_category": by_category,
        "routing": routing,
        "issue_cluster": issue_cluster,
        "badcases": badcases,
        "results": results,
    }


def evaluate_pilot(dataset, version="v1.2", custom_flags=None):
    """步骤 3：小样本试标（15 条）与纠偏结果。"""
    id_set = set(PILOT_IDS)
    pilot_ds = [x for x in dataset if x["id"] in id_set]
    return evaluate_version(pilot_ds, version=version, custom_flags=custom_flags)


def compare_versions(dataset=None):
    """跑完 v1.0 / v1.1 / v1.2 三个版本，并输出版本间的修复与回归明细。"""
    if dataset is None:
        dataset = load_dataset()
    reports = {v: evaluate_version(dataset, v) for v in S.VERSION_ORDER}
    pilots = {v: evaluate_pilot(dataset, v) for v in S.VERSION_ORDER}

    transitions = []
    for i in range(len(S.VERSION_ORDER) - 1):
        v_old, v_new = S.VERSION_ORDER[i], S.VERSION_ORDER[i + 1]
        r_old = {r["sample_id"]: r for r in reports[v_old]["results"]}
        r_new = {r["sample_id"]: r for r in reports[v_new]["results"]}
        fixed = []
        regressed = []
        for sid, rn in r_new.items():
            ro = r_old[sid]
            if (not ro["verdict_match"]) and rn["verdict_match"]:
                fixed.append({"id": sid, "sub_type": rn["sub_type"],
                              "old": ro["verdict"], "new": rn["verdict"], "gold": rn["gold_verdict"]})
            elif ro["verdict_match"] and (not rn["verdict_match"]):
                regressed.append({"id": sid, "sub_type": rn["sub_type"],
                                  "old": ro["verdict"], "new": rn["verdict"], "gold": rn["gold_verdict"],
                                  "note": rn["gold_note"]})
        transitions.append({
            "from": v_old, "to": v_new,
            "acc_delta": round(reports[v_new]["verdict_acc"] - reports[v_old]["verdict_acc"], 4),
            "fixed_count": len(fixed), "fixed": fixed,
            "regressed_count": len(regressed), "regressed": regressed,
        })

    return {
        "versions": reports,
        "pilots": pilots,
        "transitions": transitions,
    }


if __name__ == "__main__":
    ds = load_dataset()
    comp = compare_versions(ds)
    for v in S.VERSION_ORDER:
        rep = comp["versions"][v]
        rt = rep["routing"]
        print(
            f"[{v}] 判定准确率={rep['verdict_acc']*100:.1f}% ({rep['verdict_correct']}/{rep['total']}) | "
            f"完全一致={rep['exact_acc']*100:.1f}% | 标签F1={rep['tag_metrics']['f1']*100:.1f}% | "
            f"正常={rep['by_bucket']['正常']['verdict_acc']*100:.0f}% "
            f"疑问={rep['by_bucket']['疑问']['verdict_acc']*100:.0f}% "
            f"异常={rep['by_bucket']['异常']['verdict_acc']*100:.0f}% | "
            f"自动采纳率={rt['auto_rate']*100:.0f}% (采纳准确率={rt['auto_acc']*100:.1f}%) "
            f"错判路由拦截={rt['wrong_caught']}/{rt['wrong_total']}"
        )
    for tr in comp["transitions"]:
        print(f"  迭代 {tr['from']} -> {tr['to']}: 准确率 {tr['acc_delta']*100:+.1f}%, 修复 {tr['fixed_count']} 条, 回归 {tr['regressed_count']} 条")
