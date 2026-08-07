import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

# Set DATABASE_URL to your MySQL connection string in production, e.g.:
#   mysql+pymysql://user:password@localhost:3306/hostel_checkin
# If not set, falls back to a local SQLite file so the project runs with zero setup.
DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./hostel.db")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
