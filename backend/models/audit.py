"""
Module:
    models/audit.py
Deskripsi:
    Jejak audit: siapa melakukan apa, kapan. Ditulis dalam transaksi database yang
    sama dengan perubahannya, jadi tidak mungkin ada perubahan tanpa jejak.
"""

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, DateTime
from sqlmodel import Field, SQLModel


class AuditLog(SQLModel, table=True):
    __tablename__: Any = "audit_log"  # type: ignore[misc]

    id: int | None = Field(default=None, primary_key=True)
    actor_id: uuid.UUID = Field(foreign_key="auth.id", index=True, nullable=False)
    action: str = Field(max_length=50, index=True)       # mis. "item.update", "akun.ubah_status"
    entity: str = Field(max_length=50)                   # "item" / "auth"
    entity_id: str = Field(max_length=64, index=True)
    detail: str | None = None                            # JSON: sebelum/sesudah
    at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now()},
        nullable=False,
    )
