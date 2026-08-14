"""SQLAlchemy engine, session factory, and FastAPI DB dependency for ExpenseFlow."""

import os
from collections.abc import Generator

from dotenv import load_dotenv
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

load_dotenv()

DATABASE_URL: str = os.environ.get("EXPENSEFLOW_DATABASE_URL", "sqlite:///./expenseflow.db")

engine: Engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})

SessionLocal: sessionmaker[Session] = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """Declarative base class for all ORM models."""


def get_db() -> Generator[Session, None, None]:
    """Yield a database session for a single request, closing it afterwards."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create all tables registered on Base's metadata.

    Imports app.models locally (not at module load time) to avoid a circular
    import with models.py, which imports Base from this module. Without this
    import, Base.metadata would be empty for any caller that hasn't already
    imported app.models, and create_all() would silently create nothing.
    """
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
