import os
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker, Session
from app.config import settings, BACKEND_DIR

# Ensure data directory exists if using relative sqlite path
if settings.DATABASE_URL.startswith("sqlite"):
    db_relative = settings.DATABASE_URL.replace("sqlite:///", "")
    db_path = BACKEND_DIR / db_relative if not os.path.isabs(db_relative) else Path(db_relative)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False}
    )
else:
    engine = create_engine(settings.DATABASE_URL)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def init_db():
    import app.models  # Ensure all models are imported
    Base.metadata.create_all(bind=engine)
    
    # Auto-migrate SQLite missing columns if table already exists
    if str(engine.url).startswith("sqlite"):
        try:
            with engine.connect() as conn:
                from sqlalchemy import text
                # Check tickets columns
                res = conn.execute(text("PRAGMA table_info(tickets)")).fetchall()
                existing_cols = {row[1] for row in res}
                cols_to_add = [
                    ("triage_summary", "TEXT"),
                    ("topic_locked", "BOOLEAN DEFAULT 0"),
                    ("priority_locked", "BOOLEAN DEFAULT 0"),
                    ("sla_warning_sent", "BOOLEAN DEFAULT 0"),
                    ("sla_breached_sent", "BOOLEAN DEFAULT 0"),
                    ("resolved_at", "DATETIME"),
                    ("resolved_by", "VARCHAR(32)"),
                    ("csat_score", "INTEGER"),
                    ("csat_comment", "TEXT"),
                    ("csat_at", "DATETIME"),
                    ("is_historical", "BOOLEAN DEFAULT 0"),
                    ("ai_suggested_citations_json", "TEXT"),
                ]
                for col_name, col_type in cols_to_add:
                    if col_name not in existing_cols:
                        conn.execute(text(f"ALTER TABLE tickets ADD COLUMN {col_name} {col_type}"))

                msg_res = conn.execute(text("PRAGMA table_info(messages)")).fetchall()
                msg_cols = {row[1] for row in msg_res}
                if "citations_json" not in msg_cols:
                    conn.execute(text("ALTER TABLE messages ADD COLUMN citations_json TEXT"))

                order_res = conn.execute(text("PRAGMA table_info(orders)")).fetchall()
                order_cols = {row[1] for row in order_res}
                if "refunded_at" not in order_cols:
                    conn.execute(text("ALTER TABLE orders ADD COLUMN refunded_at DATETIME"))

                kb_res = conn.execute(text("PRAGMA table_info(knowledge_articles)")).fetchall()
                kb_cols = {row[1] for row in kb_res}
                if "version" not in kb_cols:
                    conn.execute(text("ALTER TABLE knowledge_articles ADD COLUMN version INTEGER DEFAULT 1"))
                conn.commit()
        except Exception as e:
            print(f"Warning during auto-migration: {e}")

