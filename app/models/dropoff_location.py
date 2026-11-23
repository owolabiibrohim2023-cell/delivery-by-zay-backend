"""DropoffLocation model — Abuja & Lagos drop-off points (editable placeholders)."""

from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class DropoffLocation(Base):
    __tablename__ = "dropoff_locations"

    id: Mapped[int] = mapped_column(primary_key=True)
    city: Mapped[str] = mapped_column(String(120), index=True, nullable=False)  # Abuja | Lagos
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    address: Mapped[str | None] = mapped_column(String(500))   # editable placeholder until confirmed
    opening_hours: Mapped[str | None] = mapped_column(String(255))  # editable placeholder
    phone: Mapped[str | None] = mapped_column(String(50))
    email: Mapped[str | None] = mapped_column(String(255))
    map_url: Mapped[str | None] = mapped_column(String(500))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
