"""Audit logging — security-relevant admin/system actions are appended to
the audit_logs table (actor, action, entity, detail)."""

from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog


def write_audit(
    db: Session,
    *,
    actor_email: str | None,
    actor_role: str | None,
    action: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    detail: str | None = None,
    ip_address: str | None = None,
) -> None:
    """Append one audit row. Safe to call inside any open transaction —
    the caller decides when to commit."""
    db.add(
        AuditLog(
            actor_email=actor_email,
            actor_role=actor_role,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            detail=detail,
            ip_address=ip_address,
        )
    )
