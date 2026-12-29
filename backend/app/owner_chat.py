"""Natural-language owner assistant grounded in SQLite + live snapshot.

Supports English, Hindi and Hinglish. Never sends video. When no LLM is
configured, answers from the same data pack with templated sentences.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from .analytics import weekly_report
from .llm import complete_with_backup
from .privacy import assert_no_visuals, sanitize_for_llm

log = logging.getLogger("owner_chat")

SYSTEM = """You are the owner's assistant for a small Indian restaurant / café / dhaba.
Answer ONLY from the JSON data pack. If the data cannot answer, say so.
Keep answers short (2-6 sentences). Match the owner's language exactly: English questions in English, Hinglish questions in Hinglish, and Hindi questions in Hindi written in Devanagari.
Never mention video, faces or camera images. Counts and timestamps only.
"""


def detect_language(text: str, default: str = "en") -> str:
    if not text:
        return default
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return "hi"
    # "table", "lunch" and "staff" also appear in English questions, so they are not cues.
    hinglish_cues = ("kya", "kaisa", "kaisi", "kaunsi", "kaun", "aaj", "kal", "kitna", "kitne",
                     "kitni", "hai", "hain", "hui", "hua", "nahi", "batao", "bhejo", "gaya",
                     "sabse", "pe", "par", "mein", "karo", "kahan")
    low = text.lower()
    hits = sum(1 for w in hinglish_cues if w in low.split() or f" {w} " in f" {low} ")
    if hits >= 2:
        return "hinglish"
    # A Latin question with no Hindi words is English, even if the restaurant default is Hinglish.
    if any(ch.isascii() and ch.isalpha() for ch in text):
        return "en"
    return default


def build_data_pack(db, pipeline, settings, make_report=None) -> dict:
    tz = ZoneInfo(getattr(settings, "timezone", "Asia/Kolkata"))
    now = time.time()
    today0 = datetime.fromtimestamp(now, tz).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    snap = pipeline.get_snapshot() or {}
    sessions = db.sessions_started_since(today0)
    week = make_report() if make_report else weekly_report(
        db, settings.timezone, [t.id for t in pipeline.trackers],
        table_sections={t.id: t.section for t in pipeline.trackers})
    alerts = db.alerts_since(now - 24 * 3600, 100)
    slowest = None
    waits = []
    for s in db.sessions_started_since(now - 7 * 24 * 3600):
        if s.get("first_visit_ts"):
            waits.append((s["first_visit_ts"] - s["start_ts"], s["table_id"], s["start_ts"]))
    if waits:
        waits.sort(reverse=True)
        slowest = {"table": waits[0][1], "wait_min": round(waits[0][0] / 60, 1)}
    lunch = [s for s in sessions if 11 <= datetime.fromtimestamp(s["start_ts"], tz).hour < 16]
    pack = {
        "restaurant": settings.restaurant_name,
        "timezone": settings.timezone,
        "live": {
            "restaurant": snap.get("restaurant"),
            "tables": [{"id": t.get("id"), "state": t.get("state"), "guests": t.get("guests"),
                        "timer_sec": t.get("timer_sec"), "section": t.get("section")}
                       for t in (snap.get("tables") or [])],
            "open_alerts": [a for a in (snap.get("alerts") or []) if not a.get("resolved")][:10],
        },
        "today": {
            "parties": len(sessions),
            "guests": sum(s["guests"] for s in sessions),
            "lunch_parties": len(lunch),
            "lunch_guests": sum(s["guests"] for s in lunch),
            "avg_dwell_min": round(
                sum((s["end_ts"] - s["start_ts"]) / 60 for s in sessions if s.get("end_ts"))
                / max(1, sum(1 for s in sessions if s.get("end_ts"))), 1) if sessions else 0,
        },
        "week": {"kpis": week.get("kpis"), "service": week.get("service"), "alerts": week.get("alerts"),
                 "per_table": week.get("per_table")},
        "slowest_first_visit_this_week": slowest,
        "alerts_24h": [{"kind": a["kind"], "table": a["table_id"], "acked": bool(a["acked"]),
                        "resolved": a["resolved_ts"] is not None} for a in alerts[:40]],
        "notes": db.recent_notes(10),
    }
    clean = sanitize_for_llm(pack)
    assert_no_visuals(clean)
    return clean


def _fallback_answer(question: str, pack: dict, lang: str) -> str:
    q = question.lower()
    today = pack["today"]
    k = (pack.get("week") or {}).get("kpis") or {}
    slow = pack.get("slowest_first_visit_this_week")
    live = (pack.get("live") or {}).get("restaurant") or {}

    def pick(en, hi, hinglish):
        return {"en": en, "hi": hi, "hinglish": hinglish}.get(lang, en)

    if any(w in q for w in ("lunch", "दोपहर", "dopahar")):
        return pick(
            f"Today lunch: {today['lunch_parties']} parties, {today['lunch_guests']} guests. "
            f"Full day so far: {today['parties']} parties, {today['guests']} guests.",
            f"आज लंच: {today['lunch_parties']} पार्टी, {today['lunch_guests']} मेहमान। "
            f"पूरे दिन अब तक: {today['parties']} पार्टी, {today['guests']} मेहमान।",
            f"Aaj lunch: {today['lunch_parties']} parties, {today['lunch_guests']} guests. "
            f"Poora din ab tak: {today['parties']} parties, {today['guests']} guests.",
        )
    if any(w in q for w in ("slow", "slowest", "der", "देर", "service", "sabse")):
        if slow:
            return pick(
                f"Slowest first waiter visit this week: {slow['table']} at {slow['wait_min']} min.",
                f"इस हफ़्ते सबसे धीमी पहली वेटर विज़िट: {slow['table']} पर {slow['wait_min']} मिनट।",
                f"Is hafte sabse slow first waiter visit: {slow['table']} pe {slow['wait_min']} min.",
            )
        return pick("No finished visits with waiter times yet this week.",
                    "इस हफ़्ते अभी वेटर समय वाली कोई पूरी विज़िट नहीं।",
                    "Is hafte abhi waiter time wali koi finished visit nahi.")
    if any(w in q for w in ("wait", "walk", "kitna time", "इंतज़ार")):
        free = sum(1 for t in (pack.get("live") or {}).get("tables") or [] if t.get("state") == "FREE")
        return pick(
            f"Right now {live.get('tables_occupied', 0)}/{live.get('tables_total', 0)} tables occupied, {free} free.",
            f"अभी {live.get('tables_occupied', 0)}/{live.get('tables_total', 0)} टेबल भरी हैं, {free} खाली।",
            f"Abhi {live.get('tables_occupied', 0)}/{live.get('tables_total', 0)} tables occupied, {free} free.",
        )
    peak = k.get("peak_hour")
    peak_known = bool(peak) and peak != "-"
    return pick(
        f"{pack['restaurant']}: today {today['guests']} guests / {today['parties']} parties. "
        f"This week {k.get('total_guests', 0)} guests, "
        f"{'peak ' + str(peak) if peak_known else 'peak hour not clear yet'}, "
        f"avg first visit {k.get('avg_first_visit_wait_min', 0)} min. "
        f"Live occupancy {live.get('capacity_pct', 0)}%.",
        f"{pack['restaurant']}: आज {today['guests']} मेहमान / {today['parties']} पार्टी। "
        f"इस हफ़्ते {k.get('total_guests', 0)} मेहमान, "
        f"{'पीक ' + str(peak) if peak_known else 'पीक घंटा अभी साफ़ नहीं'}, "
        f"औसत पहली विज़िट {k.get('avg_first_visit_wait_min', 0)} मिनट। "
        f"लाइव ऑक्यूपेंसी {live.get('capacity_pct', 0)}%.",
        f"{pack['restaurant']}: aaj {today['guests']} guests / {today['parties']} parties. "
        f"Is hafte {k.get('total_guests', 0)} guests, "
        f"{'peak ' + str(peak) if peak_known else 'peak hour abhi clear nahi'}, "
        f"avg first visit {k.get('avg_first_visit_wait_min', 0)} min. "
        f"Live occupancy {live.get('capacity_pct', 0)}%.",
    )


def answer(question: str, db, pipeline, settings, make_report=None, language: str | None = None) -> dict:
    lang = language or detect_language(question, getattr(settings, "ai_language", "en"))
    pack = build_data_pack(db, pipeline, settings, make_report)
    text = None
    used = "fallback"
    user = (f"Owner language: {lang}. Question: {question}\n"
            f"DATA PACK:\n{json.dumps(pack, default=str)}")
    text, used, err = complete_with_backup(SYSTEM, user, prefer_indic=lang in ("hi", "hinglish"))
    if err and not text:
        log.warning("owner chat LLM failed: %s", err)
    if not text:
        text = _fallback_answer(question, pack, lang)
        used = "fallback"
    db.add_chat(time.time(), "owner", question, lang)
    db.add_chat(time.time(), "assistant", text, lang, provider=used)
    return {"answer": text, "language": lang, "provider": used, "grounded": True}
