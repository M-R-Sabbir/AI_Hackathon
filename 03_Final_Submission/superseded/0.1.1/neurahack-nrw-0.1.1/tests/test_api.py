"""API, case workflow, scenario replay over HTTP and resilience toggles."""
import pytest
from fastapi.testclient import TestClient

from neurahack.api.app import create_app

TOKEN = "test-admin-token"
ADMIN = {"X-Admin-Token": TOKEN}


@pytest.fixture
def client(tmp_path, monkeypatch, data_dir):
    monkeypatch.setenv("NEURAHACK_ADMIN_TOKEN", TOKEN)
    app = create_app(data_dir=data_dir, db_path=tmp_path / "cases.sqlite3")
    with TestClient(app) as c:
        yield c


def test_health_ready_metrics(client):
    assert client.get("/health").json()["status"] == "ok"
    r = client.get("/ready")
    assert r.status_code == 200 and r.json()["ready"]
    client.get("/api/queue")
    m = client.get("/metrics").text
    assert "nh_http_requests_total" in m and "nh_ingest_rows_total" in m and "nh_role_runs_total" in m


def test_queue_has_visible_factors_and_versions(client):
    q = client.get("/api/queue").json()
    assert q["policy_version"] == "fusion-policy-1.0" and q["as_of"] == "2025-12-01T16:14:00Z"
    top = q["items"][0]
    assert top["factors"] and "confidence" in top and "review_required" in top
    detail = client.get(f"/api/queue/{top['dma_id']}").json()
    assert detail["explanation"]["en"] and detail["alternatives"] and detail["roles"]["temporal"]


def test_case_lifecycle_with_audit(client):
    c = client.post("/api/cases", json={"dma_id": "DMA-GUL-014", "actor": "coordinator:op-1"}).json()
    cid = c["case_id"]
    assert c["status"] == "open" and "WO-8831" in c["linked_wo_ids"]
    dup = client.post("/api/cases", json={"dma_id": "DMA-GUL-014", "actor": "coordinator:op-1"})
    assert dup.status_code == 409
    r = client.post(f"/api/cases/{cid}/actions", json={"action": "resolve", "actor": "x", "resolution_code": "other"})
    assert r.status_code == 409  # cannot resolve an unassigned case
    r = client.post(f"/api/cases/{cid}/actions",
                    json={"action": "assign", "actor": "coordinator:op-1", "owner": "coordinator:op-1", "crew_id": "CREW-N1"})
    assert r.status_code == 200, r.text
    assert r.json()["sent_to_crew"] == "CREW-N1" and r.json()["assignee_role"] == "crew_lead_night"
    for action in ("acknowledge", "start"):
        assert client.post(f"/api/cases/{cid}/actions", json={"action": action, "actor": "crew_lead:n1"}).status_code == 200
    r = client.post(f"/api/cases/{cid}/actions", json={"action": "resolve", "actor": "crew_lead:n1",
                                                        "resolution_code": "leak_repaired", "note": "clamped"})
    assert r.json()["status"] == "resolved"
    r = client.post(f"/api/cases/{cid}/actions", json={"action": "close", "actor": "coordinator:op-1"})
    events = r.json()["events"]
    assert [e["action"] for e in events] == ["create", "assign", "acknowledge", "start", "resolve", "close"]
    csv = client.get("/api/audit/export.csv").text
    assert csv.count(cid) == 6


def test_review_required_case_needs_human_review_note(client):
    q = client.get("/api/queue").json()
    flagged = next(i for i in q["items"] if i["review_required"] and i["next_step"]["code"] != "monitor")
    cid = client.post("/api/cases", json={"dma_id": flagged["dma_id"], "actor": "coordinator:a"}).json()["case_id"]
    r = client.post(f"/api/cases/{cid}/actions", json={"action": "assign", "actor": "coordinator:a", "owner": "coordinator:a"})
    assert r.status_code == 422 and "review" in r.json()["detail"]
    r = client.post(f"/api/cases/{cid}/actions", json={"action": "assign", "actor": "coordinator:a", "owner": "coordinator:a",
                                                        "review_note": "Checked evidence; multi-cause, send acoustic crew"})
    assert r.status_code == 200


def test_crew_capacity_and_busy_crew_enforced(client):
    ids = []
    for dma in ("DMA-GUL-014", "DMA-MDP-007", "DMA-DHN-003"):
        ids.append(client.post("/api/cases", json={"dma_id": dma, "actor": "c"}).json()["case_id"])
    body = {"action": "assign", "actor": "c", "owner": "c", "crew_id": "CREW-N1", "review_note": "reviewed"}
    assert client.post(f"/api/cases/{ids[0]}/actions", json=body).status_code == 200
    assert client.post(f"/api/cases/{ids[1]}/actions", json=body).status_code == 200
    r = client.post(f"/api/cases/{ids[2]}/actions", json=body)
    assert r.status_code == 409 and "capacity" in r.json()["detail"]
    r = client.post(f"/api/cases/{ids[2]}/actions", json={**body, "crew_id": "CREW-N2"})
    assert r.status_code == 409 and "busy" in r.json()["detail"]


