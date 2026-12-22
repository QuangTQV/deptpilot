"""authorize() + audit: every decision, allow or deny, is logged (spec 4.3)."""

from app.core import audit
from app.rbac.policy import Decision, Principal, Resource, authorize


async def check(
    user: Principal, permission: str, resource: Resource | None = None, *, action: str = ""
) -> Decision:
    decision = authorize(user, permission, resource)
    await audit.record(
        action or "authorize",
        actor_id=user.id,
        resource_type=resource.type if resource else "permission",
        resource_id=resource.id if resource else None,
        decision="allow" if decision.allow else "deny",
        details={"permission": permission, "reason": decision.reason},
    )
    return decision
