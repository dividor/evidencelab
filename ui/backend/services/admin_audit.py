"""Record in the audit log what an administrator changed or downloaded.

Each entry names the administrator (``user_id``, ``user_email``), the address
the request came from, and what changed in ``details``. Event names:

* Accounts: ``user_flags_changed`` (switched on or off, made or removed as an
  administrator, marked verified), ``admin_user_deleted``.
* Groups: ``group_created``, ``group_updated`` (which settings changed, not
  their values), ``group_deleted``, ``group_member_added``,
  ``group_member_removed``, ``group_datasources_set`` (before and after).
* Documents: ``document_edited`` (which fields), ``document_toc_edited``,
  ``document_reprocess_started``, ``document_toc_reprocess_started``.
* Downloads: ``activity_exported``, ``ratings_exported``,
  ``llm_usage_exported``, ``brief_check_exported``.
* API keys: ``api_key_created``, ``api_key_deleted`` (label and the
  key's displayed prefix, never the key).
"""

from typing import Any, Optional

from fastapi import Request

from ui.backend.auth.audit import write_audit_event


def client_ip(request: Optional[Request]) -> Optional[str]:
    """The address the request came from, as the API sees it."""
    if request is None or request.client is None:
        return None
    return request.client.host


async def record_admin_change(
    event: str, admin: Any, request: Optional[Request], **details: Any
) -> None:
    """Write one audit entry for ADMIN's action, with DETAILS as its details."""
    await write_audit_event(
        event,
        user_id=admin.id,
        user_email=admin.email,
        ip_address=client_ip(request),
        details={key: _plain(value) for key, value in details.items()},
    )


def _plain(value: Any) -> Any:
    """Make VALUE storable as JSON: ids and other objects become strings,
    sets become sorted lists."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (set, frozenset)):
        return sorted(str(item) for item in value)
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    return str(value)
