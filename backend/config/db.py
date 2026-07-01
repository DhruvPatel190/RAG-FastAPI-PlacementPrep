import os
from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session
from contextlib import contextmanager

# Database URL from environment
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/ai_interview_agent"
)

# Create SQLAlchemy engine
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
    echo=False  # Set to True for SQL query logging
)

# Create sessionmaker
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Base class for models
Base = declarative_base()

def get_db() -> Session:
    """
    Dependency function for FastAPI routes.
    Returns a database session.
    """
    db = SessionLocal()
    try:
        return db
    except Exception:
        db.close()
        raise

@contextmanager
def get_db_context():
    """
    Context manager for database sessions.
    Use in non-FastAPI contexts.
    """
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

def init_db():
    """
    Initialize database tables.
    Call this on application startup.
    """
    from backend.config import models  # Import models to register them
    Base.metadata.create_all(bind=engine)
    print(f"[INFO] Connected to PostgreSQL database")

def close_db():
    """
    Close database connections.
    Call this on application shutdown.
    """
    engine.dispose()
    print("[INFO] Database connections closed")
