"""
Module:
    services/audit.py
Deskripsi:
    Pencatatan jejak audit. `catat` hanya menambahkan baris ke sesi; barisnya ikut
    tersimpan (atau ikut batal) bersama perubahan utama dalam satu commit.
"""

import json
import uuid
from typing import Any

from sqlmodel.ext.asyncio.session import AsyncSession

from ..models.audit import AuditLog


def catat(
    session: AsyncSession,
    actor_id: uuid.UUID,
    action: str,
    entity: str,
    entity_id: Any,
    detail: dict[str, Any] | None = None,
) -> None:
    session.add(AuditLog(
        actor_id=actor_id,
        action=action,
        entity=entity,
        entity_id=str(entity_id),
        detail=json.dumps(detail, ensure_ascii=False, default=str) if detail else None,
    ))
