# -*- coding: utf-8 -*-
"""
AI 导购可见性助手 Agent —— 本地 Web 服务（零第三方依赖）
启动方式：python3 app.py  （默认访问 http://127.0.0.1:8765）
"""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from core import standards as S
from core.agent import DEMO_PRODUCTS, agent_chat, run_demo_comparison
from core.dataset import load_dataset
from core.evaluate import compare_versions, evaluate_pilot, evaluate_version
from core.sampler import audit_summary, draw_sample, reset_audits, upsert_audit

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
SKILLS_DIR = os.path.join(BASE_DIR, "skills")
LLM_LOCAL_PATH = os.path.join(BASE_DIR, "data", "llm_local.json")


def _load_local_llm():
    if not os.path.exists(LLM_LOCAL_PATH):
        return {}
    try:
        with open(LLM_LOCAL_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_local_llm(cfg):
    os.makedirs(os.path.dirname(LLM_LOCAL_PATH), exist_ok=True)
    cur = _load_local_llm()
    if cfg.get("base_url") is not None:
        cur["base_url"] = cfg["base_url"].strip()
    if cfg.get("model") is not None:
        cur["model"] = cfg["model"].strip()
    if cfg.get("api_key"):
        cur["api_key"] = cfg["api_key"].strip()
    with open(LLM_LOCAL_PATH, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)
    return cur


def _public_llm_status():
    c = _load_local_llm()
    return {
        "has_local_key": bool(c.get("api_key")),
        "base_url": c.get("base_url", ""),
        "model": c.get("model", ""),
        "ready": bool(c.get("api_key") and c.get("model")),
    }


def _read_skills():
    out = {}
    for key, folder in [
        ("skill1", "visibility-standard"),
        ("skill2", "dataset-eval-iterate"),
        ("skill3", "random-audit"),
    ]:
        p = os.path.join(SKILLS_DIR, folder, "SKILL.md")
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                out[key] = {"name": folder, "path": p, "content": f.read()}
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, path):
        with open(path, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        raw = self.rfile.read(n).decode("utf-8")
        return json.loads(raw) if raw else {}

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            return self._send_html(os.path.join(WEB_DIR, "index.html"))

        if path == "/api/bootstrap":
            ds = load_dataset()
            comp = compare_versions(ds)
            summary = audit_summary(ds, version="v1.2")
            demo_default = run_demo_comparison(demo_id="DEMO-01", version="v1.2")
            return self._send_json({
                "standards": S.export(),
                "dataset": ds,
                "evaluation": comp,
                "audit_summary": summary,
                "demo_products": DEMO_PRODUCTS,
                "demo_default": demo_default,
                "skills": _read_skills(),
                "llm_status": _public_llm_status(),
            })

        if path == "/api/audit/summary":
            version = qs.get("version", ["v1.2"])[0]
            return self._send_json(audit_summary(load_dataset(), version=version))

        if path == "/api/skills":
            return self._send_json(_read_skills())

        self._send_json({"error": "Not found"}, status=404)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            payload = self._read_body()
        except Exception as e:
            return self._send_json({"error": f"Invalid JSON: {e}"}, status=400)

        ds = load_dataset()

        if path == "/api/chat":
            req_llm = payload.get("llm_config") or {}
            local_llm = _load_local_llm()
            merged_llm = {
                "base_url": req_llm.get("base_url") or local_llm.get("base_url") or "",
                "model": req_llm.get("model") or local_llm.get("model") or "",
                "api_key": req_llm.get("api_key") or local_llm.get("api_key") or "",
            }
            res = agent_chat(
                payload.get("message", ""),
                version=payload.get("version", "v1.2"),
                history=payload.get("history"),
                session_ctx=payload.get("session_ctx"),
                llm_config=merged_llm if merged_llm.get("api_key") else None,
            )
            return self._send_json(res)

        if path == "/api/llm/config":
            _save_local_llm(payload)
            return self._send_json(_public_llm_status())

        if path == "/api/diagnose":
            res = run_demo_comparison(
                demo_id=payload.get("demo_id", "DEMO-01"),
                custom_product=payload.get("custom_product"),
                version=payload.get("version", "v1.2"),
            )
            return self._send_json(res)

        if path == "/api/evaluate/custom":
            flags = payload.get("flags") or {}
            scope = payload.get("scope", "full")
            if scope == "pilot":
                rep = evaluate_pilot(ds, version="v1.2", custom_flags=flags)
            else:
                rep = evaluate_version(ds, version="v1.2", custom_flags=flags)
            return self._send_json(rep)

        if path == "/api/audit/draw":
            seed = payload.get("seed")
            if seed in ("", None):
                seed = None
            else:
                seed = int(seed)
            res = draw_sample(
                dataset=ds,
                version=payload.get("version", "v1.2"),
                k=int(payload.get("k", 8)),
                mode=payload.get("mode", "random"),
                bucket=payload.get("bucket", "ALL"),
                category=payload.get("category", "ALL"),
                scene=payload.get("scene", "ALL"),
                verdict=payload.get("verdict", "ALL"),
                issue=payload.get("issue", "ALL"),
                data_source=payload.get("data_source", "ALL"),
                seed=seed,
            )
            return self._send_json(res)

        if path == "/api/audit/save":
            upsert_audit(payload)
            return self._send_json(audit_summary(ds, version=payload.get("version", "v1.2")))

        if path == "/api/audit/reset":
            reset_audits(empty=bool(payload.get("empty", False)))
            return self._send_json(audit_summary(ds, version=payload.get("version", "v1.2")))

        self._send_json({"error": "Not found"}, status=404)


def run(port=8765):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"AI 导购可见性助手已启动：http://127.0.0.1:{port}")
    server.serve_forever()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8765"))
    run(port=port)
