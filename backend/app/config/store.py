"""Loading and saving of the configuration stored in the database."""

from typing import Any, Dict
import copy
import logging

import yaml
from sqlmodel import Session

from app.config.defaults import DEFAULT_CONFIG
from app.config.normalize import normalize_config
from app.core.database import create_db_and_tables, engine
from app.core.settings import BACKEND_DIR
from app.models import AppConfig

logger = logging.getLogger(__name__)

CONFIG_FILE = BACKEND_DIR / "data/config.yaml"
CONFIG_RECORD_ID = 1


def _get_db_config(session: Session) -> Dict[str, Any]:
    record = session.get(AppConfig, CONFIG_RECORD_ID)
    if record and isinstance(record.data, dict):
        return record.data
    return {}


def _save_db_config_in_session(session: Session, config: Dict[str, Any]) -> None:
    record = session.get(AppConfig, CONFIG_RECORD_ID)
    if record is None:
        record = AppConfig(id=CONFIG_RECORD_ID, data=config)
        session.add(record)
    else:
        record.data = config
    session.flush()


def load_config_from_session(session: Session) -> Dict[str, Any]:
    """Load configuration using an existing transaction/session."""
    db_config = _get_db_config(session)
    if not db_config:
        file_config = {}
        if CONFIG_FILE.exists():
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                file_config = yaml.safe_load(f) or {}
        normalized = normalize_config(file_config)
        _save_db_config_in_session(session, normalized)
        return normalized

    normalized = normalize_config(db_config)
    if normalized != db_config or "api_key" in db_config:
        _save_db_config_in_session(session, normalized)
    return normalized


def save_config_in_session(session: Session, config: Dict[str, Any]) -> Dict[str, Any]:
    """Save a full configuration snapshot using an existing transaction/session."""
    normalized = normalize_config(config)
    _save_db_config_in_session(session, normalized)
    return normalized


def load_config() -> Dict[str, Any]:
    """Load configuration from DB (seeded from config.yaml if empty)."""
    try:
        create_db_and_tables()
        with Session(engine) as session:
            config = load_config_from_session(session)
            session.commit()
            return config
    except Exception:
        logger.exception("Error loading config, using the defaults")
        return copy.deepcopy(DEFAULT_CONFIG)


def get_config_value(key_path: str, default=None) -> Any:
    """Get a specific configuration value using dot notation (e.g., 'transcribe.model')."""
    config = load_config()
    keys = key_path.split(".")
    value = config
    for key in keys:
        if isinstance(value, dict) and key in value:
            value = value[key]
        else:
            return default
    return value
