"""Database access for the Hebrew-keyed glossary and the read-only legacy glossary."""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from sqlalchemy import String, cast, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, func, select

from app.models import GlossaryEntry, LegacyGlossaryEntry
from app.utils.hebrew_text import hebrew_consonants, normalize_hebrew


class GlossaryConflictError(Exception):
    """Another glossary entry already has the same hebrew_norm key."""


# Fields a caller may set on a GlossaryEntry (hebrew_norm/hebrew_cons are derived).
GLOSSARY_EDITABLE_FIELDS = (
    "hebrew",
    "translit",
    "aliases",
    "type",
    "display_mode",
    "status",
    "source",
    "context_lesson",
    "context_paragraph",
    "translation",
    "sefaria_title",
    "sefaria_ref",
)


def _apply_glossary_fields(entry: GlossaryEntry, fields: Dict[str, Any]) -> None:
    for name, value in fields.items():
        if name not in GLOSSARY_EDITABLE_FIELDS:
            raise ValueError(f"Unknown glossary field: {name}")
        if isinstance(value, Enum):
            value = value.value
        setattr(entry, name, value)
    entry.hebrew_norm = normalize_hebrew(entry.hebrew)
    entry.hebrew_cons = hebrew_consonants(entry.hebrew)


def _ensure_unique_hebrew_norm(
    session: Session, hebrew_norm: str, exclude_id: Optional[int] = None
) -> None:
    existing = get_glossary_entry_by_hebrew_norm(session, hebrew_norm)
    if existing and existing.id != exclude_id:
        raise GlossaryConflictError(hebrew_norm)


def create_glossary_entry(session: Session, fields: Dict[str, Any]) -> GlossaryEntry:
    """Create a glossary entry; raises GlossaryConflictError on duplicate key."""
    entry = GlossaryEntry(hebrew="", hebrew_norm="", hebrew_cons="")
    _apply_glossary_fields(entry, fields)
    _ensure_unique_hebrew_norm(session, entry.hebrew_norm)
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return entry


def get_glossary_entry(session: Session, entry_id: int) -> Optional[GlossaryEntry]:
    """Get glossary entry by ID."""
    return session.get(GlossaryEntry, entry_id)


def get_glossary_entry_by_hebrew_norm(session: Session, hebrew_norm: str) -> Optional[GlossaryEntry]:
    """Get glossary entry by its exact key."""
    statement = select(GlossaryEntry).where(GlossaryEntry.hebrew_norm == hebrew_norm)
    return session.exec(statement).first()


def get_all_glossary_entries(session: Session) -> List[GlossaryEntry]:
    """Get all glossary entries, ordered by consonantal form."""
    statement = select(GlossaryEntry).order_by(GlossaryEntry.hebrew_cons, GlossaryEntry.id)
    return list(session.exec(statement).all())


def list_glossary_entries(
    session: Session,
    query: Optional[str] = None,
    entry_type: Optional[str] = None,
    status: Optional[str] = None,
    page: int = 1,
    per_page: int = 50,
) -> tuple[List[GlossaryEntry], int]:
    """Filtered, paginated glossary listing. Returns (entries, total).

    ``query`` matches Hebrew (ignoring niqqud) or, case-insensitively,
    the transliteration, aliases or translation.
    """
    conditions = []
    if query and query.strip():
        text_query = query.strip()
        like = f"%{text_query}%"
        matches = [
            GlossaryEntry.translit.ilike(like),
            cast(GlossaryEntry.aliases, String).ilike(like),
            GlossaryEntry.translation.ilike(like),
        ]
        cons_query = hebrew_consonants(text_query)
        if cons_query:
            matches.append(GlossaryEntry.hebrew_cons.contains(cons_query))
        conditions.append(or_(*matches))
    if entry_type:
        conditions.append(GlossaryEntry.type == entry_type)
    if status:
        conditions.append(GlossaryEntry.status == status)

    total = session.exec(select(func.count()).select_from(GlossaryEntry).where(*conditions)).one()
    statement = (
        select(GlossaryEntry)
        .where(*conditions)
        .order_by(GlossaryEntry.hebrew_cons, GlossaryEntry.id)
        .offset((page - 1) * per_page)
        .limit(per_page)
    )
    return list(session.exec(statement).all()), int(total)


def update_glossary_entry(
    session: Session, entry_id: int, fields: Dict[str, Any]
) -> Optional[GlossaryEntry]:
    """Update a glossary entry; raises GlossaryConflictError on duplicate key."""
    entry = session.get(GlossaryEntry, entry_id)
    if not entry:
        return None
    _apply_glossary_fields(entry, fields)
    _ensure_unique_hebrew_norm(session, entry.hebrew_norm, exclude_id=entry.id)
    entry.updated_at = datetime.utcnow()
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return entry


