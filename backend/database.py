import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy.pool import NullPool

# Set DATABASE_URL to use Supabase (or any PostgreSQL). On Vercel, use Supabase's
# "Transaction pooler" connection string (port 6543).
# If not set, falls back to a local SQLite file so the project runs with zero setup.
ON_VERCEL = bool(os.environ.get("VERCEL"))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if not DATABASE_URL:
    if ON_VERCEL:
        raise RuntimeError("DATABASE_URL is not set. Add it in Vercel > Settings > Environment Variables.")
    DATABASE_URL = "sqlite:///./hostel.db"

# Supabase strings start with postgresql:// or postgres://; name the installed driver explicitly.
for prefix in ("postgres://", "postgresql://"):
    if DATABASE_URL.startswith(prefix):
        DATABASE_URL = "postgresql+psycopg2://" + DATABASE_URL[len(prefix):]

options = {}
if DATABASE_URL.startswith("sqlite"):
    options["connect_args"] = {"check_same_thread": False}
elif ON_VERCEL:
    options["poolclass"] = NullPool  # Supabase's pooler does the pooling
else:
    options["pool_pre_ping"] = True
engine = create_engine(DATABASE_URL, **options)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
