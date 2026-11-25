import sys
import logging
from app.rag.ingestion import run_full_ingestion

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

def main():
    force = "--force" in sys.argv
    print("[DeskPilot Ingest] Starting knowledge base ingestion...")
    run_full_ingestion(force=force)
    print("[DeskPilot Ingest] Ingestion complete.")

if __name__ == "__main__":
    main()