def delete_glossary_entry(session: Session, entry_id: int) -> bool:
    """Delete a glossary entry."""
    entry = session.get(GlossaryEntry, entry_id)
    if not entry:
        return False
    session.delete(entry)
    session.commit()
    return True


def add_missing_glossary_entries(
    session: Session,
    candidates: List[Dict[str, Any]],
    status: str,
    source: str,
) -> List[GlossaryEntry]:
    """Insert candidates whose hebrew_norm is not yet in the glossary.

    Each candidate is a dict of editable glossary fields with at least
    ``hebrew``; the first candidate wins for a given key. Existing entries are
    never modified. Inserts run in savepoints so a concurrent insert of the
    same key is skipped instead of failing the batch. Commits.
    """
    by_norm: Dict[str, Dict[str, Any]] = {}
    for candidate in candidates:
        hebrew_norm = normalize_hebrew(candidate.get("hebrew") or "")
        if hebrew_norm and hebrew_norm not in by_norm:
            by_norm[hebrew_norm] = candidate
    if not by_norm:
        return []

    existing: set[str] = set()
    norms = list(by_norm)
    for offset in range(0, len(norms), 500):
        chunk = norms[offset:offset + 500]
        existing.update(
            session.exec(
                select(GlossaryEntry.hebrew_norm).where(GlossaryEntry.hebrew_norm.in_(chunk))
            ).all()
        )

    created: List[GlossaryEntry] = []
    for hebrew_norm, candidate in by_norm.items():
        if hebrew_norm in existing:
            continue
        entry = GlossaryEntry(hebrew="", hebrew_norm="", hebrew_cons="")
        _apply_glossary_fields(entry, {**candidate, "status": status, "source": source})
        try:
            with session.begin_nested():
                session.add(entry)
        except IntegrityError:
            # Inserted concurrently by another task: keep the existing entry.
            continue
        created.append(entry)
    session.commit()
    return created


def _glossary_to_complete_condition():
    """Entries the LLM must complete: no transliteration yet, not rejected."""
    return (
        or_(GlossaryEntry.translit.is_(None), GlossaryEntry.translit == ""),
        GlossaryEntry.status != "rejected",
    )


def get_glossary_entries_to_complete(
    session: Session, limit: Optional[int] = None
) -> List[GlossaryEntry]:
    """Entries waiting for LLM completion, oldest first."""
    statement = (
        select(GlossaryEntry)
        .where(*_glossary_to_complete_condition())
        .order_by(GlossaryEntry.id)
    )
    if limit is not None:
        statement = statement.limit(limit)
    return list(session.exec(statement).all())


def count_glossary_entries_to_complete(session: Session) -> int:
    statement = select(func.count()).select_from(GlossaryEntry).where(
        *_glossary_to_complete_condition()
    )
    return int(session.exec(statement).one())


def fill_glossary_entry(
    session: Session, entry: GlossaryEntry, fields: Dict[str, Any]
) -> GlossaryEntry:
    """Set completed fields on an entry (no commit; ``hebrew`` is not editable here)."""
    if "hebrew" in fields:
        raise ValueError("fill_glossary_entry cannot change the Hebrew key")
    _apply_glossary_fields(entry, fields)
    entry.updated_at = datetime.utcnow()
    session.add(entry)
    return entry


def get_glossary_entries_by_keys(
    session: Session, norms: set[str], consonants: set[str], chunk_size: int = 500
) -> List[GlossaryEntry]:
    """Non-rejected entries whose ``hebrew_norm`` or ``hebrew_cons`` is in the given keys."""
    found: Dict[int, GlossaryEntry] = {}
    for column, keys in ((GlossaryEntry.hebrew_norm, sorted(norms)), (GlossaryEntry.hebrew_cons, sorted(consonants))):
        for index in range(0, len(keys), chunk_size):
            statement = select(GlossaryEntry).where(
                column.in_(keys[index:index + chunk_size]),
                GlossaryEntry.status != "rejected",
            )
            for entry in session.exec(statement).all():
                found[entry.id] = entry
    return [found[entry_id] for entry_id in sorted(found)]


def get_all_legacy_glossary_entries(session: Session) -> List[LegacyGlossaryEntry]:
    """Legacy transliteration glossary (read-only), ordered by standard form."""
    statement = select(LegacyGlossaryEntry).order_by(LegacyGlossaryEntry.standard)
    return list(session.exec(statement).all())
