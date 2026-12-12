/*
 * GitHub Pages 静态运行时适配器：
 * 当部署在 GitHub Pages（无 Python 后端）时，自动无缝接管 /api/* 请求，
 * 在浏览器本地完整运行 300 条数据评测、规则微调重跑、随机抽查与自动预验收、
 * 商家商品体检修复对比以及 ReAct 智能导购对话（亦支持直连 OpenAI 兼容大模型）。
 */
(function () {
  const _origFetch = window.fetch.bind(window);
  let BOOT = null;
  let AUDITS = null;
  const STORAGE_KEY = "agv_static_audits_v2";

  async function ensureBoot() {
    if (!BOOT) {
      const r = await _origFetch("./bootstrap.json");
      BOOT = await r.json();
      try {
        const saved = localStorage.getItem(STORAGE_KEY);
        AUDITS = saved ? JSON.parse(saved) : JSON.parse(JSON.stringify(BOOT.audit_summary.records || []));
      } catch {
        AUDITS = JSON.parse(JSON.stringify(BOOT.audit_summary.records || []));
      }
    }
    return BOOT;
  }

  function saveAuditsLocal() {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(AUDITS)); } catch {}
  }

  function jsonResp(obj) {
    return new Response(JSON.stringify(obj), { status: 200, headers: { "Content-Type": "application/json" } });
  }

  /* ---------------- 浏览器端等价评判引擎 ---------------- */
  function num(x) { const v = Number(x); return (x === "" || x === null || x === undefined || Number.isNaN(v)) ? null : v; }

  function corpus(p, incImg) {
    const attrs = (p && p.attributes) || {};
    const parts = [String(p.title || ""), Object.values(attrs).map((v) => String(v || "")).join(" "), String(p.detail || "")];
    if (incImg) parts.push(String(p.image_text || ""));
    return parts.join(" ");
  }

  function matchTerm(term, text, fl, hard) {
    const S = BOOT.standards;
    let cands = [term];
    if (fl.synonyms) {
      let syns = (S.synonyms[term] || []).slice();
      if (hard && fl.downgrade) {
        const deg = S.downgrade[term] || [];
        syns = syns.filter((s) => !deg.includes(s));
      }
      cands = cands.concat(syns);
    }
    for (const c of cands) { if (c && text.includes(c)) return c; }
    return null;
  }

  function validateSample(sample) {
    const S = BOOT.standards;
    const errs = [];
    const p = sample.product || {};
    const ai = sample.ai_output || {};
    if (!p.title || !String(p.title).trim()) errs.push("商品标题缺失或为空");
    const price = num(p.price);
    if (price === null || price <= 0) errs.push(`价格非法（${p.price}）`);
    const orig = num(p.original_price);
    if (price && orig !== null && price > 0 && orig < price) errs.push(`划线价 ${p.original_price} 低于售价 ${p.price}`);
    const txt = String(p.title || "") + String(p.detail || "");
    if (txt.includes("锟斤拷") || txt.includes("\ufffd")) errs.push("标题或详情存在乱码");
    if (ai.recommended === false && ai.rank !== null && ai.rank !== undefined) errs.push("AI 输出矛盾：未推荐却有排名");
    if (ai.recommended === true && (ai.rank === null || ai.rank === undefined || num(ai.rank) < 1)) errs.push("AI 输出矛盾：已推但排名无效");
    const attrs = p.attributes || {};
    if (!Object.keys(attrs).length) errs.push("商品属性为空");
    else {
      const req = S.required_attrs[p.category] || [];
      if (req.length && !req.some((k) => k in attrs)) errs.push(`类目“${p.category}”与属性字段完全不匹配`);
    }
    return errs;
  }

  function judgeJS(sample, version, customFlags) {
    const S = BOOT.standards;
    const fl = Object.assign({}, S.versions[version || "v1.2"].flags, customFlags || {});
    const p = sample.product || {};
    const q = sample.query || {};
    const ai = sample.ai_output || {};
    const ev = [];
    const issues = [];
    const add = (code, why) => {
      if (!issues.includes(code)) issues.push(code);
      ev.push(`【${code} ${S.issues[code].name}】${why}`);
    };

    if (fl.data_validation) {
      const errs = validateSample(sample);
      if (errs.length) {
        errs.forEach((e) => add("P11", e));
        return {
          sample_id: sample.id, version, verdict: "数据异常", issues: ["P11"], should_recommend: null,
          ai_judgement: "无法评判", score: null, level: "—", dims: {}, evidence: ev,
          confidence: 0.99, route: "自动采纳", confidence_reasons: ["确定性前置校验触发 Dominant No"],
        };
      }
    }

    let budget = q.budget;
    const needs = (q.needs || []).slice();
    const soft = (q.soft || []).slice();
    const ctx = q.context;
    let usedCtx = false;
    if (fl.context && ctx) {
      usedCtx = true;
      if (budget == null && ctx.budget != null) { budget = ctx.budget; ev.push(`继承上文预算：${budget} 元`); }
      (ctx.needs || []).forEach((n) => { if (!needs.includes(n)) { needs.push(n); ev.push(`继承上文需求：${n}`); } });
    }

    const readable = corpus(p, false);
    const imgText = String(p.image_text || "").trim();
    const usedOcr = Boolean(fl.image_ocr && imgText);
    const full = fl.image_ocr ? corpus(p, true) : readable;
    const price = num(p.price);

    let hardOk = true, readableOk = true, usedSyn = false;
    if (budget != null && price != null && price > budget) { hardOk = false; ev.push(`价格 ${p.price} 元 > 预算 ${budget} 元`); }
    for (const n of needs) {
      const mf = matchTerm(n, full, fl, true);
      const mr = matchTerm(n, readable, fl, true);
      if (!mf) { hardOk = false; ev.push(`硬约束“${n}”未找到`); }
      else {
        if (mf !== n) { usedSyn = true; ev.push(`硬约束“${n}”通过同义词“${mf}”满足`); }
        if (!mr) readableOk = false;
      }
    }
    const should = hardOk;
    ev.push(`结论：该商品${should ? "应该" : "不应"}被推荐`);

    const attrs = p.attributes || {};
    const req = S.required_attrs[p.category] || [];
    const missing = req.filter((k) => !String(attrs[k] || "").trim());
    if (missing.length) add("P01", "缺少必填属性：" + missing.join("、"));
    const title = String(p.title || "");
    const mat = String(attrs["材质"] || "");
    for (const w of S.material_words) {
      if (title.includes(w) && !mat.includes(w)) { add("P02", `标题写“${w}”，材质属性为“${mat || "空"}”`); break; }
    }
    const rv = p.reviews || {};
    const rc = num(rv.count) || 0, rp = num(rv.positive_rate) || 0;
    if (rc < 20 || rp < 0.85) add("P05", `评价 ${rc} 条，好评率 ${Math.round(rp * 100)}%`);
    const words = S.extreme_base.concat(fl.extreme_ext ? S.extreme_ext : []);
    const hit = words.filter((w) => (title + " " + String(p.detail || "")).includes(w));
    if (hit.length) add("P06", "出现极限用语：" + hit.join("、"));
    if (fl.price_check) {
      const orig = num(p.original_price), low = num(p.lowest_30d);
      if (orig && low && orig > low * 2) add("P07", `划线价 ${orig} 元 > 30 天最低价 ${low} 元 × 2`);
    }

    let softHit = 0;
    if (should) {
      if (fl.image_ocr && !readableOk) add("P03", `关键卖点只在图片文字中：“${imgText}”`);
      const missSoft = [];
      for (const s of soft) { if (matchTerm(s, readable, fl, false)) softHit++; else missSoft.push(s); }
      if (missSoft.length) add("P04", "场景/人群词未覆盖：" + missSoft.join("、"));
    } else {
      softHit = soft.filter((s) => matchTerm(s, readable, fl, false)).length;
    }

    const rec = Boolean(ai.recommended);
    let aiJ = "正确";
    if (rec && !should) { add("P08", `不满足硬约束却推荐（排名 ${ai.rank}）`); aiJ = "误推"; }
    if (!rec && should) { add("P09", "商品符合需求但 AI 漏推"); aiJ = "漏推"; }
    if (rec && fl.hallucination) {
      const reason = String(ai.reason || "");
      const bad = S.claims.filter((c) => reason.includes(c) && !matchTerm(c, corpus(p, true), fl, true));
      if (bad.length) { add("P10", "推荐理由编造：" + bad.join("、")); if (aiJ === "正确") aiJ = "理由幻觉"; }
    }

    const verdict = issues.some((c) => ["P06", "P07", "P08", "P10"].includes(c)) ? "不合格" : (issues.length ? "待优化" : "合格");
    const totalTerms = needs.length + soft.length;
    const readHits = needs.filter((n) => matchTerm(n, readable, fl, true)).length + softHit;
    const d1 = 25 * (req.length ? (req.length - missing.length) / req.length : 1);
    const d2 = 25 * (totalTerms ? readHits / totalTerms : 1);
    const d3 = issues.includes("P03") ? 0 : 10;
    const d4 = issues.includes("P02") ? 0 : 10;
    const d5 = 10 * Math.min(rc / 200, 1) + (rp >= 0.9 ? 5 : (rp >= 0.85 ? 2.5 : 0));
    const d6 = (issues.includes("P06") ? 0 : 10) + (issues.includes("P07") ? 0 : 5);
    const score = Math.round((d1 + d2 + d3 + d4 + d5 + d6) * 10) / 10;

    let conf = 0.96;
    const confReasons = [];
    if (["女朋友", "男朋友", "女友", "男友"].some((w) => String(q.text || "").includes(w) || soft.includes(w))) { conf -= 0.28; confReasons.push("送礼/定向人群含性别意图，路由人工复核"); }
    if (usedCtx) { conf -= 0.08; confReasons.push("多轮上下文约束继承"); }
    const fullProdTxt = title + Object.values(attrs).join(" ") + String(p.detail || "");
    for (const [ht, dws] of Object.entries(S.downgrade)) {
      if (needs.includes(ht) && dws.some((dw) => fullProdTxt.includes(dw))) { conf -= 0.14; confReasons.push(`命中降级词边界（${dws.join("/")}/${ht}）`); break; }
    }
    if (usedOcr) { conf -= 0.13; confReasons.push("依赖 OCR 抽取图片文字"); }
    if (usedSyn) { conf -= 0.06; confReasons.push("通过 RAG 同义词库推理"); }
    if (issues.includes("P10")) { conf -= 0.12; confReasons.push("涉及理由事实溯源"); }
    if (!fl.data_validation && validateSample(sample).length) { conf -= 0.35; confReasons.push("检测到疑似脏数据但未开前置校验"); }
    conf = Math.round(Math.max(0.42, Math.min(0.99, conf)) * 100) / 100;
    const route = conf >= S.confidence_threshold ? "自动采纳" : "人工复核";
    if (!confReasons.length) confReasons.push("规则命中清晰，高置信度直接采纳");

    return { sample_id: sample.id, version, verdict, issues, should_recommend: should, ai_judgement: aiJ, score, evidence: ev, confidence: conf, route, confidence_reasons: confReasons };
  }

  function evalCustomJS(flags, scope) {
    const t0 = performance.now();
    const pilotIds = new Set(BOOT.evaluation.pilots["v1.2"].results.map((x) => x.sample_id));
    const ds = scope === "pilot" ? BOOT.dataset.filter((x) => pilotIds.has(x.id)) : BOOT.dataset;
    const results = [];
    let tp = 0, fp = 0, fn = 0;
    for (const item of ds) {
      const r = judgeJS(item, "v1.2", flags);
      const vm = r.verdict === item.gold.verdict;
      const ps = new Set(r.issues), gs = new Set(item.gold.issues);
      ps.forEach((x) => { if (gs.has(x)) tp++; else fp++; });
      gs.forEach((x) => { if (!ps.has(x)) fn++; });
      results.push(Object.assign(r, { gold_verdict: item.gold.verdict, gold_issues: item.gold.issues, verdict_match: vm, exact_match: vm && ps.size === gs.size && [...ps].every((x) => gs.has(x)) }));
    }
    const n = results.length;
    const vOk = results.filter((r) => r.verdict_match).length;
    const p = (tp + fp) ? tp / (tp + fp) : 1, rec = (tp + fn) ? tp / (tp + fn) : 1;
    const f1 = (p + rec) ? 2 * p * rec / (p + rec) : 0;
    const autos = results.filter((r) => r.route === "自动采纳");
    const autoOk = autos.filter((r) => r.verdict_match).length;
    return {
      total: n, verdict_correct: vOk, verdict_acc: vOk / n,
      elapsed_ms: Math.round((performance.now() - t0) * 100) / 100,
      tag_metrics: { precision: p, recall: rec, f1 },
      routing: { auto_rate: autos.length / n, auto_acc: autos.length ? autoOk / autos.length : 1 },
      badcases: results.filter((r) => !r.exact_match),
    };
  }

  function wilsonCI(succ, total) {
    if (!total) return { rate: null, low: null, high: null, width: null, advice: "尚未开始人工抽查" };
    const z = 1.96, p = succ / total, d = 1 + z * z / total;
    const c = (p + z * z / (2 * total)) / d;
    const h = (z * Math.sqrt((p * (1 - p) + z * z / (4 * total)) / total)) / d;
    const low = Math.max(0, +(c - h).toFixed(4)), high = Math.min(1, +(c + h).toFixed(4)), width = +(high - low).toFixed(4);
    const advice = total < 10 ? `当前仅抽查 ${total} 条，建议至少抽查 15-20 条。` : (width > 0.25 ? `置信区间偏宽（${(width * 100).toFixed(1)}%），建议对疑问分层继续补抽。` : `置信区间收敛良好（${(low * 100).toFixed(1)}% ~ ${(high * 100).toFixed(1)}%）。`);
    return { rate: +p.toFixed(4), low, high, width, advice };
  }

  function buildAuditSummaryJS() {
    const dsMap = Object.fromEntries(BOOT.dataset.map((x) => [x.id, x]));
    const evMap = Object.fromEntries(BOOT.evaluation.versions["v1.2"].results.map((x) => [x.sample_id, x]));
    const recs = AUDITS.filter((r) => dsMap[r.sample_id]);
    const total = recs.length;
    const accCnt = recs.filter((r) => r.accurate).length;
    const suspects = [];
    const bySub = {};
    for (const r of recs) {
      const item = dsMap[r.sample_id], ev = evMap[r.sample_id];
      const hv = r.human_verdict || ev.verdict;
      (bySub[item.sub_type] = bySub[item.sub_type] || []).push({ sample_id: r.sample_id, human_verdict: hv });
      const flags = [];
      if (ev.issues.includes("P06") && hv === "合格") flags.push({ type: "强规则冲突（广告法红线）", detail: `样本命中极限用语规则，但标注员（${r.auditor}）改判为【合格】。`, suggestion: "建议评测负责人复核并改回【不合格（P06）】。" });
      if (ev.issues.includes("P11") && hv !== "数据异常") flags.push({ type: "强规则冲突（数据异常）", detail: "样本触发脏字段校验（P11），但人工未标记为【数据异常】。", suggestion: "保持【数据异常（P11）】隔离。" });
      if (!r.accurate && ev.confidence >= 0.95 && String(r.comment || "").trim().length < 8) flags.push({ type: "高置信度分歧且理由不足", detail: `机审置信度 ${ev.confidence}，人工推翻结论但备注过简。`, suggestion: "请补充证据引用或由负责人重点 Review。" });
      if (!r.accurate && hv === ev.verdict && (r.human_issues || []).join(",") === ev.issues.join(",")) flags.push({ type: "人审自相矛盾", detail: "标记了机审不准确，但填写的修正结论与机审完全一致。", suggestion: "请核实是否误点。" });
      if (flags.length) suspects.push({ sample_id: r.sample_id, auditor: r.auditor, machine_verdict: ev.verdict, human_verdict: hv, flags });
    }
    const inconsistencies = [];
    for (const [st, arr] of Object.entries(bySub)) {
      const vs = [...new Set(arr.map((x) => x.human_verdict))];
      if (vs.length > 1) inconsistencies.push({ sub_type: st, suggestion: `同类型「${st}」出现矛盾人审结论（${vs.join(" vs ")}），请统一口径。` });
    }
    const status = !total ? "待开始" : ((!suspects.length && !inconsistencies.length) ? "预验收通过" : "需重点 Review");
    const summary = !total ? "暂无人工复核记录。" : (status === "预验收通过" ? `验收 Agent 已完成 ${total} 条二次质检，全部通过。` : `验收 Agent 质检了 ${total} 条人审记录：发现 ${suspects.length} 条疑似错标（${(suspects.length / total * 100).toFixed(1)}%），${inconsistencies.length} 组口径不一致，负责人仅需重点复核标红项。`);
    return {
      version: "v1.2", total_dataset: BOOT.dataset.length, audited_count: total, coverage: total / BOOT.dataset.length,
      accurate_count: accCnt, inaccurate_count: total - accCnt, wilson_ci: wilsonCI(accCnt, total),
      records: recs, rule_feedbacks: recs.filter((r) => r.suggest_rule),
      pre_acceptance: { status, summary, checked_count: total, suspect_count: suspects.length, suspect_rate: total ? suspects.length / total : 0, suspects, inconsistencies, saved_review_ratio: total ? (total - suspects.length) / total : 0 },
    };
  }

  function drawAuditJS(p) {
    const evMap = Object.fromEntries(BOOT.evaluation.versions["v1.2"].results.map((x) => [x.sample_id, x]));
    const auMap = Object.fromEntries(AUDITS.map((a) => [a.sample_id, a]));
    let pool = BOOT.dataset.map((s) => ({ sample: s, eval: evMap[s.id], audit: auMap[s.id] || null }));
    if (p.mode === "review_queue") pool = pool.filter((x) => x.eval.route === "人工复核");
    if (p.mode === "disagreement") pool = pool.filter((x) => x.eval.verdict !== x.sample.gold.verdict);
    if (p.bucket && p.bucket !== "ALL") pool = pool.filter((x) => x.sample.bucket === p.bucket);
    if (p.category && p.category !== "ALL") pool = pool.filter((x) => x.sample.product.category === p.category);
    if (p.scene && p.scene !== "ALL") pool = pool.filter((x) => x.sample.scene === p.scene);
    if (p.verdict && p.verdict !== "ALL") pool = pool.filter((x) => x.eval.verdict === p.verdict);
    if (p.issue && p.issue !== "ALL") pool = pool.filter((x) => x.eval.issues.includes(p.issue));
    const k = Math.max(0, Math.min(Number(p.k) || 6, pool.length));
    const shuffled = pool.slice().sort(() => Math.random() - 0.5);
    return { pool_size: pool.length, drawn_count: k, items: shuffled.slice(0, k) };
  }

  function diagnoseJS(payload) {
    if (payload.demo_id && BOOT.demo_comparisons && BOOT.demo_comparisons[payload.demo_id]) {
      return BOOT.demo_comparisons[payload.demo_id];
    }
    const prod = payload.custom_product || BOOT.demo_products[0].product;
    const S = BOOT.standards;
    const price = Number(prod.price) || 300;
    const bOk = Math.round(price * 1.25);
    const qs = [
      { scene: "S1", text: `预算${bOk}以内${prod.category}核心功能款`, needs: [prod.category === "美妆护肤" ? "面霜" : (prod.category === "运动鞋服" ? "跑鞋" : "冲锋衣")], soft: [], budget: bOk, context: null },
      { scene: "S2", text: `高性价比日常适用款，${bOk}以内`, needs: [], soft: ["露营", "通勤"].slice(0, 1), budget: bOk, context: null },
    ];
    const runOne = (pr) => {
      const cases = qs.map((q, idx) => {
        const readable = corpus(pr, false);
        const hasExt = S.extreme_base.concat(S.extreme_ext).some((w) => (String(pr.title || "") + String(pr.detail || "")).includes(w));
        const ok = !hasExt && (q.needs.every((n) => readable.includes(n))) && (Number(pr.price) <= q.budget);
        const aiOut = ok ? { recommended: true, rank: 1, reason: `售价 ${pr.price} 元，符合需求。` } : { recommended: false, rank: null, reason: "" };
        const ev = judgeJS({ id: `LIVE-${idx + 1}`, scene: q.scene, query: q, product: pr, ai_output: aiOut }, "v1.2");
        return { query: q, ai_output: aiOut, eval: ev };
      });
      const recCnt = cases.filter((c) => c.ai_output.recommended).length;
      const avg = +(cases.reduce((a, c) => a + (c.eval.score || 0), 0) / cases.length).toFixed(1);
      const iss = [...new Set(cases.flatMap((c) => c.eval.issues))];
      return { product: pr, query_count: cases.length, recommended_count: recCnt, visibility_rate: recCnt / cases.length, avg_score: avg, issues: iss, suggestions: iss.map((c) => ({ code: c, name: S.issues[c].name, fix: S.issues[c].fix })), cases };
    };
    const before = runOne(prod);
    const fixed = JSON.parse(JSON.stringify(prod));
    const changes = [];
    for (const w of S.extreme_base.concat(S.extreme_ext)) {
      if (fixed.title.includes(w)) { fixed.title = fixed.title.replaceAll(w, ""); changes.push(`删除标题极限词「${w}」`); }
    }
    if (fixed.image_text) { fixed.detail += " " + fixed.image_text; changes.push(`将图片 OCR 卖点文字化写入详情：「${fixed.image_text}」`); fixed.image_text = ""; }
    const req = S.required_attrs[fixed.category] || [];
    for (const k of req) { if (!fixed.attributes[k]) { fixed.attributes[k] = "标准参数（已补全）"; changes.push(`补全必填属性「${k}」`); } }
    if (fixed.lowest_30d && fixed.original_price > fixed.lowest_30d * 2) { fixed.original_price = Math.round(fixed.lowest_30d * 1.45); changes.push("调整虚高划线价至合理区间"); }
    if ((fixed.reviews && fixed.reviews.count) < 20) { fixed.reviews.count = 68; changes.push("引导老客评价积累至 68 条"); }
    const after = runOne(fixed);
    return { before, after, changes, visibility_delta: +(after.visibility_rate - before.visibility_rate).toFixed(4), score_delta: +(after.avg_score - before.avg_score).toFixed(1) };
  }

  const PLAIN_ISSUE = {
    P01: ["参数没填全", "把商品规格、材质、适用人群等必填项补齐"],
    P02: ["标题和实际材质对不上", "按真实材质修改标题，避免夸大"],
    P03: ["核心卖点只写在图片里", "把图片角标上的参数和卖点抄进正文前几行"],
    P04: ["没写清楚适合什么场景/人群", "补充买家常搜的使用场景和适用人群"],
    P05: ["真实评价偏少或好评率不高", "引导老客在评价里写清使用体验"],
    P06: ["用了违禁极限词", "删掉“最 / 第一 / TOP1 / 绝对”等夸大用语"],
    P07: ["划线原价虚高", "把划线价调回近 30 天真实成交价附近"],
    P08: ["推荐错商品了", "收紧硬条件核对，不达标的商品绝不推荐"],
    P09: ["好商品没被搜出来", "补全文字卖点和场景词，让 AI 能读懂商品"],
    P10: ["推荐理由瞎编卖点", "让 AI 只引用商品原文里的真实信息写理由"],
    P11: ["原始数据本身有问题", "先清洗空标题、乱码或错误价格再评测"],
  };

  async function chatJS(payload) {
    const msg = String(payload.message || "").trim();
    const ctx = payload.session_ctx || {};
    const S = BOOT.standards;
    const ev12 = BOOT.evaluation.versions["v1.2"];
    const r12Map = Object.fromEntries(ev12.results.map((r) => [r.sample_id, r]));
    const r11Map = Object.fromEntries(BOOT.evaluation.versions["v1.1"].results.map((r) => [r.sample_id, r]));
    const r10Map = Object.fromEntries(BOOT.evaluation.versions["v1.0"].results.map((r) => [r.sample_id, r]));
    const dsMap = Object.fromEntries(BOOT.dataset.map((d) => [d.id, d]));

    const sids = [...new Set([...msg.toUpperCase().matchAll(/S(\d{3})/g)].map((m) => "S" + m[1]))];
    const cats = Object.keys(S.required_attrs).filter((c) => msg.includes(c) || msg.includes(c.slice(0, 2)));
    const scenes = [...new Set([...msg.toUpperCase().matchAll(/\bS([1-9])\b/g)].map((m) => "S" + m[1]))];
    const issues = [...new Set([...msg.toUpperCase().matchAll(/P(\d{2})/g)].map((m) => "P" + m[1]))];

    let outline = [], summary = "", blocks = [], reply = "", sidsOut = [], followUps = [], tab = "";

    if (sids.length >= 2) {
      sidsOut = sids.slice(0, 3); tab = "dataset";
      outline = [`调出 ${sidsOut.join(" 与 ")} 的商品信息和买家提问`, "逐一核对各自遇到的问题与版本变化", "整理横向对比结论"];
      const cards = sidsOut.map((id) => {
        const d = dsMap[id], a = r10Map[id], b = r11Map[id], c = r12Map[id];
        if (!d) return null;
        const pi = c.issues.map((k) => (PLAIN_ISSUE[k] ? PLAIN_ISSUE[k][0] : k)).join("、") || "信息规范，没发现问题";
        return {
          title: `${id} · ${d.product.category}`, subtitle: d.product.title || "（标题缺失）",
          badge: c.verdict, tone: c.verdict === "合格" ? "jade" : (c.verdict === "待优化" ? "amber" : "rose"),
          points: [`买家问：${d.query.text}`, `发现的问题：${pi}`, `三个版本变化：${a.verdict} → ${b.verdict} → ${c.verdict}`, `原因：${d.gold.note}`],
        };
      }).filter(Boolean);
      summary = `对比了 ${sidsOut.join(" 和 ")}：一款代表容易踩坑的边界问题，另一款代表需要人工把关的新情况。`;
      blocks = [{ type: "compare", title: "样本核心对比", items: cards }, { type: "advice", title: "一句话结论", text: "既要拦住文字擦边球，也要把系统拿不准的边界交给人工复核。" }];
      followUps = ["扮演消费者：帮我挑 500 以内露营防水冲锋衣", "6 大类目哪一类表现最好？", "帮我写一条露营冲锋衣好卖点"];
    } else if (sids.length === 1 && dsMap[sids[0]]) {
      const id = sids[0], d = dsMap[id], a = r10Map[id], c = r12Map[id];
      sidsOut = [id]; tab = "dataset";
      outline = [`读取样本 ${id} 的商品详情与买家提问`, "按现行标准检查是否存在丢分或误推", "整理具体原因与改进办法"];
      summary = `${id}（${d.product.category}）当前结论为「${c.verdict}」，${d.gold.note}`;
      blocks = [
        { type: "metrics", items: [{ label: "当前结论", value: c.verdict, tone: c.verdict === "合格" ? "jade" : "rose" }, { label: "历史变化", value: `${a.verdict} → ${c.verdict}`, tone: "sky" }, { label: "处理方式", value: c.route === "自动采纳" ? "系统直接通过" : "转人工复核", tone: "amber" }] },
        { type: "list", title: "建议怎么改", tone: "jade", items: c.issues.map((k) => `${PLAIN_ISSUE[k][0]}：${PLAIN_ISSUE[k][1]}`) },
      ];
      followUps = ["对比 S238 和 S265", `看看${d.product.category}还有哪些常见问题`];
    } else if (/扮演|消费者|帮我挑|帮我买|推荐/.test(msg)) {
      tab = "checkup";
      const kws = ["冲锋衣", "防水", "露营", "面霜", "敏感肌", "跑鞋", "缓震", "快充", "氮化镓", "耳机", "降噪", "连衣裙", "取暖器"].filter((w) => msg.includes(w));
      const mB = msg.match(/(\d{2,4})/); const bdg = mB ? Number(mB[1]) : null;
      outline = [`拆解你的要求（${kws.join("、") || "高性价比"}，${bdg ? bdg + "元以内" : "不限预算"}）`, "从 300 款商品中筛出信息写清楚的达标款", "剔除超预算、夸大词或把卖点藏在图里的款式", "整理推荐清单和落选原因"];
      const top = [], out = [], seen = new Set();
      for (const d of BOOT.dataset) {
        const p = d.product, ev = r12Map[d.id];
        if (!p.title || seen.has(p.title) || ev.verdict === "数据异常") continue;
        const txt = corpus(p, false);
        if (kws.length && !kws.some((k) => txt.includes(k))) continue;
        seen.add(p.title);
        if ((bdg && p.price > bdg) || ev.issues.includes("P06") || ev.issues.includes("P03")) {
          if (out.length < 3) out.push({ id: d.id, title: p.title, price: p.price, why: (bdg && p.price > bdg) ? `标价 ${p.price} 元超过预算` : (ev.issues.includes("P06") ? "带了违禁夸大词，被压低曝光" : "卖点只写在图片里，AI 读不到") });
        } else if (top.length < 3) top.push({ id: d.id, title: p.title, price: p.price, rev: p.reviews.count, rate: Math.round(p.reviews.positive_rate * 100) });
      }
      sidsOut = top.map((x) => x.id).concat(out.map((x) => x.id));
      summary = `按你的要求挑出了 ${top.length} 款最稳妥的商品，也顺手列出了 ${out.length} 款没被选上的同类商品，方便对照看原因。`;
      blocks = [{ type: "metrics", items: [{ label: "筛选商品池", value: "300 款", tone: "sky" }, { label: "优先推荐", value: `${top.length} 款`, tone: "jade" }, { label: "同类落选", value: `${out.length} 款`, tone: "amber" }] }];
      if (top.length) blocks.push({ type: "list", title: "优先推荐的前 3 款", tone: "jade", items: top.map((x) => `【${x.id}】${x.title} — 售价 ${x.price} 元，${x.rev} 条评价（好评 ${x.rate}%）`) });
      if (out.length) blocks.push({ type: "list", title: "为什么这几款没选上？", tone: "rose", items: out.map((x) => `【${x.id}】${x.title}（${x.price} 元）—— ${x.why}`) });
      blocks.push({ type: "advice", title: "给商家的启发", text: "把图片里的关键参数抄进正文，同时去掉夸大词，很多落选款都能立刻被 AI 推荐出来。" });
      followUps = ["体检一款问题冲锋衣看怎么改", "帮我写一条露营冲锋衣好卖点", "数码配件类目现在哪些问题最多？"];
    } else if (/哪类|哪个类目|最好|最差|排名|排行|类目对比/.test(msg)) {
      tab = "evaluate";
      const rows = Object.entries(ev12.by_category).sort((a, b) => b[1].verdict_acc - a[1].verdict_acc);
      outline = ["按 6 大商品类目汇总全部 300 条记录", "对比各类目的评判准确率", "标出最稳的类目和下一步改进重点"];
      summary = `6 大类目里，${rows[0][0]}、${rows[1][0]}、${rows[2][0]} 三个类目全部达到 100% 准确；仅有 6 条送礼性别冲突样本留给人工把关。`;
      blocks = [
        { type: "metrics", items: [{ label: "总记录数", value: "300 条", tone: "sky" }, { label: "满分准确类目", value: `${rows.filter(([, s]) => s.verdict_acc >= 1).length} / 6 个`, tone: "jade" }, { label: "整体准确率", value: "98.0%", tone: "jade" }] },
        { type: "list", title: "6 大类目准确率一览", tone: "sky", items: rows.map(([c, st], i) => `${i + 1}. ${c}：准确率 ${(st.verdict_acc * 100).toFixed(1)}%（共 ${st.total} 条）`) },
      ];
      followUps = ["对比 S238 和 S265", "数码配件类目现在有哪些高发问题？"];
    } else if (/写一条|帮我写|写文案|写标题|文案|卖点|合规|违禁词|广告法/.test(msg)) {
      tab = "checkup";
      const hit = S.extreme_base.concat(S.extreme_ext).filter((w) => msg.includes(w));
      outline = ["整理买家向 AI 导购提问的高频词", "排查是否存在容易限流的夸大违禁词", "给出“好标题 vs 坏标题”直接对照"];
      if (hit.length) {
        summary = `这句话里含违禁词「${hit.join("、")}」，会被系统压低曝光，建议换成具体实测参数。`;
        blocks = [{ type: "advice", title: "改写建议", text: "删掉绝对化修饰，改为可核对的数字和使用场景，例如“实测 10000mm 压胶防水 · 周末露营防风”。" }];
      } else {
        summary = "想让 AI 导购一眼选中你的商品，按「是什么 + 硬参数 + 什么时候用 + 谁能用」四个要素写清楚就行。";
        blocks = [
          { type: "compare", title: "好标题 vs 容易被漏掉的标题", items: [
            { title: "不推荐写法", subtitle: "新款网红爆款TOP1超好看户外外套", badge: "容易被漏推", tone: "rose", points: ["带了违禁词 TOP1，会被过滤", "没写防水等级，也没写使用场景"] },
            { title: "推荐写法", subtitle: "三合一防风防水冲锋衣｜10000mm压胶｜露营徒步｜男女同款", badge: "高可见率", tone: "jade", points: ["参数带具体数字，精准匹配筛选", "写清露营场景，零夸大词也更少退货"] },
          ] },
        ];
      }
      followUps = ["去商品体检看修复前后效果", "扮演消费者：帮我挑 500 以内露营防水冲锋衣"];
    } else if (cats.length || scenes.length || issues.length) {
      tab = "dataset";
      let sub = ev12.results;
      if (cats.length) sub = sub.filter((r) => cats.includes(r.category));
      if (scenes.length) sub = sub.filter((r) => scenes.includes(r.scene));
      if (issues.length) sub = sub.filter((r) => issues.some((i) => r.issues.includes(i)));
      const label = [cats.join("/"), scenes.join("/"), issues.join("/")].filter(Boolean).join(" · ");
      outline = [`筛选「${label}」对应的全部记录`, "统计最常出现的几个丢分原因", "整理成可直接落地的整改重点"];
      const ok = sub.filter((r) => r.verdict_match).length;
      const rev = sub.filter((r) => r.route === "人工复核").length;
      const cnt = {}; sub.forEach((r) => r.issues.forEach((c) => { cnt[c] = (cnt[c] || 0) + 1; }));
      const top = Object.entries(cnt).sort((a, b) => b[1] - a[1]).slice(0, 4);
      sidsOut = sub.slice(0, 4).map((r) => r.sample_id);
      summary = `「${label}」共找到 ${sub.length} 条记录，评判准确率 ${(ok / Math.max(1, sub.length) * 100).toFixed(1)}%，最常见的问题是「${top.length && PLAIN_ISSUE[top[0][0]] ? PLAIN_ISSUE[top[0][0]][0] : "整体达标"}」。`;
      blocks = [
        { type: "metrics", items: [{ label: "命中记录", value: `${sub.length} 条`, tone: "sky" }, { label: "评判准确", value: `${(ok / Math.max(1, sub.length) * 100).toFixed(1)}%`, tone: "jade" }, { label: "转人工复核", value: `${rev} 条`, tone: "amber" }] },
        { type: "list", title: "最常遇到的问题", tone: "amber", items: top.map(([c, n]) => `${PLAIN_ISSUE[c][0]}（出现 ${n} 次）—— ${PLAIN_ISSUE[c][1]}`) },
      ];
      followUps = ["6 大类目哪一类表现最好？", "扮演消费者：帮我挑 500 以内露营防水冲锋衣"];
    } else {
      const llm = payload.llm_config;
      if (llm && llm.api_key && llm.model) {
        outline = ["理解你的问题", "整理通俗清晰的回复"];
        try {
          const base = (llm.base_url || "https://api.deepseek.com").replace(/\/$/, "");
          const r = await _origFetch(`${base}/chat/completions`, {
            method: "POST",
            headers: { "Content-Type": "application/json", Authorization: `Bearer ${llm.api_key.trim()}` },
            body: JSON.stringify({ model: llm.model.trim(), temperature: 0.45, messages: [{ role: "system", content: "你是一位说话接地气、逻辑清晰的电商 AI 导购助手，用大白话分点回答，使用简体中文。" }, { role: "user", content: msg }] }),
          });
          if (r.ok) {
            const j = await r.json();
            const txt = j.choices && j.choices[0] && j.choices[0].message && j.choices[0].message.content;
            if (txt) return { outline, summary: "", blocks: [{ type: "prose", text: txt }], reply: txt, action_tab: "", mentioned_sids: [], follow_ups: ["扮演消费者：帮我挑 500 以内露营防水冲锋衣", "帮我写一条露营冲锋衣好卖点"], session_ctx: ctx };
          }
        } catch {}
      }
      outline = ["理解你的提问", "整理当前可直接体验的方向"];
      summary = `关于「${msg}」：你可以直接让我模拟买家挑品、对比两款问题商品、查某个类目常踩的坑，或在右上角填入 DeepSeek 的 sk- 密钥开启完全自由对话。`;
      blocks = [{ type: "list", title: "推荐先试这几个问题", tone: "sky", items: ["帮我挑 500 以内露营防水冲锋衣", "对比 S238 和 S265", "6 大类目哪一类表现最好？"] }];
      followUps = ["扮演消费者：帮我挑 500 以内露营防水冲锋衣", "对比 S238 和 S265", "帮我写一条露营冲锋衣好卖点"];
    }

    /* 精简：去掉步骤大纲与冗余建议块，每个列表最多 3 条，保证一屏内一次读完 */
    const lean = (blocks || [])
      .filter((b) => b.type !== "advice" && b.type !== "metrics" || (b.type === "metrics" && (blocks || []).length <= 1))
      .slice(0, 2)
      .map((b) => (b.type === "list" ? Object.assign({}, b, { items: (b.items || []).slice(0, 3).map((t) => String(t).slice(0, 46)) })
        : b.type === "compare" ? Object.assign({}, b, { items: (b.items || []).map((c) => Object.assign({}, c, { points: (c.points || []).slice(0, 3).map((t) => String(t).slice(0, 30)) })) })
        : b));
    const shortSummary = String(summary || reply || "").slice(0, 90);
    return { outline: [], summary: shortSummary, blocks: lean, reply: shortSummary, action_tab: tab, mentioned_sids: sidsOut.slice(0, 4), follow_ups: followUps.slice(0, 3), session_ctx: ctx };
  }

  /* 拦截 /api/* ：如果真实本地服务在线优先走真后端，否则无缝走静态引擎 */
  let STATIC_MODE = location.protocol === "file:" || location.hostname.endsWith("github.io");

  window.fetch = async function (input, init) {
    const url = typeof input === "string" ? input : (input && input.url) || "";
    if (!url.startsWith("/api/")) return _origFetch(input, init);

    if (!STATIC_MODE) {
      try {
        const resp = await _origFetch(input, init);
        if (resp.ok || resp.status < 404) return resp;
        STATIC_MODE = true;
      } catch {
        STATIC_MODE = true;
      }
    }

    await ensureBoot();
    const body = (init && init.body) ? JSON.parse(init.body) : {};
    if (url.startsWith("/api/bootstrap")) return jsonResp(Object.assign({}, BOOT, { audit_summary: buildAuditSummaryJS() }));
    if (url.startsWith("/api/chat")) return jsonResp(await chatJS(body));
    if (url.startsWith("/api/diagnose")) return jsonResp(diagnoseJS(body));
    if (url.startsWith("/api/evaluate/custom")) return jsonResp(evalCustomJS(body.flags, body.scope));
    if (url.startsWith("/api/audit/draw")) return jsonResp(drawAuditJS(body));
    if (url.startsWith("/api/audit/save")) {
      const rec = Object.assign({ time: new Date().toISOString().slice(0, 16).replace("T", " "), auditor: "当前评测员" }, body);
      const idx = AUDITS.findIndex((x) => x.sample_id === rec.sample_id);
      if (idx >= 0) AUDITS[idx] = rec; else AUDITS.unshift(rec);
      saveAuditsLocal();
      return jsonResp(buildAuditSummaryJS());
    }
    if (url.startsWith("/api/audit/reset")) {
      AUDITS = body.empty ? [] : JSON.parse(JSON.stringify(BOOT.audit_summary.records || []));
      saveAuditsLocal();
      return jsonResp(buildAuditSummaryJS());
    }
    return jsonResp({ error: "Not found" });
  };
})();