def test_crew_held_by_case_is_not_double_allocated(client):
    cid = client.post("/api/cases", json={"dma_id": "DMA-GUL-014", "actor": "c"}).json()["case_id"]
    client.post(f"/api/cases/{cid}/actions", json={"action": "assign", "actor": "c", "owner": "c", "crew_id": "CREW-N1"})
    q = client.get("/api/queue").json()
    plan = {p["dma_id"]: p for p in q["crew_plan"]}
    assert plan["DMA-GUL-014"]["crew_id"] == "CREW-N1" and plan["DMA-GUL-014"]["via_case"]
    # CREW-N1 has 2 slots: one used by the case, so MDP-007 may still get the other one
    assert plan["DMA-MDP-007"]["crew_id"] == "CREW-N1"
    assert sum(1 for p in q["crew_plan"] if p["crew_id"] == "CREW-N1") == 2


def test_scenario_e_closes_case_in_audit_and_refreshes_rank(client):
    before = next(i for i in client.get("/api/queue").json()["items"] if i["dma_id"] == "DMA-GUL-014")
    cid = client.post("/api/cases", json={"dma_id": "DMA-GUL-014", "actor": "c"}).json()["case_id"]
    client.post(f"/api/cases/{cid}/actions", json={"action": "assign", "actor": "c", "owner": "coordinator:c",
                                                   "crew_id": "CREW-N1"})
    r = client.post("/api/scenarios/E/apply", headers=ADMIN).json()
    assert r["cases_closed_by_work_order"] == [{"case_id": cid, "wo_id": "WO-8831"}]
    case = client.get(f"/api/cases/{cid}").json()
    assert case["status"] == "closed" and case["owner"] == "coordinator:c" and case["resolution_code"] == "leak_repaired"
    assert case["events"][-1]["action"] == "work_order_closed"
    after = next(i for i in client.get("/api/queue").json()["items"] if i["dma_id"] == "DMA-GUL-014")
    assert after["priority_score"] < before["priority_score"]


def _assigned_gul014_case(client) -> str:
    c = client.post("/api/cases", json={"dma_id": "DMA-GUL-014", "actor": "coordinator:c"}).json()
    assert "WO-8831" in c["linked_wo_ids"]
    r = client.post(f"/api/cases/{c['case_id']}/actions",
                    json={"action": "assign", "actor": "coordinator:c", "owner": "coordinator:c",
                          "review_note": "Evidence reviewed; acoustic verification first."})
    assert r.status_code == 200 and r.json()["status"] == "assigned"
    return c["case_id"]


def _wo_closed_events(client, cid: str) -> list:
    return [e for e in client.get(f"/api/cases/{cid}").json()["events"] if e["action"] == "work_order_closed"]


def test_scenario_e_replayed_after_reset_closes_new_case(client):
    """Regression: an in-memory reset (cases kept) must not stop a later E replay from closing a new case."""
    assert client.post("/api/scenarios/E/apply", headers=ADMIN).json()["cases_closed_by_work_order"] == []
    client.post("/api/scenarios/reset", headers=ADMIN)
    cid = _assigned_gul014_case(client)
    r = client.post("/api/scenarios/E/apply", headers=ADMIN).json()
    assert r["cases_closed_by_work_order"] == [{"case_id": cid, "wo_id": "WO-8831"}]
    case = client.get(f"/api/cases/{cid}").json()
    assert case["status"] == "closed" and case["owner"] == "coordinator:c" and case["resolution_code"] == "leak_repaired"


def test_scenario_e_closes_each_case_once_across_resets(client):
    first = _assigned_gul014_case(client)
    assert client.post("/api/scenarios/E/apply", headers=ADMIN).json()["cases_closed_by_work_order"] == [
        {"case_id": first, "wo_id": "WO-8831"}]
    # later scenarios re-scan the same work-order audit: no second closure event
    assert client.post("/api/scenarios/B/apply", headers=ADMIN).json()["cases_closed_by_work_order"] == []
    client.post("/api/scenarios/reset", headers=ADMIN)
    second = _assigned_gul014_case(client)
    assert client.post("/api/scenarios/E/apply", headers=ADMIN).json()["cases_closed_by_work_order"] == [
        {"case_id": second, "wo_id": "WO-8831"}]
    assert len(_wo_closed_events(client, first)) == 1 and len(_wo_closed_events(client, second)) == 1
    assert client.get(f"/api/cases/{first}").json()["status"] == "closed"


