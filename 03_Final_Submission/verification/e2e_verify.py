"""End-to-end HTTP verification against an isolated stack. Prints PASS/FAIL per check; never touches port 8000."""
import csv
import io
import sys

import httpx

BASE = sys.argv[1]
TOKEN = sys.argv[2]
assert not BASE.endswith(":8000"), "refusing to run against the existing stack"
H = {"X-Admin-Token": TOKEN}
c = httpx.Client(base_url=BASE, timeout=20)
results = []


def check(name, cond, info=""):
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  -- {info}" if info and not cond else ""))


def item(q, dma):
    return next(i for i in q["items"] if i["dma_id"] == dma)


def post(path, json=None, admin=False, **kw):
    return c.post(path, json=json, headers=H if admin else None, **kw)


# ---- startup / essential endpoints
check("GET /health 200", c.get("/health").status_code == 200)
r = c.get("/ready"); check("GET /ready ready=true", r.status_code == 200 and r.json()["ready"], r.text)
r = c.get("/"); check("GET / serves operator UI", r.status_code == 200 and "NRW Command" in r.text)
for s in ("app.js", "styles.css"):
    check(f"GET /static/{s} 200", c.get(f"/static/{s}").status_code == 200)
check("GET /docs 200", c.get("/docs").status_code == 200)
m = c.get("/metrics").text
check("GET /metrics exposes nh_* metrics", all(k in m for k in ("nh_http_requests_total", "nh_ingest_rows_total", "nh_case_db_up")))
for p in ("/api/status", "/api/queue", "/api/dmas", "/api/dmas/DMA-GUL-014/metrics", "/api/context", "/api/reports",
          "/api/data-quality", "/api/scenarios", "/api/cases", "/api/cases/meta", "/api/audit/export.csv"):
    check(f"GET {p} 200", c.get(p).status_code == 200)
st = c.get("/api/status").json()
check("status shows policy + model versions", st["policy_version"] == "fusion-policy-1.0" and st["model_versions"])

# ---- clean start for this isolated stack
post("/api/scenarios/reset?reset_cases=true", admin=True)
q = c.get("/api/queue").json()
check("baseline: 8 DMAs ranked", len(q["items"]) == 8)
check("baseline: top2 = GUL-014 + MDP-007", {i["dma_id"] for i in q["items"][:2]} == {"DMA-GUL-014", "DMA-MDP-007"})
check("baseline: factors visible, confidence + review_required present",
      all(i["factors"] and "confidence" in i and "review_required" in i for i in q["items"]))
check("baseline: no item auto-dispatches", all(i["auto_dispatch"] is False for i in q["items"]))
d = c.get("/api/queue/DMA-GUL-014").json()
check("detail: EN + BN explanation, conflicts/alternatives/human decisions",
      d["explanation"]["en"].startswith("PRIORITY CASE: DMA-GUL-014") and d["explanation"]["bn"] and d["alternatives"]
      and d["human_decisions"])
check("detail: all 4 roles contribute", all(d["roles"][r] for r in ("temporal", "hydraulic", "reports", "impact")))

# ---- case workflow (coordinator -> crew lead -> close), audit
r = post("/api/cases", {"dma_id": "DMA-GUL-014", "actor": "coordinator:verify"})
check("create case 201", r.status_code == 201, r.text); cid = r.json()["case_id"]
check("duplicate active case rejected 409", post("/api/cases", {"dma_id": "DMA-GUL-014", "actor": "x"}).status_code == 409)
check("resolve before assign rejected 409",
      post(f"/api/cases/{cid}/actions", {"action": "resolve", "actor": "x", "resolution_code": "other"}).status_code == 409)
r = post(f"/api/cases/{cid}/actions", {"action": "assign", "actor": "coordinator:verify", "owner": "coordinator:verify",
                                       "crew_id": "CREW-N1", "next_step": "Acoustic survey tonight"})
check("assign with owner + crew", r.status_code == 200 and r.json()["sent_to_crew"] == "CREW-N1"
      and r.json()["owner"] == "coordinator:verify", r.text)
check("escalate without note rejected 422", post(f"/api/cases/{cid}/actions", {"action": "escalate", "actor": "x"}).status_code == 422)
for a in ("acknowledge", "start"):
    check(f"{a} 200", post(f"/api/cases/{cid}/actions", {"action": a, "actor": "crew_lead:n1"}).status_code == 200)
check("note 200", post(f"/api/cases/{cid}/actions", {"action": "note", "actor": "nrw_analyst:a", "note": "checked"}).status_code == 200)
check("escalate with note 200", post(f"/api/cases/{cid}/actions",
                                     {"action": "escalate", "actor": "crew_lead:n1", "note": "need valve team"}).status_code == 200)
