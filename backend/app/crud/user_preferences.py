"""Database access for user preferences (always the signed-in user's own row)."""

from datetime import datetime
from typing import Any, Dict, Optional

from sqlmodel import Session

from app.models import UserPreference


def get_user_preference(session: Session, user_id: str) -> Optional[UserPreference]:
    return session.get(UserPreference, user_id)


def set_user_hebrew_display(
    session: Session, user_id: str, hebrew_display: Dict[str, Any]
) -> UserPreference:
    """Create or replace the user's Hebrew display settings."""
    preference = session.get(UserPreference, user_id)
    if preference is None:
        preference = UserPreference(user_id=user_id)
    preference.hebrew_display = hebrew_display
    preference.updated_at = datetime.utcnow()
    session.add(preference)
    session.commit()
    session.refresh(preference)
    return preference
