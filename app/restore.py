"""Restore a backup:  python -m app.restore <backup file>   (run with no file to list them)"""
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from .db import BACKUP_DIR, DB_PATH, POSTGRES, backup, check_database


def restore(source: Path):
    if POSTGRES:
        raise SystemExit("This restores SQLite only. For Postgres use your database provider's restore.")
    check_database(source)
    saved = backup("before-restore") if DB_PATH.exists() else None
    with closing(sqlite3.connect(source)) as old, closing(sqlite3.connect(DB_PATH, timeout=30)) as live:
        old.backup(live)  # goes through SQLite's locking, so it is safe while the app is up
    return saved


if __name__ == "__main__":
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_file():
        print("\n".join(str(p) for p in sorted(BACKUP_DIR.glob("*.db"))) or "No backups yet.")
        sys.exit(1)
    saved = restore(Path(sys.argv[1]))
    print(f"Restored. The previous data was saved to {saved}. Now restart the service.")
