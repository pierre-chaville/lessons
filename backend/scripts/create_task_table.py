"""Migration script to create task table"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import create_engine
from app.core.database import DATABASE_URL
from app.models import Task
from sqlmodel import SQLModel

engine = create_engine(DATABASE_URL)

def create_task_table():
    """Create the task table"""
    print("Creating task table...")
    # This will only create tables that don't exist yet
    SQLModel.metadata.create_all(engine, tables=[Task.__table__])
    print("Successfully created task table")

if __name__ == "__main__":
    create_task_table()

