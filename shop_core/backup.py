from datetime import datetime, timedelta
from pathlib import Path
import sqlite3

from .db import DB_PATH

ROOT = Path(__file__).resolve().parent.parent
BACKUP_DIR = ROOT / "backups"
KEEP_DAYS = 30

def create_backup():
    """Create a consistent SQLite backup, even while the database is open."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    destination = BACKUP_DIR / f"shop_backup_{stamp}.sqlite3"
    source_conn = sqlite3.connect(DB_PATH)
    target_conn = sqlite3.connect(destination)
    try:
        source_conn.backup(target_conn)
    finally:
        target_conn.close()
        source_conn.close()
    return destination

def create_daily_backup_if_needed():
    """Create at most one automatic backup per local calendar day."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    existing = list(BACKUP_DIR.glob(f"shop_backup_{today}_*.sqlite3"))
    if existing:
        return None
    return create_backup()

def prune_old_backups():
    """Keep recent backups; never touch the live shop.db."""
    cutoff = datetime.now() - timedelta(days=KEEP_DAYS)
    for path in BACKUP_DIR.glob("shop_backup_*.sqlite3"):
        try:
            modified = datetime.fromtimestamp(path.stat().st_mtime)
            if modified < cutoff:
                path.unlink()
        except OSError:
            # A backup that cannot be inspected/deleted is left untouched.
            pass
