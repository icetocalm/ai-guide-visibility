# -*- coding: utf-8 -*-
"""
构建 GitHub Pages 静态在线体验包（docs/）：
1. 导出全量 300 条数据 + 三版本对比 + 5 款商品对比 + 3 份 SKILL.md 到 docs/bootstrap.json
2. 同步 web/index.html 到 docs/index.html 并注入 static-runtime.js
3. 创建 docs/.nojekyll
"""
import json
import os

from core import standards as S
from core.agent import DEMO_PRODUCTS, run_demo_comparison
from core.dataset import load_dataset
from core.evaluate import compare_versions
from core.sampler import default_seed_audits, audit_summary, save_audits

BASE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(BASE, "docs")
SKILLS = os.path.join(BASE, "skills")


def _read_skills():
    out = {}
    for key, folder in [
        ("skill1", "visibility-standard"),
        ("skill2", "dataset-eval-iterate"),
        ("skill3", "random-audit"),
    ]:
        p = os.path.join(SKILLS, folder, "SKILL.md")
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                out[key] = {"name": folder, "path": f"skills/{folder}/SKILL.md", "content": f.read()}
    return out


def build():
    os.makedirs(DOCS, exist_ok=True)
    ds = load_dataset()
    comp = compare_versions(ds)
    # 对静态包瘦身：v1.0 / v1.1 列表仅保留前端对比所需字段，v1.2 保留完整二元核验表与反证测试
    for old_v in ("v1.0", "v1.1"):
        comp["versions"][old_v]["results"] = [
            {"sample_id": r["sample_id"], "verdict": r["verdict"], "issues": r["issues"],
             "verdict_match": r["verdict_match"], "route": r["route"], "confidence": r["confidence"]}
            for r in comp["versions"][old_v]["results"]
        ]
        comp["versions"][old_v]["badcases"] = comp["versions"][old_v]["badcases"][:20]
    save_audits(default_seed_audits())
    summary = audit_summary(ds, version="v1.2")
    demo_comparisons = {d["id"]: run_demo_comparison(demo_id=d["id"], version="v1.2") for d in DEMO_PRODUCTS}

    boot = {
        "standards": S.export(),
        "dataset": ds,
        "evaluation": comp,
        "audit_summary": summary,
        "demo_products": DEMO_PRODUCTS,
        "demo_default": demo_comparisons["DEMO-01"],
        "demo_comparisons": demo_comparisons,
        "skills": _read_skills(),
    }
    boot_path = os.path.join(DOCS, "bootstrap.json")
    with open(boot_path, "w", encoding="utf-8") as f:
        json.dump(boot, f, ensure_ascii=False, separators=(",", ":"))

    with open(os.path.join(BASE, "web", "index.html"), "r", encoding="utf-8") as f:
        html = f.read()

    inject = '<script src="./static-runtime.js"></script>\n<script>'
    assert "<script>" in html
    docs_html = html.replace("<script>", inject, 1)
    with open(os.path.join(DOCS, "index.html"), "w", encoding="utf-8") as f:
        f.write(docs_html)

    open(os.path.join(DOCS, ".nojekyll"), "w").close()
    sz = os.path.getsize(boot_path) / 1024
    print(f"Built GitHub Pages bundle in {DOCS} (bootstrap.json = {sz:.1f} KB)")


if __name__ == "__main__":
    build()
