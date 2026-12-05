"""Account-only key administration for isolated development.
No production entry point, external provider access or publishing functionality.
"""
from sqlalchemy import select, update
from release_manager.models import AccessKey, Audit
from release_manager.security import now

def require_owner(actor_id, owners):
    if actor_id not in owners:
        raise PermissionError("Owner access required")

def list_keys(sessions, actor_id, owners):
    require_owner(actor_id, owners)
    with sessions() as session:
        rows = session.scalars(select(AccessKey).order_by(AccessKey.id.desc()).limit(100)).all()
        clock = now()
        return [{"id": k.id, "duration_days": k.duration_days, "remaining": k.remaining,
                 "expires_at": k.expires_at,
                 "status": "expired" if k.expires_at <= clock else ("unavailable" if k.remaining == 0 else "available")}
                for k in rows]

def revoke_key(sessions, actor_id, owners, key_id):
    require_owner(actor_id, owners)
    with sessions.begin() as session:
        result = session.execute(update(AccessKey).where(
            AccessKey.id == key_id, AccessKey.remaining > 0
        ).values(remaining=0))
        if result.rowcount == 0:
            if session.get(AccessKey, key_id) is None:
                raise LookupError("Key not found")
            return False
        session.add(Audit(actor_id=actor_id, action="revoke_key",
                          description=f"Access key {key_id} disabled", created_at=now()))
    return True
