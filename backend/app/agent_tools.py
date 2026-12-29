"""Whitelisted actions the reasoning agent may take.

Unknown tool names are rejected. In *suggest* mode tools are recorded but not executed.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable

log = logging.getLogger("agent.tools")

ALLOWED_TOOLS = (
    "send_alert",
    "escalate_alert",
    "notify_staff",
    "recommend_seating",
    "flag_table",
    "write_note",
)


class ToolError(ValueError):
    pass


class AgentTools:
    def __init__(self, db, pipeline, notifier=None):
        self.db = db
        self.pipeline = pipeline
        self.notifier = notifier or getattr(pipeline, "notifier", None)
        self._handlers: dict[str, Callable[[dict], dict]] = {
            "send_alert": self._send_alert,
            "escalate_alert": self._escalate_alert,
            "notify_staff": self._notify_staff,
            "recommend_seating": self._recommend_seating,
            "flag_table": self._flag_table,
            "write_note": self._write_note,
        }

    def execute(self, name: str, args: dict | None, *, auto: bool, decision_id: int | None = None) -> dict:
        name = str(name or "").strip()
        args = dict(args or {})
        if name not in self._handlers:
            raise ToolError(f"tool {name!r} is not on the whitelist")
        record = {"tool": name, "args": args, "executed": False, "result": None, "mode": "auto" if auto else "suggest"}
        if not auto:
            record["result"] = {"suggested": True}
            self.db.log_event(time.time(), "ai_tool_suggested", args.get("table_id") or args.get("table"),
                              {"tool": name, "args": args, "decision_id": decision_id})
            return record
        try:
            result = self._handlers[name](args)
            record["executed"] = True
            record["result"] = result
            self.db.log_event(time.time(), "ai_tool", args.get("table_id") or args.get("table"),
                              {"tool": name, "args": args, "result": result, "decision_id": decision_id})
        except Exception as e:
            log.warning("tool %s failed: %s", name, e)
            record["result"] = {"error": str(e)}
        return record

    def _table_ok(self, table_id: str | None) -> str:
        tid = str(table_id or "").strip().upper()
        known = {t.id for t in getattr(self.pipeline, "trackers", [])}
        if known and tid not in known:
            raise ToolError(f"unknown table {tid}")
        return tid

    def _send_alert(self, args: dict) -> dict:
        table = str(args.get("table_id") or args.get("table") or "FLOOR")
        message = str(args.get("message") or "AI service alert")[:240]
        severity = str(args.get("severity") or "warning")
        if severity not in ("info", "warning", "critical"):
            severity = "warning"
        now = time.time()
        if hasattr(self.pipeline, "_raise_alert"):
            self.pipeline._raise_alert(now, "ai_attention", table, severity, message,
                                       {"source": "ai", "message": message})
            return {"ok": True, "table": table, "kind": "ai_attention"}
        aid = self.db.add_alert(now, "ai_attention", table, severity, message, {"source": "ai"})
        return {"ok": True, "id": aid}

    def _escalate_alert(self, args: dict) -> dict:
        alert_id = args.get("alert_id")
        note = str(args.get("message") or "Escalated by AI floor manager")[:240]
        if alert_id:
            rows = self.db.alerts_since(time.time() - 48 * 3600, 200)
            match = next((a for a in rows if a["id"] == int(alert_id)), None)
            if match:
                self.db._exec("UPDATE alerts SET severity=? WHERE id=?", ("critical", int(alert_id)))
        payload = {"id": alert_id, "kind": "ai_escalation", "table": args.get("table_id") or "",
                   "message": note, "ts": time.time()}
        if self.notifier:
            self.notifier.send("alert", payload)
        return {"ok": True, "escalated": alert_id, "message": note}

    def _notify_staff(self, args: dict) -> dict:
        message = str(args.get("message") or "").strip()[:300]
        if not message:
            raise ToolError("notify_staff needs a message")
        contact = str(args.get("contact") or args.get("to") or "staff")
        payload = {"id": 0, "kind": "ai_notify", "table": args.get("table_id") or "",
                   "message": f"{contact}: {message}", "ts": time.time()}
        sent = False
        if self.notifier and getattr(self.notifier, "enabled", False):
            self.notifier.send("alert", payload)
            sent = True
        self.db.add_note(time.time(), "notify", message, table_id=args.get("table_id"), meta={"contact": contact, "sent": sent})
        return {"ok": True, "sent": sent, "contact": contact}

    def _recommend_seating(self, args: dict) -> dict:
        table = self._table_ok(args.get("table_id") or args.get("table"))
        party = int(args.get("party_size") or args.get("guests") or 2)
        note = str(args.get("reason") or f"Seat party of {party} at {table}")[:240]
        self.db.add_note(time.time(), "seating", note, table_id=table, meta={"party_size": party})
        return {"ok": True, "table": table, "party_size": party}

    def _flag_table(self, args: dict) -> dict:
        table = self._table_ok(args.get("table_id") or args.get("table"))
        reason = str(args.get("reason") or args.get("message") or "flagged by AI")[:240]
        self.db.add_note(time.time(), "flag", reason, table_id=table, meta={"reason": reason})
        return {"ok": True, "table": table, "flagged": True}

    def _write_note(self, args: dict) -> dict:
        text = str(args.get("text") or args.get("message") or "").strip()[:500]
        if not text:
            raise ToolError("write_note needs text")
        nid = self.db.add_note(time.time(), "note", text, table_id=args.get("table_id"), meta=args.get("meta") or {})
        return {"ok": True, "id": nid}
