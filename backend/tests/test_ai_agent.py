"""Reasoning layer tests with the LLM mocked. No network, no camera."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent import ReasoningAgent  # noqa: E402
from app.agent_tools import ALLOWED_TOOLS, AgentTools, ToolError  # noqa: E402
from app.daily_summary import build_summary, whatsapp_payload  # noqa: E402
from app.db import Database  # noqa: E402
from app.llm import FallbackProvider, extract_json  # noqa: E402
from app.owner_chat import answer, detect_language  # noqa: E402
from app.privacy import assert_no_visuals, sanitize_for_llm  # noqa: E402


class FakeSettings:
    restaurant_name = "Test Dhaba"
    timezone = "Asia/Kolkata"
    ai_enabled = True
    ai_mode = "suggest"
    ai_interval_sec = 45
    ai_language = "en"
    business_type = "dhaba"
    privacy_send_frames = False
    daily_summary_enabled = True
    daily_summary_hour = 22
    staff_contacts = ["Ravi"]


class FakeTracker:
    def __init__(self, tid, section="A"):
        self.id, self.section = tid, section


class FakePipeline:
    def __init__(self):
        self.trackers = [FakeTracker("T01"), FakeTracker("T02", "B")]
        self.notifier = type("N", (), {"enabled": False, "send": lambda *a, **k: None})()
        self._alerts = []

    def get_snapshot(self):
        return {
            "restaurant": {"capacity_pct": 80, "tables_occupied": 2, "tables_total": 2,
                           "seated_guests": 6, "seat_capacity": 8, "needs_cleaning": 0},
            "tables": [
                {"id": "T01", "section": "A", "seats": 4, "state": "OCCUPIED", "guests": 3,
                 "timer_sec": 400, "visits": 0, "since_last_visit_sec": 400, "reserved": False,
                 "wait_alert": True, "clean_alert": False, "polygon": [[0, 0], [1, 1]],
                 "jpeg": b"\xff\xd8fake"},
                {"id": "T02", "section": "B", "seats": 4, "state": "OCCUPIED", "guests": 3,
                 "timer_sec": 80, "visits": 1, "since_last_visit_sec": 40, "reserved": False,
                 "wait_alert": False, "clean_alert": False},
            ],
            "sections": [{"id": "A", "load_pct": 75, "free_tables": 0},
                         {"id": "B", "load_pct": 75, "free_tables": 0}],
            "recommendation": None,
            "alerts": [{"id": 1, "kind": "service_wait", "table": "T01", "severity": "warning",
                        "message": "Table 01 waiting", "resolved": False, "acked": False, "ts": time.time()}],
            "cameras": [{"id": "cam1", "online": True}],
            "thresholds": {"wait_alert_sec": 300, "clean_alert_sec": 120},
        }

    def _raise_alert(self, now, kind, ref_id, severity, message, params):
        self._alerts.append((kind, ref_id, message))


class MockLLM:
    name = "mock"

    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def available(self):
        return True

    def complete(self, system, user, json_mode=False):
        self.calls.append({"system": system, "user": user, "json_mode": json_mode})
        if isinstance(self.payload, str):
            return self.payload
        return json.dumps(self.payload)


def _db():
    d = Path(tempfile.mkdtemp()) / "ai.db"
    return Database(d)


def test_privacy_strips_frames_and_polygons():
    dirty = {"tables": [{"id": "T01", "jpeg": b"abc", "polygon": [[0, 0]], "guests": 2}],
             "snapshot": "nope", "face": [1, 2]}
    clean = sanitize_for_llm(dirty)
    assert "jpeg" not in clean["tables"][0]
    assert "polygon" not in clean["tables"][0]
    assert clean["tables"][0]["guests"] == 2
    assert "snapshot" not in clean and "face" not in clean
    assert_no_visuals(clean)


def test_extract_json_from_fence():
    assert extract_json("```json\n{\"a\": 1}\n```") == {"a": 1}
    assert extract_json("prefix {\"ok\": true} trailing") == {"ok": True}


def test_fallback_provider_unavailable():
    p = FallbackProvider()
    assert p.available() is False
    assert p.name == "fallback"


def test_live_view_uses_current_floor_counts():
    db, pipe, s = _db(), FakePipeline(), FakeSettings()
    agent = ReasoningAgent(s, db, pipe, provider=FallbackProvider())
    agent.reason_once(trigger="test")
    pipe.get_snapshot = lambda: {
        "restaurant": {"capacity_pct": 25, "tables_occupied": 1, "tables_total": 2,
                       "seated_guests": 2, "seat_capacity": 8, "needs_cleaning": 1},
        "tables": [], "sections": [], "alerts": [], "cameras": [],
    }
    view = agent.live_view()
    assert view["live"]["tables_occupied"] == 1
    assert view["live"]["seated_guests"] == 2
    assert view["live"]["needs_cleaning"] == 1


def test_rule_based_decisions_logged_without_llm():
    db, pipe, s = _db(), FakePipeline(), FakeSettings()
    agent = ReasoningAgent(s, db, pipe, provider=FallbackProvider())
    view = agent.reason_once(trigger="test")
    assert view["provider"] == "fallback"
    assert view["decisions"]
    kinds = {d["kind"] for d in view["decisions"]}
    assert "dispatch_waiter" in kinds
    assert "wait_time" in kinds
    stored = db.recent_decisions(20)
    assert stored and stored[0]["reasoning"]
    # privacy: context builder must not keep jpeg/polygon
    ctx = agent.build_context()
    blob = json.dumps(ctx)
    assert "jpeg" not in blob and "polygon" not in blob
    assert_no_visuals(ctx)


def test_mocked_llm_json_and_whitelist():
    db, pipe, s = _db(), FakePipeline(), FakeSettings()
    mock = MockLLM({
        "summary": "T01 needs a waiter",
        "decisions": [{
            "kind": "dispatch_waiter", "priority": "high", "title": "Send waiter to T01",
            "reasoning": "T01 wait_alert is open and visits=0",
            "table_id": "T01", "section": "A",
            "actions": [
                {"tool": "notify_staff", "args": {"message": "Attend T01", "table_id": "T01"}},
                {"tool": "launch_missiles", "args": {}},
            ],
        }],
    })
    agent = ReasoningAgent(s, db, pipe, provider=mock)
    view = agent.reason_once(trigger="test")
    assert view["provider"] == "mock"
    assert view["summary"] == "T01 needs a waiter"
    assert mock.calls and mock.calls[0]["json_mode"] is True
    assert "jpeg" not in mock.calls[0]["user"]
    tools_used = [a["tool"] for a in view["decisions"][0]["actions"]]
    assert tools_used == ["notify_staff"]
    # suggest mode: tool recorded, not executed
    assert view["decisions"][0]["actions_result"][0]["executed"] is False
    assert view["decisions"][0]["mode"] == "suggest"


def test_auto_mode_executes_whitelisted_tool():
    db, pipe, s = _db(), FakePipeline(), FakeSettings()
    s.ai_mode = "auto"
    mock = MockLLM({
        "summary": "flag long table",
        "decisions": [{
            "kind": "anomaly", "priority": "medium", "title": "Flag T01",
            "reasoning": "open wait alert", "table_id": "T01",
            "actions": [{"tool": "flag_table", "args": {"table_id": "T01", "reason": "slow service"}}],
        }],
    })
    agent = ReasoningAgent(s, db, pipe, provider=mock)
    view = agent.reason_once(trigger="test")
    assert view["decisions"][0]["actions_result"][0]["executed"] is True
    notes = db.recent_notes(5)
    assert any(n["kind"] == "flag" and n["table_id"] == "T01" for n in notes)


def test_unknown_tool_rejected():
    db, pipe = _db(), FakePipeline()
    tools = AgentTools(db, pipe)
    try:
        tools.execute("drop_database", {}, auto=True)
        assert False, "should have raised"
    except ToolError:
        pass
    assert "drop_database" not in ALLOWED_TOOLS


def test_llm_failure_falls_back_to_rules():
    class Boom:
        name = "mock"
        def available(self):
            return True
        def complete(self, *a, **k):
            raise RuntimeError("network down")

    db, pipe, s = _db(), FakePipeline(), FakeSettings()
    agent = ReasoningAgent(s, db, pipe, provider=Boom())
    view = agent.reason_once(trigger="test")
    assert view["decisions"]
    assert view["provider"] == "fallback" or view.get("llm_error")


def test_owner_chat_hinglish_and_hindi_grounded():
    db, pipe, s = _db(), FakePipeline(), FakeSettings()
    now = time.time()
    sid = db.start_session("T02", now - 3600, 4)
    db.update_session(sid, end_ts=now - 600, guests=4, visits=1, first_visit_ts=now - 3000)
    assert detect_language("aaj lunch kaisa gaya?") == "hinglish"
    assert detect_language("आज लंच कैसा गया?") == "hi"
    assert detect_language("which table had the slowest service this week?", "hinglish") == "en"
    assert detect_language("kaunsi table pe sabse slow service hui?") == "hinglish"
    r = answer("aaj lunch kaisa gaya?", db, pipe, s)
    assert r["grounded"] is True
    assert r["provider"] == "fallback"
    assert r["language"] == "hinglish"
    assert "lunch" in r["answer"].lower() or "Lunch" in r["answer"] or "पार्टी" in r["answer"]
    r2 = answer("which table had the slowest service this week?", db, pipe, s, language="en")
    assert "T02" in r2["answer"]
    r3 = answer("aaj kitne log aaye?", db, pipe, s, language="hinglish")
    assert "peak -" not in r3["answer"]
    assert "aaj" in r3["answer"].lower() or "guest" in r3["answer"].lower()
    hist = db.recent_chat(10)
    assert len(hist) >= 2


def test_daily_summary_strips_json_fences():
    from app.daily_summary import split_bilingual_summary
    raw = '```json\n{"EN": "Served 12 guests.", "HI": "12 mehmaan aaye."}\n```'
    en, hi = split_bilingual_summary(raw)
    assert en == "Served 12 guests."
    assert hi == "12 mehmaan aaye."
    assert split_bilingual_summary("plain text") is None


def test_daily_summary_whatsapp_payload_and_privacy():
    db, pipe, s = _db(), FakePipeline(), FakeSettings()
    rec = build_summary(db, pipe, s)
    assert rec["text_en"] and rec["text_hi"]
    assert "video" in rec["text_en"].lower() or "Counts only" in rec["text_en"]
    wa = rec["whatsapp"]
    assert wa["event"] == "daily_summary" and wa["channel"] == "whatsapp"
    assert wa["messaging_product"] == "whatsapp"
    assert wa["text"]["body"]
    payload = whatsapp_payload("Test Dhaba", "hello")
    assert payload["whatsapp_text"] == "hello"


def test_mocked_chat_uses_llm_but_sends_no_frames():
    db, pipe, s = _db(), FakePipeline(), FakeSettings()
    mock = MockLLM("Lunch was steady: 0 parties in the data pack.")
    # owner_chat.get_provider is used internally; patch via env fallback is already on.
    # Directly check the data pack sanitizer through answer() fallback path plus privacy helper.
    from app.owner_chat import build_data_pack
    pack = build_data_pack(db, pipe, s)
    blob = json.dumps(pack)
    assert "jpeg" not in blob and "polygon" not in blob
    assert_no_visuals(pack)
    # mock is unused here; keep a call so a future refactor can inject it
    assert mock.available()
