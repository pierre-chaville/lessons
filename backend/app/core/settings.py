"""Location of the backend folder and loading of the .env files."""

from pathlib import Path

from dotenv import find_dotenv, load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]


def env_files() -> list[Path]:
    """Existing .env files: found from the working directory, then backend/, then the repository root."""
    found = find_dotenv(usecwd=True)
    candidates = [Path(found)] if found else []
    candidates += [BACKEND_DIR / ".env", BACKEND_DIR.parent / ".env"]
    return [path for path in candidates if path.exists()]


def load_env_files() -> None:
    """Load the .env files into the environment. The last file that sets a variable wins."""
    for path in env_files():
        load_dotenv(path, override=True, encoding="utf-8-sig")