check("invalid resolution code rejected", post(f"/api/cases/{cid}/actions",
                                                {"action": "resolve", "actor": "x", "resolution_code": "bogus"}).status_code == 422)
r = post(f"/api/cases/{cid}/actions", {"action": "resolve", "actor": "crew_lead:n1", "resolution_code": "leak_repaired", "note": "clamped"})
check("resolve 200", r.status_code == 200 and r.json()["status"] == "resolved", r.text)
check("reopen with note 200", post(f"/api/cases/{cid}/actions", {"action": "reopen", "actor": "c", "note": "leak again"}).status_code == 200)
post(f"/api/cases/{cid}/actions", {"action": "assign", "actor": "c", "owner": "coordinator:verify", "crew_id": "CREW-N1"})
post(f"/api/cases/{cid}/actions", {"action": "acknowledge", "actor": "crew_lead:n1"})
post(f"/api/cases/{cid}/actions", {"action": "resolve", "actor": "crew_lead:n1", "resolution_code": "leak_repaired"})
r = post(f"/api/cases/{cid}/actions", {"action": "close", "actor": "coordinator:verify"})
ev = [e["action"] for e in r.json()["events"]]
check("close 200 + full audit trail", r.json()["status"] == "closed" and ev[0] == "create" and ev[-1] == "close" and len(ev) == 12, ev)
rows = list(csv.DictReader(io.StringIO(c.get("/api/audit/export.csv").text)))
check("audit CSV export has every event", sum(1 for x in rows if x.get("case_id") == cid) == len(ev), len(rows))

# review-required gate
q = c.get("/api/queue").json()
flag = next(i for i in q["items"] if i["review_required"] and i["next_step"]["code"] != "monitor")
cid2 = post("/api/cases", {"dma_id": flag["dma_id"], "actor": "coordinator:v"}).json()["case_id"]
r = post(f"/api/cases/{cid2}/actions", {"action": "assign", "actor": "c", "owner": "c"})
check("review_required case: assign without review note 422", r.status_code == 422)
r = post(f"/api/cases/{cid2}/actions", {"action": "assign", "actor": "c", "owner": "c", "review_note": "reviewed", "crew_id": "CREW-N1"})
check("review_required case: assign with review note 200", r.status_code == 200, r.text)
cid3 = post("/api/cases", {"dma_id": "DMA-DHN-003", "actor": "c"}).json()["case_id"]
check("busy crew CREW-N2 refused", post(f"/api/cases/{cid3}/actions", {"action": "assign", "actor": "c", "owner": "c",
                                                                      "crew_id": "CREW-N2", "review_note": "r"}).status_code == 409)

# ---- scenarios
post("/api/scenarios/reset?reset_cases=true", admin=True)
check("scenario apply without token 401", post("/api/scenarios/A/apply").status_code == 401)
r = post("/api/scenarios/A/apply", admin=True).json()
a = item(c.get("/api/queue").json(), "DMA-JTR-002")
check("A: billing artifact -> meter_review, not physical loss",
      "billing_artifact_suspected" in a["patterns"] and a["next_step"]["code"] == "meter_review" and r["scenario"]["rejected"] == 0)
post("/api/scenarios/reset", admin=True)
post("/api/scenarios/B/apply", admin=True)
b = c.get("/api/queue/DMA-DHN-003").json()
rep = b["roles"]["reports"]["details"]
check("B: verification-first, dedup, P4, conf<=0.5, review",
      b["next_step"]["code"] == "verify_reports" and rep["unique_incidents"] < rep["raw_count"] and b["confidence"] <= 0.5
      and b["review_required"] and any(x["rule"].startswith("P4") for x in b["conflicts"]),
      (b["next_step"], rep, b["confidence"]))
check("B: report flood does not outrank physical-evidence DMAs", b["rank"] > 2, b["rank"])
post("/api/scenarios/reset", admin=True)
post("/api/scenarios/C/apply", admin=True)
qc = c.get("/api/queue").json()
g, mm, dh = item(qc, "DMA-GUL-014"), item(qc, "DMA-MDP-007"), item(qc, "DMA-DHN-003")
check("C: degraded mode for GUL-014 + MDP-007 only", set(qc["degraded_dmas"]) == {"DMA-GUL-014", "DMA-MDP-007"} and dh["mode"] == "normal")
check("C: no high certainty (0.45 stale / 0.35 offline) + review",
      g["confidence"] <= 0.45 and mm["confidence"] <= 0.35 and g["review_required"] and mm["review_required"], (g["confidence"], mm["confidence"]))
