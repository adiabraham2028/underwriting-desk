import uuid
from sqlalchemy import ForeignKey, JSON, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from database import Base


class T12Profile(Base):
    __tablename__ = "local_t12_profiles"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    layout: Mapped[str] = mapped_column(String, nullable=False, index=True)
    description: Mapped[str] = mapped_column(String, nullable=False)
    chart: Mapped[list] = mapped_column(JSON, nullable=False)


class T12SessionProfile(Base):
    __tablename__ = "local_t12_session_profiles"
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("classification_sessions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("local_t12_profiles.id"), nullable=False, index=True
    )


class T12MemoryScope(Base):
    __tablename__ = "local_t12_memory_scopes"
    classification_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("line_item_classifications.id", ondelete="CASCADE"),
        primary_key=True,
    )
    scope: Mapped[str] = mapped_column(String, nullable=False)
    profile_id: Mapped[str | None] = mapped_column(ForeignKey("local_t12_profiles.id"), index=True)
    code_hash: Mapped[str | None] = mapped_column(String)
