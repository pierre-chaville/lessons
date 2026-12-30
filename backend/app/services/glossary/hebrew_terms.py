"""Glossary entries found in texts, for display in the user's Hebrew mode."""

from collections.abc import Iterable

from sqlmodel import Session

from app import crud
from app.utils.hebrew_text import hebrew_lookup_keys
from app.schemas.glossary import LessonHebrewTerm


def find_hebrew_terms(session: Session, texts: Iterable[str]) -> list[LessonHebrewTerm]:
    """Display data of the glossary entries that match a Hebrew expression of the texts."""
    norms, consonants = hebrew_lookup_keys("\n\n".join(texts))
    if not norms and not consonants:
        return []
    return [
        LessonHebrewTerm(
            id=entry.id,
            hebrew=entry.hebrew,
            hebrew_norm=entry.hebrew_norm,
            hebrew_cons=entry.hebrew_cons,
            translit=entry.translit or None,
            type=entry.type,
            display_mode=entry.display_mode,
            translation=entry.translation or None,
            sefaria_title=entry.sefaria_title or None,
            sefaria_ref=entry.sefaria_ref or None,
            validated=entry.status == "validated",
        )
        for entry in crud.get_glossary_entries_by_keys(session, norms, consonants)
    ]
