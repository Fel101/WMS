import os
import shutil
import time
from datetime import datetime
from apscheduler.schedulers.background import BackgroundScheduler
import sqlite3
import tempfile


def get_backup_dir(db_path, backup_dir="backups"):
    if os.path.isabs(backup_dir):
        return backup_dir
    return os.path.join(os.path.dirname(os.path.abspath(db_path)), backup_dir)

def backup_sqlite_db(db_path, backup_dir="backups"):
    """Creates a timestamped copy of the SQLite database."""
    if not os.path.exists(db_path):
        print(f"Backup failed: Database not found at {db_path}")
        return

    backup_dir = get_backup_dir(db_path, backup_dir)
    if not os.path.exists(backup_dir):
        os.makedirs(backup_dir)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = os.path.basename(db_path)
    backup_file = os.path.join(backup_dir, f"{filename}.{timestamp}.bak")

    try:
        shutil.copy2(db_path, backup_file)
        print(f"Database backed up successfully to {backup_file}")

        # Cleanup old backups (keep last 7)
        backups = sorted([os.path.join(backup_dir, f) for f in os.listdir(backup_dir) if f.startswith(filename) and f.endswith(".bak")])
        if len(backups) > 7:
            for old_backup in backups[:-7]:
                os.remove(old_backup)
                print(f"Deleted old backup: {old_backup}")

    except Exception as e:
        print(f"Error backing up database: {e}")


def list_sqlite_backups(db_path, backup_dir="backups"):
    backup_dir = get_backup_dir(db_path, backup_dir)
    filename = os.path.basename(db_path)
    if not os.path.isdir(backup_dir):
        return []
    backups = []
    for entry in os.listdir(backup_dir):
        path = os.path.join(backup_dir, entry)
        if not os.path.isfile(path) or not entry.startswith(filename) or not entry.endswith(".bak"):
            continue
        stat = os.stat(path)
        backups.append({
            "filename": entry,
            "path": path,
            "size_bytes": stat.st_size,
            "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        })
    return sorted(backups, key=lambda item: item["modified_at"], reverse=True)


def get_backup_status(db_path, backup_dir="backups", max_age_hours=24):
    backups = list_sqlite_backups(db_path, backup_dir)
    if not backups:
        return {
            "ok": False,
            "latest": None,
            "age_hours": None,
            "max_age_hours": max_age_hours,
            "message": "No backups found",
        }

    latest = backups[0]
    try:
        modified = datetime.fromisoformat(latest["modified_at"])
        age_hours = round((datetime.now() - modified).total_seconds() / 3600, 2)
    except Exception:
        age_hours = None

    ok = age_hours is not None and age_hours <= max_age_hours
    return {
        "ok": ok,
        "latest": latest,
        "age_hours": age_hours,
        "max_age_hours": max_age_hours,
        "message": "Backup current" if ok else f"Latest backup is older than {max_age_hours} hours",
    }


def resolve_backup_path(db_path, filename, backup_dir="backups"):
    backup_dir = os.path.abspath(get_backup_dir(db_path, backup_dir))
    candidate = os.path.abspath(os.path.join(backup_dir, os.path.basename(filename)))
    if os.path.dirname(candidate) != backup_dir:
        raise ValueError("Invalid backup path")
    if not os.path.isfile(candidate):
        raise FileNotFoundError("Backup file not found")
    return candidate


def validate_sqlite_backup(db_path, filename, backup_dir="backups", migration_callback=None):
    try:
        backup_path = resolve_backup_path(db_path, filename, backup_dir)
    except Exception as e:
        return {"success": False, "error": str(e)}

    temp_dir = tempfile.mkdtemp(prefix="wms_restore_validate_")
    temp_db = os.path.join(temp_dir, "restore_validation.db")
    try:
        shutil.copy2(backup_path, temp_db)
        conn = sqlite3.connect(temp_db)
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            conn.close()
        if integrity != "ok":
            return {"success": False, "error": f"SQLite integrity check failed: {integrity}"}
        applied = migration_callback(temp_db) if migration_callback else []
        return {
            "success": True,
            "temp_db": temp_db,
            "backup_path": backup_path,
            "migrations_applied": applied,
        }
    except Exception as e:
        shutil.rmtree(temp_dir, ignore_errors=True)
        return {"success": False, "error": str(e)}


def restore_sqlite_backup(db_path, filename, backup_dir="backups", migration_callback=None):
    validation = validate_sqlite_backup(db_path, filename, backup_dir, migration_callback)
    if not validation.get("success"):
        return validation

    temp_db = validation["temp_db"]
    safety_backup = None
    try:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safety_backup = f"{db_path}.pre_restore_{timestamp}.bak"
        if os.path.exists(db_path):
            shutil.copy2(db_path, safety_backup)
        source = sqlite3.connect(temp_db)
        target = sqlite3.connect(db_path)
        try:
            source.backup(target)
            target.commit()
        finally:
            source.close()
            target.close()
        return {
            "success": True,
            "restored_from": os.path.basename(validation["backup_path"]),
            "safety_backup": safety_backup,
            "migrations_applied": validation.get("migrations_applied", []),
        }
    except Exception as e:
        return {"success": False, "error": str(e), "safety_backup": safety_backup}
    finally:
        shutil.rmtree(os.path.dirname(temp_db), ignore_errors=True)

def start_backup_scheduler(db_path):
    """Starts the background scheduler for daily backups."""
    scheduler = BackgroundScheduler()
    # Run backup every day at 2:00 AM
    scheduler.add_job(func=backup_sqlite_db, args=[db_path], trigger="cron", hour=2, minute=0)
    scheduler.start()
    print("Background backup scheduler started. Backups will run at 2:00 AM daily.")
    return scheduler
