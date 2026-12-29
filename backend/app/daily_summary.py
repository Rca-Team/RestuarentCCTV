"""End-of-day owner summary in simple Hindi / English, plus a WhatsApp-ready payload."""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from .llm import complete_with_backup
from .owner_chat import build_data_pack
from .privacy import sanitize_for_llm

log = logging.getLogger("daily_summary")


def _fallback_text(pack: dict, lang: str, name: str) -> tuple[str, str]:
    today = pack.get("today") or {}
    k = (pack.get("week") or {}).get("kpis") or {}
    live_alerts = pack.get("alerts_24h") or []
    n_alerts = len(live_alerts)
    en = (
        f"{name} — today's close\n"
        f"Guests: {today.get('guests', 0)}  ·  Parties: {today.get('parties', 0)}\n"
        f"Lunch: {today.get('lunch_parties', 0)} parties / {today.get('lunch_guests', 0)} guests\n"
        f"Avg table time: {today.get('avg_dwell_min', 0)} min\n"
        f"Alerts in 24h: {n_alerts}\n"
        f"Week peak hour: {k.get('peak_hour') if k.get('peak_hour') not in (None, '', '-') else 'not clear yet'}  ·  Avg first waiter visit: {k.get('avg_first_visit_wait_min', 0)} min\n"
        f"Counts only — no video or faces were used."
    )
    hi = (
        f"{name} — आज का हिसाब\n"
        f"मेहमान: {today.get('guests', 0)}  ·  पार्टी: {today.get('parties', 0)}\n"
        f"लंच: {today.get('lunch_parties', 0)} पार्टी / {today.get('lunch_guests', 0)} मेहमान\n"
        f"औसत टेबल समय: {today.get('avg_dwell_min', 0)} मिनट\n"
        f"24 घंटे में अलर्ट: {n_alerts}\n"
        f"हफ़्ते का पीक: {k.get('peak_hour') if k.get('peak_hour') not in (None, '', '-') else 'अभी साफ़ नहीं'}  ·  पहली वेटर विज़िट: {k.get('avg_first_visit_wait_min', 0)} मिनट\n"
        f"सिर्फ़ गिनती — कोई वीडियो या चेहरा इस्तेमाल नहीं हुआ।"
    )
    return en, hi


def split_bilingual_summary(text: str) -> tuple[str, str] | None:
    """Turn a model reply into plain EN and HI text. Drops markdown fences and JSON wrappers."""
    raw = (text or "").strip()
    if not raw:
        return None
    fenced = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    fenced = re.sub(r"\s*```$", "", fenced).strip()
    if fenced.startswith("{") and fenced.endswith("}"):
        try:
            obj = json.loads(fenced)
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict):
            en = str(obj.get("EN") or obj.get("en") or "").strip()
            hi = str(obj.get("HI") or obj.get("hi") or "").strip()
            if en or hi:
                return en or hi, hi or en
    return None


def build_summary(db, pipeline, settings, make_report=None) -> dict:
    pack = build_data_pack(db, pipeline, settings, make_report)
    lang = getattr(settings, "ai_language", "en")
    name = settings.restaurant_name
    en, hi = _fallback_text(pack, lang, name)
    used = "fallback"
    prose = None
    prompt = (
        "Write a short end-of-day summary for the restaurant owner. "
        "Return plain text only: an English paragraph, then a Hindi paragraph. "
        "Do not use JSON, markdown, or code fences. Use only this data. No video.\n"
        + str(sanitize_for_llm(pack))
    )
    text, used, err = complete_with_backup(
        "You write concise bilingual restaurant summaries in plain text.", prompt,
        prefer_indic=lang in ("hi", "hinglish"),
    )
    if text:
        parsed = split_bilingual_summary(text)
        if parsed:
            en, hi = parsed
        elif any("\u0900" <= c <= "\u097f" for c in text):
            prose = text.strip()
            hi = prose
        else:
            en = text.strip()
    elif err:
        log.warning("daily summary LLM failed: %s", err)
        used = "fallback"
    body = prose if prose else f"{en}\n\n{hi}"
    wa = whatsapp_payload(name, body)
    rec = {
        "ts": time.time(),
        "date": datetime.now(ZoneInfo(settings.timezone)).date().isoformat(),
        "text_en": en, "text_hi": hi, "text": body,
        "provider": used, "whatsapp": wa,
    }
    return rec


def whatsapp_payload(restaurant: str, text: str) -> dict:
    """Shape that n8n / Meta WhatsApp Cloud API / most Indian BSPs can forward as-is."""
    return {
        "event": "daily_summary",
        "channel": "whatsapp",
        "restaurant": restaurant,
        "messaging_product": "whatsapp",
        "type": "text",
        "text": {"preview_url": False, "body": text[:4000]},
        "whatsapp_text": text[:4000],
    }


class DailySummaryScheduler(threading.Thread):
    def __init__(self, settings, db, pipeline, make_report, notifier):
        super().__init__(daemon=True, name="daily-summary")
        self.s, self.db, self.pipe = settings, db, pipeline
        self.make_report = make_report
        self.notifier = notifier
        self._stop_ev = threading.Event()

    def stop(self) -> None:
        self._stop_ev.set()

    def run_now(self, send: bool = True) -> dict:
        rec = build_summary(self.db, self.pipe, self.s, self.make_report)
        self.db.add_summary(rec["ts"], rec["date"], rec["text"], rec["text_en"], rec["text_hi"],
                            rec["provider"], rec["whatsapp"])
        if send:
            self._deliver(rec)
        return rec

    def _deliver(self, rec: dict) -> None:
        text = rec["text"]
        if self.notifier and getattr(self.notifier, "enabled", False):
            self.notifier.send_daily_summary(text, rec["whatsapp"])
        else:
            log.info("daily summary stored (no Telegram/webhook configured)")

    def run(self) -> None:
        while not self._stop_ev.wait(30):
            try:
                if not getattr(self.s, "daily_summary_enabled", True):
                    continue
                now = datetime.now(ZoneInfo(self.s.timezone))
                today = now.date().isoformat()
                hour = int(getattr(self.s, "daily_summary_hour", 22) or 22)
                if now.hour == hour and self.db.get_settings().get("last_daily_summary_date") != today:
                    self.db.set_setting("last_daily_summary_date", today)
                    self.run_now(send=True)
                    log.info("daily summary generated for %s", today)
            except Exception:
                log.exception("daily summary scheduler failed")
