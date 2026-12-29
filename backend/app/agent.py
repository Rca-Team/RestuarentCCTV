"""Floor reasoning agent.

Periodically (and on key events) reads structured floor state, recent events,
alerts and history, asks an LLM for decisions, logs every decision with its
reasoning, and optionally runs whitelisted tools. Falls back to deterministic
rules when no LLM key is configured or the provider errors.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from .agent_tools import ALLOWED_TOOLS, AgentTools, ToolError
from .llm import complete_with_backup, extract_json, get_provider
from .privacy import assert_no_visuals, sanitize_for_llm

log = logging.getLogger("agent")

SYSTEM_PROMPT = """You are the floor manager AI for a small restaurant, café or dhaba in India.
You receive ONLY structured counts, table states, events and alerts. You never see video or faces.
Reply with a JSON object:
{
  "summary": "one sentence on the floor right now",
  "decisions": [
    {
      "kind": "dispatch_waiter|alert_triage|wait_time|rush_warning|staffing|anomaly|seating|note",
      "priority": "low|medium|high|critical",
      "title": "short title",
      "reasoning": "why, citing table ids, timers, counts",
      "table_id": "T01 or null",
      "section": "A or null",
      "actions": [{"tool": "notify_staff|send_alert|escalate_alert|recommend_seating|flag_table|write_note", "args": {}}]
    }
  ]
}
Rules:
- Prefer 2 to 6 decisions. Do not invent tables that are not in the snapshot.
- Treat a brand-new alert that already resolved as likely noise.
- If occupancy is high, estimate walk-in wait minutes from occupied timers and free tables.
- Actions must use only the listed tools.
- Write titles/reasoning in the requested language (en, hi, or hinglish).
"""


def _lang_name(code: str) -> str:
    return {"hi": "Hindi", "hinglish": "Hinglish (Hindi written in Latin script mixed with English)",
            "en": "English"}.get(code, "English")


class ReasoningAgent(threading.Thread):
    def __init__(self, settings, db, pipeline, tools: AgentTools | None = None, provider=None):
        super().__init__(daemon=True, name="ai-agent")
        self.s = settings
        self.db = db
        self.pipeline = pipeline
        self.tools = tools or AgentTools(db, pipeline)
        self._provider_override = provider
        self._stop_ev = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._latest: dict = {"summary": "", "decisions": [], "provider": "fallback", "ts": 0}
        self._last_alert_ids: set[int] = set()

    def provider(self):
        if self._provider_override is not None:
            return self._provider_override
        lang = getattr(self.s, "ai_language", "en")
        return get_provider(prefer_indic=lang in ("hi", "hinglish"))

    def stop(self) -> None:
        self._stop_ev.set()
        self._wake.set()

    def request_cycle(self, reason: str = "event") -> None:
        log.debug("agent cycle requested: %s", reason)
        self._wake.set()

    def live_view(self) -> dict:
        with self._lock:
            latest = dict(self._latest)
        latest["mode"] = getattr(self.s, "ai_mode", "suggest")
        latest["enabled"] = bool(getattr(self.s, "ai_enabled", True))
        latest["language"] = getattr(self.s, "ai_language", "en")
        # The written summary is from the last reasoning cycle. Occupancy on the
        # panel must follow the current floor, or the owner sees a stale count.
        snap = self.pipeline.get_snapshot() or {}
        rest = snap.get("restaurant") or {}
        latest["live"] = {
            "tables_occupied": int(rest.get("tables_occupied") or 0),
            "tables_total": int(rest.get("tables_total") or 0),
            "seated_guests": int(rest.get("seated_guests") or 0),
            "needs_cleaning": int(rest.get("needs_cleaning") or 0),
            "capacity_pct": int(rest.get("capacity_pct") or 0),
        }
        ts = float(latest.get("ts") or 0)
        latest["summary_age_sec"] = round(max(0.0, time.time() - ts), 1) if ts else None
        occupied = latest["live"]["tables_occupied"]
        prev = getattr(self, "_reasoned_occupied", None)
        if prev is not None and occupied != prev and (not ts or time.time() - ts >= 8):
            self.request_cycle("occupancy changed")
        return latest

    def run(self) -> None:
        # first cycle shortly after cameras start producing state
        self._wake.wait(4)
        while not self._stop_ev.is_set():
            try:
                if getattr(self.s, "ai_enabled", True):
                    self.reason_once(trigger="periodic")
            except Exception:
                log.exception("reasoning cycle failed")
            interval = max(15.0, float(getattr(self.s, "ai_interval_sec", 45) or 45))
            self._wake.wait(interval)
            self._wake.clear()

    # ------------------------------------------------------------------ context
    def build_context(self) -> dict:
        snap = self.pipeline.get_snapshot() or {}
        tables = []
        for t in snap.get("tables") or []:
            tables.append({
                "id": t.get("id"), "section": t.get("section"), "seats": t.get("seats"),
                "state": t.get("state"), "guests": t.get("guests"), "timer_sec": t.get("timer_sec"),
                "visits": t.get("visits"), "since_last_visit_sec": t.get("since_last_visit_sec"),
                "reserved": t.get("reserved"), "wait_alert": t.get("wait_alert"),
                "clean_alert": t.get("clean_alert"),
            })
        alerts = [{
            "id": a.get("id"), "kind": a.get("kind"), "table": a.get("table"),
            "severity": a.get("severity"), "message": a.get("message"),
            "resolved": a.get("resolved"), "acked": a.get("acked"), "ts": a.get("ts"),
        } for a in (snap.get("alerts") or [])[:20]]
        events = []
        for e in self.db.recent_events(40):
            payload = e.get("payload")
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except Exception:
                    payload = {}
            events.append({"ts": e.get("ts"), "type": e.get("type"), "table_id": e.get("table_id"),
                           "payload": payload if isinstance(payload, dict) else {}})
        history = self._history_brief()
        ctx = {
            "restaurant": getattr(self.s, "restaurant_name", ""),
            "business_type": getattr(self.s, "business_type", "restaurant"),
            "language": getattr(self.s, "ai_language", "en"),
            "now": time.time(),
            "restaurant_live": snap.get("restaurant") or {},
            "sections": snap.get("sections") or [],
            "recommendation": snap.get("recommendation"),
            "tables": tables,
            "alerts": alerts,
            "recent_events": events,
            "history": history,
            "thresholds": snap.get("thresholds") or {},
            "cameras": [{"id": c.get("id"), "online": c.get("online")} for c in (snap.get("cameras") or [])],
        }
        allow = bool(getattr(self.s, "privacy_send_frames", False))
        clean = sanitize_for_llm(ctx, allow_frames=allow)
        assert_no_visuals(clean)
        return clean

    def _history_brief(self) -> dict:
        now = time.time()
        sessions = self.db.sessions_since(now - 24 * 3600)
        long_ones = []
        waits = []
        for s in sessions:
            dwell = (s["end_ts"] - s["start_ts"]) / 60.0 if s.get("end_ts") else 0
            if dwell >= 75:
                long_ones.append({"table": s["table_id"], "dwell_min": round(dwell, 1), "guests": s["guests"]})
            if s.get("first_visit_ts"):
                waits.append(s["first_visit_ts"] - s["start_ts"])
        alerts = self.db.alerts_since(now - 24 * 3600, 200)
        by_table: dict[str, int] = {}
        for a in alerts:
            if a["kind"] in ("service_wait", "uncleaned_table"):
                by_table[a["table_id"]] = by_table.get(a["table_id"], 0) + 1
        return {
            "sessions_24h": len(sessions),
            "avg_first_visit_sec": round(sum(waits) / len(waits), 1) if waits else None,
            "long_sessions": long_ones[:8],
            "repeat_alert_tables": [{"table": k, "alerts": v} for k, v in sorted(by_table.items(), key=lambda x: -x[1])[:6]],
        }

    # ------------------------------------------------------------------ reason
    def reason_once(self, trigger: str = "manual") -> dict:
        ctx = self.build_context()
        provider = self.provider()
        used = provider.name
        parsed = None
        error = None
        if provider.available():
            user = (
                f"Language: {_lang_name(ctx['language'])}. Trigger: {trigger}.\n"
                f"Allowed tools: {', '.join(ALLOWED_TOOLS)}.\n"
                f"Floor context JSON:\n{json.dumps(ctx, default=str)}"
            )
            try:
                raw = provider.complete(SYSTEM_PROMPT, user, json_mode=True)
                parsed = extract_json(raw)
            except Exception as e:
                error = str(e)
                log.warning("LLM reasoning failed: %s", e)
                # A test double stays on its own result. A live model may hand off to the other key.
                if self._provider_override is None:
                    raw, used, backup_error = complete_with_backup(
                        SYSTEM_PROMPT, user, json_mode=True,
                        prefer_indic=getattr(self.s, "ai_language", "en") in ("hi", "hinglish"),
                    )
                    if raw:
                        parsed = extract_json(raw)
                        error = None
                    elif backup_error:
                        error = backup_error
                        used = "fallback"
                else:
                    used = "fallback"
        if not isinstance(parsed, dict) or not isinstance(parsed.get("decisions"), list):
            parsed = self.rule_based(ctx)
            used = "fallback" if not provider.available() or error else used
            if error:
                parsed["llm_error"] = error
        decisions = [self._normalize(d) for d in parsed.get("decisions") or [] if isinstance(d, dict)]
        auto = getattr(self.s, "ai_mode", "suggest") == "auto"
        stored = []
        now = time.time()
        for d in decisions:
            actions_out = []
            did = self.db.add_decision(
                now, d["kind"], d["priority"], d["title"], d["reasoning"],
                table_id=d.get("table_id"), section=d.get("section"),
                provider=used, trigger=trigger, mode="auto" if auto else "suggest",
                payload={"actions": d.get("actions") or [], "summary": parsed.get("summary")},
            )
            for act in d.get("actions") or []:
                try:
                    actions_out.append(self.tools.execute(act.get("tool"), act.get("args") or {},
                                                          auto=auto, decision_id=did))
                except ToolError as e:
                    actions_out.append({"tool": act.get("tool"), "executed": False, "result": {"error": str(e)}})
            d["id"] = did
            d["actions_result"] = actions_out
            d["provider"] = used
            d["mode"] = "auto" if auto else "suggest"
            stored.append(d)
        view = {
            "ts": now, "summary": parsed.get("summary") or "", "decisions": stored,
            "provider": used, "trigger": trigger, "llm_error": parsed.get("llm_error"),
            "privacy": "structured events and counts only",
        }
        with self._lock:
            self._latest = view
        snap = self.pipeline.get_snapshot() or {}
        self._reasoned_occupied = int((snap.get("restaurant") or {}).get("tables_occupied") or 0)
        return view

    def _normalize(self, d: dict) -> dict:
        kind = str(d.get("kind") or "note")
        pri = str(d.get("priority") or "medium")
        if pri not in ("low", "medium", "high", "critical"):
            pri = "medium"
        actions = []
        for a in d.get("actions") or []:
            if isinstance(a, dict) and a.get("tool") in ALLOWED_TOOLS:
                actions.append({"tool": a["tool"], "args": a.get("args") if isinstance(a.get("args"), dict) else {}})
        table = d.get("table_id") or d.get("table")
        return {
            "kind": kind, "priority": pri,
            "title": str(d.get("title") or kind)[:160],
            "reasoning": str(d.get("reasoning") or d.get("reason") or "")[:800],
            "table_id": str(table).upper() if table else None,
            "section": d.get("section"),
            "actions": actions,
        }

    # ------------------------------------------------------------------ rules
    def rule_based(self, ctx: dict) -> dict:
        """Deterministic floor manager used when no LLM key is set."""
        lang = ctx.get("language") or "en"
        tables = ctx.get("tables") or []
        alerts = [a for a in (ctx.get("alerts") or []) if not a.get("resolved")]
        live = ctx.get("restaurant_live") or {}
        decisions: list[dict] = []
        occ = int(live.get("tables_occupied") or 0)
        total = int(live.get("tables_total") or len(tables) or 1)
        cap = int(live.get("capacity_pct") or 0)
        free = [t for t in tables if t.get("state") == "FREE" and not t.get("reserved")]
        dirty = [t for t in tables if t.get("state") == "NEEDS_CLEANING"]
        occupied = [t for t in tables if t.get("state") == "OCCUPIED"]

        def say(en, hi, hinglish):
            return {"en": en, "hi": hi, "hinglish": hinglish}.get(lang, en)

        for a in alerts:
            table = a.get("table")
            if a.get("kind") == "service_wait":
                decisions.append({
                    "kind": "dispatch_waiter", "priority": "high", "table_id": table,
                    "title": say(f"Send a waiter to {table}", f"{table} पर वेटर भेजें", f"{table} pe waiter bhejo"),
                    "reasoning": say(
                        f"Guests at {table} have waited past the service threshold with no visit. Alert is still open.",
                        f"{table} पर मेहमान सेवा सीमा से अधिक समय से इंतज़ार कर रहे हैं। अलर्ट अभी खुला है।",
                        f"{table} pe guests service threshold ke baad bhi wait kar rahe hain. Alert abhi open hai."),
                    "actions": [
                        {"tool": "notify_staff", "args": {"table_id": table, "message": f"Please attend {table} now"}},
                        {"tool": "escalate_alert", "args": {"alert_id": a.get("id"), "table_id": table,
                                                            "message": f"Service wait at {table} still open"}},
                    ],
                })
            elif a.get("kind") == "uncleaned_table":
                decisions.append({
                    "kind": "dispatch_waiter", "priority": "medium", "table_id": table,
                    "title": say(f"Reset {table}", f"{table} साफ़ करवाएँ", f"{table} clean karwao"),
                    "reasoning": say(
                        f"{table} is still uncleaned after guests left.",
                        f"{table} मेहमानों के जाने के बाद अभी साफ़ नहीं हुई।",
                        f"{table} guests ke jaane ke baad abhi clean nahi hui."),
                    "actions": [{"tool": "notify_staff", "args": {"table_id": table, "message": f"Bus {table}"}}],
                })
            elif a.get("kind") == "camera_offline":
                decisions.append({
                    "kind": "anomaly", "priority": "critical",
                    "title": say("Camera offline", "कैमरा ऑफ़लाइन", "Camera offline"),
                    "reasoning": a.get("message") or "A camera stopped sending frames.",
                    "actions": [{"tool": "escalate_alert", "args": {"alert_id": a.get("id"), "message": a.get("message")}}],
                })

        resolved_noise = [a for a in (ctx.get("alerts") or []) if a.get("resolved") and a.get("acked")]
        if resolved_noise:
            a = resolved_noise[0]
            decisions.append({
                "kind": "alert_triage", "priority": "low", "table_id": a.get("table"),
                "title": say("Recent alert looks handled", "हाल का अलर्ट संभल चुका है", "Recent alert handle ho chuka hai"),
                "reasoning": say(
                    f"Alert {a.get('id')} on {a.get('table')} is resolved and acknowledged — treating as closed, not a new incident.",
                    f"{a.get('table')} का अलर्ट बंद और स्वीकार हो चुका है — इसे नई घटना नहीं माना गया।",
                    f"{a.get('table')} ka alert resolve aur ack ho chuka hai — naya incident nahi maana."),
                "actions": [{"tool": "write_note", "args": {"text": f"Triage: alert {a.get('id')} treated as handled"}}],
            })

        for t in occupied:
            timer = int(t.get("timer_sec") or 0)
            if timer >= 75 * 60:
                decisions.append({
                    "kind": "anomaly", "priority": "medium", "table_id": t["id"],
                    "title": say(f"{t['id']} occupied unusually long", f"{t['id']} बहुत देर से भरी है",
                                 f"{t['id']} unusually long se occupied hai"),
                    "reasoning": say(
                        f"{t['id']} has been occupied for {timer // 60} minutes with {t.get('guests')} guests.",
                        f"{t['id']} {timer // 60} मिनट से {t.get('guests')} मेहमानों के साथ भरी है।",
                        f"{t['id']} {timer // 60} min se {t.get('guests')} guests ke saath occupied hai."),
                    "actions": [{"tool": "flag_table", "args": {"table_id": t["id"], "reason": "long occupancy"}}],
                })
            since = t.get("since_last_visit_sec")
            if since and since > 0.7 * float((ctx.get("thresholds") or {}).get("wait_alert_sec") or 300) and not t.get("wait_alert"):
                decisions.append({
                    "kind": "dispatch_waiter", "priority": "medium", "table_id": t["id"], "section": t.get("section"),
                    "title": say(f"Check {t['id']} soon", f"{t['id']} जल्द देखें", f"{t['id']} jaldi check karo"),
                    "reasoning": say(
                        f"No waiter visit at {t['id']} for {int(since)}s — approaching the service threshold.",
                        f"{t['id']} पर {int(since)} सेकंड से वेटर नहीं गया — सेवा सीमा पास है।",
                        f"{t['id']} pe {int(since)}s se waiter nahi gaya — service threshold paas hai."),
                    "actions": [{"tool": "notify_staff", "args": {"table_id": t["id"],
                                                                  "message": f"Visit {t['id']} before the wait alert"}}],
                })

        rec = ctx.get("recommendation") or {}
        if rec.get("table") and free:
            decisions.append({
                "kind": "seating", "priority": "low", "table_id": rec.get("table"), "section": rec.get("section"),
                "title": say(f"Seat next party at {rec['table']}", f"अगली पार्टी {rec['table']} पर बैठाएँ",
                             f"Agli party {rec['table']} pe baithao"),
                "reasoning": say(
                    f"Section {rec.get('section')} has the lightest load. {len(free)} table(s) free.",
                    f"सेक्शन {rec.get('section')} सबसे हल्का है। {len(free)} टेबल खाली हैं।",
                    f"Section {rec.get('section')} sabse light hai. {len(free)} table free hain."),
                "actions": [{"tool": "recommend_seating", "args": {"table_id": rec["table"], "party_size": 2,
                                                                   "reason": "balanced sections"}}],
            })

        wait_min = 0
        if not free:
            timers = sorted(int(t.get("timer_sec") or 0) for t in occupied) or [0]
            # crude: remaining dwell ≈ 45 min typical minus elapsed, floor 8 min
            remain = [max(8, 45 - (x // 60)) for x in timers]
            wait_min = int(sorted(remain)[0]) if remain else 15
            if dirty:
                wait_min = min(wait_min, 10)
        decisions.append({
            "kind": "wait_time", "priority": "medium" if wait_min else "low",
            "title": say(f"Walk-in wait ≈ {wait_min} min", f"वॉक-इन प्रतीक्षा ≈ {wait_min} मिनट",
                         f"Walk-in wait ≈ {wait_min} min"),
            "reasoning": say(
                f"{len(free)} free tables, {occ}/{total} occupied, {len(dirty)} need cleaning. Estimated wait {wait_min} min.",
                f"{len(free)} टेबल खाली, {occ}/{total} भरी, {len(dirty)} सफ़ाई बाकी। अनुमानित प्रतीक्षा {wait_min} मिनट।",
                f"{len(free)} free, {occ}/{total} occupied, {len(dirty)} cleaning baaki. Wait ≈ {wait_min} min."),
            "actions": [{"tool": "write_note", "args": {"text": f"Quoted walk-in wait {wait_min} min"}}],
        })

        hour = datetime.now(ZoneInfo(getattr(self.s, "timezone", "Asia/Kolkata"))).hour
        rush = cap >= 70 or hour in (12, 13, 14, 19, 20, 21)
        if rush:
            decisions.append({
                "kind": "rush_warning", "priority": "high" if cap >= 80 else "medium",
                "title": say("Rush-hour pressure", "भीड़ का समय", "Rush hour pressure"),
                "reasoning": say(
                    f"Capacity {cap}% at local hour {hour}. Keep a waiter on the busiest section.",
                    f"क्षमता {cap}% है, स्थानीय समय {hour} बजे। सबसे व्यस्त सेक्शन पर एक वेटर रखें।",
                    f"Capacity {cap}% hai, local hour {hour}. Sabse busy section pe ek waiter rakho."),
                "actions": [{"tool": "write_note", "args": {"text": f"Rush watch: capacity {cap}%"}}],
            })
            if cap >= 60:
                decisions.append({
                    "kind": "staffing", "priority": "medium",
                    "title": say("Staffing suggestion", "स्टाफ़ सुझाव", "Staffing suggestion"),
                    "reasoning": say(
                        "Occupancy is high. Add one floor staff or shift a waiter from a quiet section.",
                        "ऑक्यूपेंसी ऊँची है। एक फ़्लोर स्टाफ़ बढ़ाएँ या शांत सेक्शन से वेटर शिफ़्ट करें।",
                        "Occupancy high hai. Ek floor staff badhao ya quiet section se waiter shift karo."),
                    "actions": [{"tool": "notify_staff", "args": {"message": "High occupancy — extra floor cover suggested"}}],
                })

        repeats = (ctx.get("history") or {}).get("repeat_alert_tables") or []
        for r in repeats:
            if r.get("alerts", 0) >= 3:
                decisions.append({
                    "kind": "anomaly", "priority": "medium", "table_id": r["table"],
                    "title": say(f"Repeated missed service at {r['table']}", f"{r['table']} पर बार-बार सेवा छूटी",
                                 f"{r['table']} pe baar-baar service miss"),
                    "reasoning": say(
                        f"{r['table']} raised {r['alerts']} service/cleaning alerts in 24h.",
                        f"{r['table']} पर 24 घंटे में {r['alerts']} सेवा/सफ़ाई अलर्ट आए।",
                        f"{r['table']} pe 24h mein {r['alerts']} service/cleaning alerts aaye."),
                    "actions": [{"tool": "flag_table", "args": {"table_id": r["table"], "reason": "repeated alerts"}}],
                })

        if not decisions:
            decisions.append({
                "kind": "note", "priority": "low",
                "title": say("Floor is calm", "फ़्लोर शांत है", "Floor calm hai"),
                "reasoning": say("No open alerts and spare capacity.", "कोई खुला अलर्ट नहीं, क्षमता बची है।",
                                 "Koi open alert nahi, capacity bachi hai."),
                "actions": [],
            })

        summary = say(
            f"{occ}/{total} tables occupied, {len(alerts)} open alerts, walk-in wait ≈ {wait_min} min.",
            f"{occ}/{total} टेबल भरी, {len(alerts)} खुले अलर्ट, वॉक-इन प्रतीक्षा ≈ {wait_min} मिनट।",
            f"{occ}/{total} tables occupied, {len(alerts)} open alerts, walk-in wait ≈ {wait_min} min.",
        )
        return {"summary": summary, "decisions": decisions[:8]}
