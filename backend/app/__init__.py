"""Application package. Importing it loads the .env files, so every module can read os.environ."""

from app.core.settings import load_env_files

load_env_files()