check("C: timestamps shown (last live, metrics as of)",
      g["data_freshness"]["pressure_last_live_at"] == "2025-12-01T14:32:00Z" and g["data_freshness"]["metrics_as_of"])
post("/api/scenarios/reset", admin=True)
post("/api/scenarios/D/apply", admin=True)
dd = item(c.get("/api/queue").json(), "DMA-MDP-007")
check("D: multi-cause narrative (P5)", "multi-cause" in dd["primary_hypothesis"] and any(x["rule"].startswith("P5") for x in dd["conflicts"]))
post("/api/scenarios/reset", admin=True)
before = item(c.get("/api/queue").json(), "DMA-GUL-014")["priority_score"]
cid4 = post("/api/cases", {"dma_id": "DMA-GUL-014", "actor": "c"}).json()["case_id"]
post(f"/api/cases/{cid4}/actions", {"action": "assign", "actor": "c", "owner": "coordinator:owner-e", "crew_id": "CREW-N1"})
r = post("/api/scenarios/E/apply", admin=True).json()
ce = c.get(f"/api/cases/{cid4}").json()
after = item(c.get("/api/queue").json(), "DMA-GUL-014")["priority_score"]
check("E: case closed in audit, owner preserved, rank refreshed",
      r["cases_closed_by_work_order"] == [{"case_id": cid4, "wo_id": "WO-8831"}] and ce["status"] == "closed"
      and ce["owner"] == "coordinator:owner-e" and ce["events"][-1]["action"] == "work_order_closed" and after < before,
      (r.get("cases_closed_by_work_order"), ce["status"], before, after))
post("/api/scenarios/reset", admin=True)
post("/api/scenarios/B/apply", admin=True); post("/api/scenarios/C/apply", admin=True)
qbc = c.get("/api/queue").json()
check("B+C together on same baseline",
      item(qbc, "DMA-DHN-003")["next_step"]["code"] == "verify_reports" and item(qbc, "DMA-GUL-014")["mode"] == "degraded"
      and qbc["applied_scenarios"] == ["B", "C"])
post("/api/scenarios/reset", admin=True)

# ---- resilience
r = post("/api/ingest-test/invalid").json()
check("invalid_ingest.csv: 6/6 rejected", r["check"]["passed"] and r["check"]["rows_rejected"] == 6)
bad = "dma_id,ts,metered_consumption_kl,night_flow_kl_h,inflow_kl,data_quality_flags\nDMA-XXX-001,2025-12-02T00:00:00Z,1,1,1,ok\n"
r = c.post("/api/ingest/dma_metrics", content=bad, headers={**H, "Content-Type": "text/csv"}).json()
check("upload: unknown DMA rejected with reason", r["rejected"] == 1 and r["rejections"][0]["errors"][0]["code"] == "unknown_dma_id")
post("/api/admin/roles/reports", {"enabled": False}, admin=True)
q = c.get("/api/queue").json()
check("one role down: fused, gap surfaced", q["role_health"]["reports"]["status"] == "disabled"
      and all("reports" in i["gaps"] for i in q["items"]) and q["mode"] != "fallback")
post("/api/admin/roles/reports", {"enabled": True}, admin=True)
post("/api/admin/fusion", {"available": False}, admin=True)
q = c.get("/api/queue").json()
check("fusion down: fallback ranker, all review_required, no auto-dispatch",
      q["mode"] == "fallback" and all(i["review_required"] and not i["auto_dispatch"] for i in q["items"]))
post("/api/admin/fusion", {"available": True}, admin=True)
post("/api/admin/case-db", {"available": False}, admin=True)
check("case DB down: cases 503, queue still 200",
      c.get("/api/cases").status_code == 503 and c.get("/api/queue").status_code == 200
      and c.get("/ready").json()["checks"]["case_db"] is False)
post("/api/admin/case-db", {"available": True}, admin=True)
check("case DB restored", c.get("/api/cases").status_code == 200)

# leave persistent test data for the restart test
cp = post("/api/cases", {"dma_id": "DMA-MDP-007", "actor": "coordinator:persist"}).json()["case_id"]
post(f"/api/cases/{cp}/actions", {"action": "assign", "actor": "c", "owner": "coordinator:persist", "review_note": "r", "crew_id": "CREW-N1"})
print("PERSIST_CASE", cp)
fails = [n for n, ok in results if not ok]
print(f"SUMMARY {len(results) - len(fails)} passed, {len(fails)} failed")
sys.exit(1 if fails else 0)
