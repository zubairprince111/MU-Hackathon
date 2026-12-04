"""Domain errors (Section 12). Each carries a stable code, a human message and a
`detail` the caller can act on. The API maps them to HTTP status codes; the three
409s are distinct classes so a caller can tell them apart."""
from __future__ import annotations


class DomainError(Exception):
    code = "DOMAIN_ERROR"

    def __init__(self, message: str, detail: str = "", **context: object):
        super().__init__(message)
        self.message = message
        self.detail = detail
        self.context = context


class ValidationFailed(DomainError):  # 400 / 422
    code = "VALIDATION_FAILED"

    def __init__(self, field: str, problem: str):
        super().__init__(f"Field '{field}' {problem}.", f"Correct the field '{field}' and resubmit.", field=field)


class UnknownIdentifier(DomainError):  # 404 - never substitute a valid identifier
    code = "NOT_FOUND"

    def __init__(self, kind: str, identifier: str):
        super().__init__(f"Unknown {kind} '{identifier}'.",
                         "The referenced record was not found; nothing was substituted. The request stays in manual review.",
                         kind=kind, identifier=identifier)


class PermissionDenied(DomainError):  # 403
    code = "PERMISSION_DENIED"

    def __init__(self, action: str, role: str, allowed_roles: list[str]):
        super().__init__(f"Role '{role}' may not {action}.",
                         f"Required role: one of {', '.join(allowed_roles)}.",
                         action=action, role=role, allowed_roles=allowed_roles)


class ApprovalMissing(DomainError):  # 409
    code = "APPROVAL_REQUIRED"

    def __init__(self, action_id: str, approver_roles: list[str], current_status: str):
        super().__init__(f"Action '{action_id}' requires human approval that has not been granted.",
                         f"Ask an approver ({', '.join(approver_roles)}) to approve it. Incident left in {current_status}.",
                         action_id=action_id, approver_roles=approver_roles, current_status=current_status)


class InvalidTransition(DomainError):  # 409
    code = "INVALID_TRANSITION"

    def __init__(self, current_status: str, target: str, reason: str = ""):
        why = f" {reason}" if reason else ""
        super().__init__(f"Cannot move from {current_status} to {target}.{why}",
                         f"The incident stays in {current_status}.",
                         current_status=current_status, target=target)


class RecentHumanChange(DomainError):  # 409
    code = "RECENT_HUMAN_CHANGE"

    def __init__(self, human: str, changed_at: str, age_minutes: float, current_status: str):
        super().__init__(f"The target was changed by {human} at {changed_at} ({age_minutes:.0f} min ago).",
                         f"No automatic action taken; incident left in {current_status}. Request review instead.",
                         human=human, changed_at=changed_at, age_minutes=age_minutes, current_status=current_status)


class ClosureWithoutVerification(DomainError):  # 409
    code = "VERIFICATION_REQUIRED"

    def __init__(self, current_status: str):
        super().__init__("Closure refused: no verified recovery is recorded.",
                         f"Record a verification first. Incident left in {current_status}.",
                         current_status=current_status)


class ReadOnlyMode(DomainError):  # 503 - fail closed
    code = "READ_ONLY_MODE"

    def __init__(self, reason: str):
        super().__init__("Remediation refused: the platform is in read-only mode.", reason)


class DependencyUnavailable(DomainError):  # 503 - AI / telemetry down, input preserved
    code = "DEPENDENCY_UNAVAILABLE"

    def __init__(self, dependency: str, reason: str):
        super().__init__(f"{dependency} is unavailable.",
                         f"{reason} The input is preserved and the record is in manual review.",
                         dependency=dependency)
