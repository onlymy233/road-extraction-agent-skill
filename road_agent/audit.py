from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class AuditEvent:
    event_id: str
    timestamp: str
    run_id: str
    agent: str
    event_type: str
    entity_type: str | None = None
    entity_id: str | None = None
    action: str | None = None
    before: Any = None
    after: Any = None
    parameters: dict[str, Any] = field(default_factory=dict)
    evidence: dict[str, Any] = field(default_factory=dict)
    confidence: float | None = None
    requires_human: bool = False
    approved_by: str | None = None
    parent_event_id: str | None = None
    prev_hash: str | None = None
    hash: str | None = None


class AuditLog:
    """Append-only JSONL audit log with a SHA-256 hash chain."""

    def __init__(self, path: str | Path, run_id: str | None = None, agent: str = "road-extraction-agent"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id or uuid.uuid4().hex
        self.agent = agent
        self._prev_hash = self._read_last_hash()

    def _read_last_hash(self) -> str | None:
        if not self.path.exists():
            return None
        last = None
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    last = json.loads(line)
        return last.get("hash") if last else None

    def record(
        self,
        event_type: str,
        *,
        entity_type: str | None = None,
        entity_id: str | None = None,
        action: str | None = None,
        before: Any = None,
        after: Any = None,
        parameters: dict[str, Any] | None = None,
        evidence: dict[str, Any] | None = None,
        confidence: float | None = None,
        requires_human: bool = False,
        approved_by: str | None = None,
        parent_event_id: str | None = None,
    ) -> AuditEvent:
        event = AuditEvent(
            event_id=uuid.uuid4().hex,
            timestamp=utc_now(),
            run_id=self.run_id,
            agent=self.agent,
            event_type=event_type,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            before=before,
            after=after,
            parameters=parameters or {},
            evidence=evidence or {},
            confidence=confidence,
            requires_human=requires_human,
            approved_by=approved_by,
            parent_event_id=parent_event_id,
            prev_hash=self._prev_hash,
        )
        payload = asdict(event)
        payload["hash"] = None
        event.hash = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(canonical_json(asdict(event)) + "\n")
        self._prev_hash = event.hash
        return event

    def parameter_change(
        self,
        *,
        parameter: str,
        old_value: Any,
        new_value: Any,
        reason: str,
        evidence: dict[str, Any] | None = None,
        confidence: float | None = None,
        approved_by: str | None = None,
        applied: bool = False,
    ) -> AuditEvent:
        return self.record(
            "parameter_applied" if applied else "parameter_proposed",
            entity_type="parameter",
            entity_id=parameter,
            action="set",
            before={"value": old_value},
            after={"value": new_value},
            parameters={"parameter": parameter},
            evidence={"reason": reason, **(evidence or {})},
            confidence=confidence,
            requires_human=approved_by is None,
            approved_by=approved_by,
        )

    def gap_decision(
        self,
        *,
        candidate_id: str,
        decision: str,
        reason: str,
        geometry_before: Any = None,
        geometry_after: Any = None,
        parameters: dict[str, Any] | None = None,
        evidence: dict[str, Any] | None = None,
        confidence: float | None = None,
        approved_by: str | None = None,
    ) -> AuditEvent:
        return self.record(
            "gap_connection_decided",
            entity_type="gap_candidate",
            entity_id=candidate_id,
            action=decision,
            before=geometry_before,
            after=geometry_after,
            parameters=parameters or {},
            evidence={"reason": reason, **(evidence or {})},
            confidence=confidence,
            requires_human=approved_by is None,
            approved_by=approved_by,
        )

    def verify(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"valid": False, "reason": "audit file does not exist", "events": 0}
        previous = None
        count = 0
        with self.path.open("r", encoding="utf-8") as fh:
            for line_no, line in enumerate(fh, start=1):
                if not line.strip():
                    continue
                event = json.loads(line)
                expected_prev = event.get("prev_hash")
                if expected_prev != previous:
                    return {"valid": False, "reason": "prev_hash mismatch", "line": line_no, "events": count}
                stored_hash = event.get("hash")
                payload = dict(event)
                payload["hash"] = None
                calculated = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
                if calculated != stored_hash:
                    return {"valid": False, "reason": "hash mismatch", "line": line_no, "events": count}
                previous = stored_hash
                count += 1
        return {"valid": True, "events": count, "last_hash": previous}
