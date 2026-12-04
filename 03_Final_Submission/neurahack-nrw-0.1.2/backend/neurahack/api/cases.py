"""Human-owned cases with an append-only audit trail (PDF sections 2, 4, 6: assign -> act -> resolve/escalate).

SQLite keeps cases durable across restarts. Every transition writes an audit event with the actor,
wall-clock time, the data clock at that moment and the details. Events are never updated or deleted.
"""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

ACTIVE = ("open", "assigned", "acknowledged", "in_progress", "escalated")
# action -> (allowed from-states, to-state). "note" keeps the current state.
TRANSITIONS = {
    "assign": ({"open", "assigned", "escalated"}, "assigned"),
    "acknowledge": ({"assigned"}, "acknowledged"),
    "start": ({"acknowledged"}, "in_progress"),
    "escalate": ({"open", "assigned", "acknowledged", "in_progress"}, "escalated"),
    "resolve": ({"acknowledged", "in_progress", "escalated"}, "resolved"),
    "close": ({"resolved"}, "closed"),
    "reopen": ({"resolved"}, "open"),
    "note": (set(ACTIVE) | {"resolved"}, None),
}
RESOLUTION_CODES = {
    "leak_repaired", "no_leak_found", "false_positive_billing_artifact", "false_positive_demand_surge",
    "duplicate_reports_no_fault", "data_feed_issue", "referred_to_other_team", "other",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
  case_id TEXT PRIMARY KEY,
  dma_id TEXT NOT NULL,
  status TEXT NOT NULL,
  owner TEXT,
  sent_to_crew TEXT,
  assignee_role TEXT,
  next_step TEXT,
  hypothesis TEXT,
  priority_at_open REAL,
  confidence_at_open REAL,
  review_required_at_open INTEGER,
  linked_wo_ids TEXT,
  resolution_code TEXT,
  created_by TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS case_events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id TEXT NOT NULL,
  ts TEXT NOT NULL,
  data_clock TEXT,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  from_status TEXT,
  to_status TEXT,
  details TEXT
);
CREATE TABLE IF NOT EXISTS synced_wo_closures (sync_key TEXT PRIMARY KEY);
"""


class CaseError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class StorageUnavailable(Exception):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class CaseStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        self.simulate_outage = False  # resilience demo: "DB/cache issue"

    def _check(self) -> None:
        if self.simulate_outage:
            raise StorageUnavailable("case database unavailable (simulated outage)")

    def ping(self) -> bool:
        try:
            self._check()
            with self._lock:
                self._db.execute("SELECT 1").fetchone()
            return True
        except (StorageUnavailable, sqlite3.Error):
            return False

    # -- reads -------------------------------------------------------------------------------
    def _row(self, r: sqlite3.Row) -> dict:
        d = dict(r)
        d["linked_wo_ids"] = json.loads(d["linked_wo_ids"] or "[]")
        d["review_required_at_open"] = bool(d["review_required_at_open"])
        return d

    def get(self, case_id: str) -> dict:
        self._check()
        with self._lock:
            r = self._db.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if r is None:
            raise CaseError(404, f"case {case_id} not found")
        out = self._row(r)
        out["events"] = self.events(case_id)
        return out

    def list(self) -> list[dict]:
        self._check()
        with self._lock:
            rows = self._db.execute("SELECT * FROM cases ORDER BY created_at, case_id").fetchall()
        return [self._row(r) for r in rows]

    def events(self, case_id: str | None = None) -> list[dict]:
        self._check()
        with self._lock:
            if case_id:
                rows = self._db.execute("SELECT * FROM case_events WHERE case_id=? ORDER BY seq", (case_id,)).fetchall()
            else:
                rows = self._db.execute("SELECT * FROM case_events ORDER BY seq").fetchall()
        return [{**dict(r), "details": json.loads(r["details"] or "{}")} for r in rows]

    def active_for_dma(self) -> dict[str, dict]:
        return {c["dma_id"]: c for c in self.list() if c["status"] in ACTIVE}

    def crew_load(self) -> dict[str, int]:
        load: dict[str, int] = {}
        for c in self.list():
            if c["status"] in ACTIVE and c["sent_to_crew"]:
                load[c["sent_to_crew"]] = load.get(c["sent_to_crew"], 0) + 1
        return load

    def export_csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["seq", "case_id", "ts", "data_clock", "actor", "action", "from_status", "to_status", "details"])
        for e in self.events():
            w.writerow([e["seq"], e["case_id"], e["ts"], e["data_clock"], e["actor"], e["action"], e["from_status"],
                        e["to_status"], json.dumps(e["details"], ensure_ascii=False, sort_keys=True)])
        return buf.getvalue()

    # -- writes ------------------------------------------------------------------------------
    def _event(self, case_id: str, actor: str, action: str, frm: str | None, to: str | None, data_clock: str | None,
               details: dict) -> None:
        self._db.execute(
            "INSERT INTO case_events(case_id, ts, data_clock, actor, action, from_status, to_status, details) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (case_id, _now(), data_clock, actor, action, frm, to, json.dumps(details, ensure_ascii=False, sort_keys=True)))

    def create(self, item: dict, actor: str, linked_wo_ids: list[str], data_clock: str | None) -> dict:
        self._check()
        with self._lock:
            existing = self._db.execute(
                f"SELECT case_id FROM cases WHERE dma_id=? AND status IN ({','.join('?' * len(ACTIVE))})",
                (item["dma_id"], *ACTIVE)).fetchone()
            if existing:
                raise CaseError(409, f"{item['dma_id']} already has active case {existing['case_id']}")
            n = self._db.execute("SELECT COUNT(*) FROM cases").fetchone()[0] + 1
            case_id = f"CASE-{n:04d}"
            now = _now()
            self._db.execute(
                "INSERT INTO cases(case_id, dma_id, status, owner, sent_to_crew, assignee_role, next_step, hypothesis, "
                "priority_at_open, confidence_at_open, review_required_at_open, linked_wo_ids, created_by, created_at, "
                "updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (case_id, item["dma_id"], "open", None, None, None, item["next_step"]["text"], item["primary_hypothesis"],
                 item["priority_score"], item.get("confidence"), int(item["review_required"]), json.dumps(linked_wo_ids),
                 actor, now, now))
            self._event(case_id, actor, "create", None, "open", data_clock, {
                "rank": item.get("rank"), "priority_score": item["priority_score"], "confidence": item.get("confidence"),
                "review_required": item["review_required"], "mode": item["mode"], "policy_version": item["policy_version"],
                "hypothesis": item["primary_hypothesis"], "linked_wo_ids": linked_wo_ids})
            self._db.commit()
        return self.get(case_id)

    def act(self, case_id: str, action: str, actor: str, data_clock: str | None, *, owner: str | None = None,
            crew_id: str | None = None, assignee_role: str | None = None, note: str | None = None,
            review_note: str | None = None, resolution_code: str | None = None, next_step: str | None = None,
            crews: dict | None = None) -> dict:
        self._check()
        if action not in TRANSITIONS:
            raise CaseError(422, f"unknown action {action!r}; allowed: {sorted(TRANSITIONS)}")
        with self._lock:
            case = self.get(case_id)
            allowed, to = TRANSITIONS[action]
            frm = case["status"]
            if frm not in allowed:
                raise CaseError(409, f"cannot {action} a case in status {frm!r} (allowed from {sorted(allowed)})")
            details: dict = {}
            sets: dict = {}
            if action == "assign":
                if not owner:
                    raise CaseError(422, "assign requires an owner (the accountable person or role)")
                if case["review_required_at_open"] and not (review_note or "").strip():
                    raise CaseError(422, "this case was flagged review_required: a human review note is required "
                                         "before assignment (no auto-dispatch)")
                if crew_id:
                    crew = (crews or {}).get(crew_id)
                    if crew is None:
                        raise CaseError(422, f"unknown crew {crew_id}")
                    if crew["status"] != "available":
                        raise CaseError(409, f"crew {crew_id} is {crew['status']}, not available")
                    load = self.crew_load().get(crew_id, 0) - (1 if case["sent_to_crew"] == crew_id else 0)
                    if load >= (crew.get("max_jobs_per_shift") or 1):
                        raise CaseError(409, f"crew {crew_id} is at capacity ({load} active jobs)")
                    assignee_role = assignee_role or crew.get("assignee_role")
                sets.update(owner=owner, sent_to_crew=crew_id, assignee_role=assignee_role)
                details.update(owner=owner, sent_to_crew=crew_id, assignee_role=assignee_role,
                               review_note=review_note, previous_owner=case["owner"])
            if action == "resolve":
                if resolution_code not in RESOLUTION_CODES:
                    raise CaseError(422, f"resolve requires resolution_code in {sorted(RESOLUTION_CODES)}")
                sets["resolution_code"] = resolution_code
                details["resolution_code"] = resolution_code
            if action in ("escalate", "note", "reopen") and not (note or "").strip():
                raise CaseError(422, f"{action} requires a note explaining why")
            if next_step:
                sets["next_step"] = next_step
                details["next_step"] = next_step
            if note:
                details["note"] = note
            new_status = to or frm
            sets.update(status=new_status, updated_at=_now())
            self._db.execute(f"UPDATE cases SET {', '.join(f'{k}=?' for k in sets)} WHERE case_id=?",
                             (*sets.values(), case_id))
            self._event(case_id, actor, action, frm, new_status, data_clock, details)
            self._db.commit()
        return self.get(case_id)

    def sync_work_order_closures(self, work_order_audit: list[dict], data_clock: str | None) -> list[dict]:
        """Scenario E: a closed work order closes the linked active case in the audit trail.

        The closure was made by the field crew in the work-order system; this mirrors it. Owner is kept.

        Called after every scenario apply, so it re-scans the whole in-memory audit. Each case is closed at
        most once per closure (key ``case_id|wo_id|closed_at``). The key is per case, not per work order:
        the work-order audit lives in memory and starts empty after a reset or restart, while cases persist.
        A global per-work-order key would therefore stop a case created after a reset from ever being
        closed when the same closure is replayed. Keys in the old ``wo_id|closed_at`` form are ignored.
        """
        self._check()
        changed = []
        with self._lock:
            for a in work_order_audit:
                st = a.get("changes", {}).get("status", {})
                if st.get("to") != "closed":
                    continue
                closed_at = a["changes"].get("closed_at", {}).get("to")
                for c in self.list():
                    if c["status"] in ACTIVE and c["dma_id"] == a["dma_id"] and a["wo_id"] in c["linked_wo_ids"]:
                        key = f"{c['case_id']}|{a['wo_id']}|{closed_at}"
                        if self._db.execute("SELECT 1 FROM synced_wo_closures WHERE sync_key=?", (key,)).fetchone():
                            continue
                        resolution = a["changes"].get("resolution_code", {}).get("to") or "other"
                        notes = a["changes"].get("notes", {}).get("to")
                        self._db.execute("UPDATE cases SET status='closed', resolution_code=?, updated_at=? WHERE case_id=?",
                                         (resolution, _now(), c["case_id"]))
                        self._event(c["case_id"], "system:work-order-sync", "work_order_closed", c["status"], "closed",
                                    data_clock, {"wo_id": a["wo_id"], "closed_at": closed_at,
                                                 "resolution_code": resolution, "wo_notes": notes,
                                                 "owner_preserved": c["owner"], "assignee_role_preserved":
                                                     a.get("preserved", {}).get("assignee_role")})
                        self._db.execute("INSERT INTO synced_wo_closures(sync_key) VALUES (?)", (key,))
                        changed.append({"case_id": c["case_id"], "wo_id": a["wo_id"]})
            self._db.commit()
        return changed

    def reset(self) -> None:
        self._check()
        with self._lock:
            self._db.executescript("DELETE FROM case_events; DELETE FROM cases; DELETE FROM synced_wo_closures; "
                                   "DELETE FROM sqlite_sequence WHERE name='case_events';")
            self._db.commit()