def test_scenario_e_after_restart_with_legacy_sync_key(tmp_path, monkeypatch, data_dir):
    """Cases persist across restarts but the work-order audit does not. A database written by 0.1.0 holds a
    global ``wo_id|closed_at`` key; it must not block closing a case created later."""
    import sqlite3
    monkeypatch.setenv("NEURAHACK_ADMIN_TOKEN", TOKEN)
    db = tmp_path / "cases.sqlite3"
    with TestClient(create_app(data_dir=data_dir, db_path=db)) as c:
        assert c.post("/api/scenarios/E/apply", headers=ADMIN).json()["cases_closed_by_work_order"] == []
    con = sqlite3.connect(db)
    con.execute("INSERT OR IGNORE INTO synced_wo_closures(sync_key) VALUES ('WO-8831|2025-12-01T20:15:00Z')")
    con.commit()
    con.close()
    with TestClient(create_app(data_dir=data_dir, db_path=db)) as c:  # restart: baseline again, WO-8831 open
        cid = _assigned_gul014_case(c)
        r = c.post("/api/scenarios/E/apply", headers=ADMIN).json()
        assert r["cases_closed_by_work_order"] == [{"case_id": cid, "wo_id": "WO-8831"}]
        assert len(_wo_closed_events(c, cid)) == 1


def test_scenarios_b_and_c_over_http(client):
    assert client.post("/api/scenarios/B/apply").status_code == 401  # no token
    assert client.post("/api/scenarios/B/apply", headers={"X-Admin-Token": "wrong"}).status_code == 401
    rb = client.post("/api/scenarios/B/apply", headers=ADMIN).json()
    assert rb["scenario"]["rejected"] == 0
    rc = client.post("/api/scenarios/C/apply", headers=ADMIN).json()
    assert rc["mode"] == "degraded"
    st = client.get("/api/status").json()
    assert st["global_ingest_status"] == "degraded" and set(st["degraded_dmas"]) == {"DMA-GUL-014", "DMA-MDP-007"}
    client.post("/api/scenarios/reset", headers=ADMIN)
    assert client.get("/api/status").json()["applied_scenarios"] == []


def test_invalid_ingest_and_upload_validation(client):
    r = client.post("/api/ingest-test/invalid").json()
    assert r["check"]["passed"] and r["check"]["rows_rejected"] == 6
    bad = "dma_id,ts,metered_consumption_kl,night_flow_kl_h,inflow_kl,data_quality_flags\nDMA-XXX-001,2025-12-02T00:00:00Z,1,1,1,ok\n"
    r = client.post("/api/ingest/dma_metrics", content=bad, headers=ADMIN).json()
    assert r["rejected"] == 1 and r["rejections"][0]["errors"][0]["code"] == "unknown_dma_id"
    assert client.post("/api/ingest/crews", content=bad, headers=ADMIN).status_code == 404


def test_resilience_toggles(client):
    r = client.post("/api/admin/roles/reports", json={"enabled": False}, headers=ADMIN)
    assert r.status_code == 200
    q = client.get("/api/queue").json()
    assert q["role_health"]["reports"]["status"] == "disabled"
    client.post("/api/admin/roles/reports", json={"enabled": True}, headers=ADMIN)
    client.post("/api/admin/fusion", json={"available": False}, headers=ADMIN)
    q = client.get("/api/queue").json()
    assert q["mode"] == "fallback" and all(i["review_required"] for i in q["items"])
    client.post("/api/admin/fusion", json={"available": True}, headers=ADMIN)
    client.post("/api/admin/case-db", json={"available": False}, headers=ADMIN)
    assert client.get("/api/cases").status_code == 503
    assert client.get("/api/queue").status_code == 200  # read-only queue still served
    assert client.get("/ready").json()["checks"]["case_db"] is False
    client.post("/api/admin/case-db", json={"available": True}, headers=ADMIN)
    assert client.get("/api/cases").status_code == 200


def test_input_validation(client):
    assert client.post("/api/cases", json={"dma_id": "bad", "actor": "x"}).status_code == 422
    cid = client.post("/api/cases", json={"dma_id": "DMA-DHN-003", "actor": "x"}).json()["case_id"]
    r = client.post(f"/api/cases/{cid}/actions", json={"action": "escalate", "actor": "x"})
    assert r.status_code == 422  # escalation needs a note
    r = client.post(f"/api/cases/{cid}/actions", json={"action": "delete", "actor": "x"})
    assert r.status_code == 422


def test_admin_disabled_without_token(tmp_path, monkeypatch, data_dir):
    monkeypatch.delenv("NEURAHACK_ADMIN_TOKEN", raising=False)
    with TestClient(create_app(data_dir=data_dir, db_path=tmp_path / "c.db")) as c:
        assert c.post("/api/scenarios/B/apply").status_code == 503
        assert c.get("/").status_code == 200 and "NRW Command" in c.get("/").text
