from flask import jsonify
from flask_login import login_required
import json

from backup_service import get_backup_status, list_sqlite_backups, restore_sqlite_backup, validate_sqlite_backup


def _backup_activity(db, limit=5):
    rows = db.execute(
        """
        SELECT action, entity_id, actor_username, after_json, created_at
        FROM audit_logs
        WHERE entity_type = 'backup'
          AND action IN (
              'database.backup_validated',
              'database.backup_validation_failed',
              'database.restore_completed',
              'database.restore_failed'
          )
        ORDER BY created_at DESC, id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()

    activity = []
    for row in rows:
        details = {}
        try:
            details = json.loads(row['after_json']) if row['after_json'] else {}
        except (TypeError, json.JSONDecodeError):
            details = {}
        activity.append({
            'action': row['action'],
            'filename': row['entity_id'],
            'actor_username': row['actor_username'] or 'System',
            'created_at': row['created_at'],
            'success': bool(details.get('success')),
            'error': details.get('error'),
            'migrations_applied': details.get('migrations_applied') or [],
            'safety_backup': details.get('safety_backup'),
            'restored_from': details.get('restored_from'),
        })
    return activity


def register_backup_routes(app, get_db, require_roles, audit_log, run_migrations):
    @app.route('/api/backups')
    @login_required
    def api_backups():
        denied = require_roles('admin', 'manager')
        if denied:
            return denied
        db = get_db()
        activity = _backup_activity(db)
        db.close()
        return jsonify({
            'success': True,
            'backups': list_sqlite_backups(app.config['DATABASE']),
            'status': get_backup_status(app.config['DATABASE']),
            'activity': activity
        })

    @app.route('/api/backup-status')
    @login_required
    def api_backup_status():
        denied = require_roles('admin', 'manager')
        if denied:
            return denied
        status = get_backup_status(app.config['DATABASE'])
        db = get_db()
        status['activity'] = _backup_activity(db, limit=3)
        db.close()
        return jsonify(status)

    @app.route('/api/backups/<path:filename>/validate', methods=['POST'])
    @login_required
    def api_validate_backup(filename):
        denied = require_roles('admin', 'manager')
        if denied:
            return denied
        result = validate_sqlite_backup(
            app.config['DATABASE'],
            filename,
            migration_callback=run_migrations,
        )
        db = get_db()
        audit_log(
            db,
            'database.backup_validated' if result.get('success') else 'database.backup_validation_failed',
            'backup',
            filename,
            after={k: v for k, v in result.items() if k != 'temp_db'}
        )
        db.commit()
        db.close()
        status = 200 if result.get('success') else 400
        return jsonify(result), status

    @app.route('/api/backups/<path:filename>/restore', methods=['POST'])
    @login_required
    def api_restore_backup(filename):
        denied = require_roles('admin', 'manager')
        if denied:
            return denied
        db = get_db()
        audit_log(db, 'database.restore_requested', 'backup', filename, before={'database': app.config['DATABASE']})
        db.commit()
        db.close()

        result = restore_sqlite_backup(
            app.config['DATABASE'],
            filename,
            migration_callback=run_migrations,
        )
        status = 200 if result.get('success') else 400
        if result.get('success'):
            restored_db = get_db()
            audit_log(restored_db, 'database.restore_completed', 'backup', filename, after=result)
            restored_db.commit()
            restored_db.close()
        else:
            failed_db = get_db()
            audit_log(failed_db, 'database.restore_failed', 'backup', filename, after=result)
            failed_db.commit()
            failed_db.close()
        return jsonify(result), status
