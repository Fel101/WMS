"""
Warehouse Management System
Flask backend with SQLite database.
Run: python app.py  →  http://localhost:5000
"""

import secrets
import sqlite3
from pathlib import Path
import os
import json
import uuid
from io import BytesIO
from datetime import datetime, date, timedelta
import click
from flask import Flask, render_template, request, redirect, url_for, jsonify, send_from_directory, flash, session
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from flask_wtf.csrf import CSRFProtect, CSRFError
from werkzeug.security import generate_password_hash
from werkzeug.utils import secure_filename
from PIL import Image, UnidentifiedImageError
from auth_service import authenticate_user
from inventory_service import InventoryService
from scanning_service import handle_scan_result
from shipment_service import ShipmentService, allocate_bulk_shipment_items
from load_diagram_service import DiagramValidationError, LoadDiagramService
from employee_service import EmployeeService
from crew_service import CrewService
from travel_service import TravelService
from backup_routes import register_backup_routes
from backup_service import get_backup_status, start_backup_scheduler
from migration_runner import run_migrations
from compliance_document_service import (
    generate_bridge_formula_calculation,
    generate_dot_compliance_certificate,
    get_compliance_documents,
)
from predictive_load_balancer import get_compliance_history, run_load_simulation

app = Flask(__name__)
_secret_key_from_env = os.environ.get('SECRET_KEY')
app.config['SECRET_KEY'] = _secret_key_from_env or secrets.token_hex(32)
app.config['WTF_CSRF_ENABLED'] = True
app.config['WTF_CSRF_TIME_LIMIT'] = 3600  # CSRF token valid for 1 hour
app.config['MAX_CONTENT_LENGTH'] = int(os.environ.get('WMS_MAX_UPLOAD_BYTES', 16 * 1024 * 1024))
app.config['SERPAPI_API_KEY'] = os.environ.get('SERPAPI_API_KEY', '')

def is_valid_image(data):
    try:
        with Image.open(BytesIO(data)) as image:
            image.verify()
        return True
    except (UnidentifiedImageError, OSError, ValueError):
        return False

# Initialize Flask-Login
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Please log in to access this page.'

# Initialize CSRF protection
csrf = CSRFProtect(app)


@app.after_request
def add_security_headers(response):
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    if request.path.startswith('/api/'):
        response.headers.setdefault('Cache-Control', 'no-store')
    return response


@app.errorhandler(CSRFError)
def csrf_error(e):
    """Handle CSRF validation errors with a friendly message."""
    # For AJAX requests, return JSON error
    if request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'error': 'Security check failed. Please refresh the page and try again.', 'csrf_error': True}), 400
    # For form submissions, show flash message
    flash('Security check failed. Please refresh the page and try again.', 'danger')
    return redirect(request.referrer or url_for('index'))

class User(UserMixin):
    """Flask-Login user model wrapper."""
    def __init__(self, id, username, role, full_name, account_id=None, employee_id=None):
        self.id = id
        self.username = username
        self.role = role
        self.full_name = full_name
        self.account_id = account_id
        self.employee_id = employee_id

@login_manager.user_loader
def load_user(user_id):
    db = get_db()

    if isinstance(user_id, str) and user_id.startswith('user:'):
        raw_user_id = user_id.split(':', 1)[1]
        if not raw_user_id.isdigit():
            return None
        user = db.execute("SELECT * FROM users WHERE id = ?", (int(raw_user_id),)).fetchone()
        if user:
            user_dict = dict(user)
            return User(f"user:{user_dict['id']}", user_dict['username'], user_dict.get('role', 'worker'), user_dict.get('full_name', ''), account_id=user_dict['id'])
        return None

    if isinstance(user_id, str) and user_id.startswith('employee:'):
        raw_employee_id = user_id.split(':', 1)[1]
        if not raw_employee_id.isdigit():
            return None
        acc = db.execute(
            "SELECT ea.*, e.first_name, e.last_name FROM employee_accounts ea JOIN employees e ON ea.employee_id = e.id WHERE ea.employee_id = ?",
            (int(raw_employee_id),)
        ).fetchone()
        if acc:
            full_name = f"{acc['first_name']} {acc['last_name']}"
            return User(f"employee:{acc['employee_id']}", acc['username'], 'worker', full_name, employee_id=acc['employee_id'])
        return None

    # Backward compatibility for sessions created before IDs were namespaced.
    if isinstance(user_id, str) and not user_id.isdigit():
        return None

    # First try admin/manager accounts (users table)
    user = db.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
    if user:
        user_dict = dict(user)
        return User(f"user:{user_dict['id']}", user_dict['username'], user_dict.get('role', 'worker'), user_dict.get('full_name', ''), account_id=user_dict['id'])

    # Then try worker accounts (employee_accounts)
    acc = db.execute(
        "SELECT ea.*, e.first_name, e.last_name FROM employee_accounts ea JOIN employees e ON ea.employee_id = e.id WHERE ea.employee_id = ?",
        (int(user_id),)
    ).fetchone()

    if acc:
        full_name = f"{acc['first_name']} {acc['last_name']}"
        return User(f"employee:{acc['employee_id']}", acc['username'], 'worker', full_name, employee_id=acc['employee_id'])

    return None

@login_manager.unauthorized_handler
def unauthorized():
    flash('Please log in to access this page.', 'warning')
    return redirect(url_for('login'))


def require_roles(*roles):
    if current_user.role not in roles:
        if request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return jsonify({'error': 'Access denied'}), 403
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    return None

@app.context_processor
def inject_user():
    if current_user.is_authenticated:
        return dict(current_user=current_user)
    return dict(current_user=None)

app.config['DATABASE'] = os.environ.get('DATABASE_PATH', os.path.join(os.path.dirname(__file__), 'data', 'wms.db'))


def get_db():
    conn = sqlite3.connect(app.config['DATABASE'])
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@app.route('/healthz')
def healthz():
    try:
        db = get_db()
        db.execute('SELECT 1')
        db.close()
        return jsonify({'status': 'ok', 'database': 'ok'}), 200
    except Exception as e:
        return jsonify({'status': 'error', 'database': 'error', 'error': str(e)}), 500


def row_to_dict(row):
    return dict(row) if row else None


def audit_log(db, action, entity_type=None, entity_id=None, before=None, after=None):
    actor_id = str(current_user.id) if current_user and current_user.is_authenticated else None
    actor_username = current_user.username if current_user and current_user.is_authenticated else None
    actor_role = current_user.role if current_user and current_user.is_authenticated else None
    db.execute('''
        INSERT INTO audit_logs
        (actor_id, actor_username, actor_role, action, entity_type, entity_id,
         before_json, after_json, ip_address, user_agent)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        actor_id,
        actor_username,
        actor_role,
        action,
        entity_type,
        str(entity_id) if entity_id is not None else None,
        json.dumps(before, default=str) if before is not None else None,
        json.dumps(after, default=str) if after is not None else None,
        request.headers.get('X-Forwarded-For', request.remote_addr),
        request.headers.get('User-Agent')
    ))


def scan_audit_payload(scan_value, result):
    result = result or {}
    data = result.get('data') if isinstance(result.get('data'), dict) else {}
    entity_id = None
    if result.get('type') == 'bol_matched':
        entity_id = data.get('id') or result.get('bol')
    elif result.get('type') in {'sku_matched', 'partial_sku_match'}:
        entity_id = data.get('sku')
    else:
        entity_id = scan_value[:80]

    return entity_id, {
        'scan_value': scan_value,
        'success': bool(result.get('success')),
        'result_type': result.get('type'),
        'matched_entity_type': (
            'shipment' if result.get('type') == 'bol_matched'
            else 'inventory' if result.get('type') in {'sku_matched', 'partial_sku_match'}
            else None
        ),
        'matched_entity_id': entity_id,
        'message': result.get('message'),
    }


def record_scan_audit(db, scan_value, result):
    entity_id, after = scan_audit_payload(scan_value, result)
    shipment_id = after['matched_entity_id'] if after['matched_entity_type'] == 'shipment' else None
    if shipment_id:
        receiving_log = db.execute(
            "SELECT id FROM receiving_logs WHERE shipment_id = ? ORDER BY received_date DESC, id DESC LIMIT 1",
            (shipment_id,),
        ).fetchone()
        if receiving_log:
            after['receiving_log_id'] = receiving_log['id']
    audit_log(db, 'scan.lookup', 'scan', entity_id, after=after)


def parse_shipment_timeline(rows):
    timeline = []
    for row in rows:
        before = {}
        after = {}
        try:
            before = json.loads(row['before_json']) if row['before_json'] else {}
        except (TypeError, json.JSONDecodeError):
            before = {}
        try:
            after = json.loads(row['after_json']) if row['after_json'] else {}
        except (TypeError, json.JSONDecodeError):
            after = {}

        timeline.append({
            'action': row['action'],
            'actor_username': row['actor_username'] or 'System',
            'actor_role': row['actor_role'],
            'created_at': row['created_at'],
            'from_status': before.get('status'),
            'to_status': after.get('status'),
            'override_reason': after.get('override_reason') or after.get('reason'),
            'inventory_event_applied': after.get('inventory_event_applied'),
        })
    return timeline


def init_db():
    """Create the runtime database and apply pending schema migrations."""
    database = app.config['DATABASE']
    Path(database).parent.mkdir(parents=True, exist_ok=True)
    run_migrations(database)


@app.cli.command('create-admin')
@click.argument('username')
@click.password_option(confirmation_prompt=True)
def create_admin(username, password):
    """Create an administrator for this database."""
    username = username.strip()
    if not username:
        raise click.ClickException('Enter a username.')
    if len(password) < 12:
        raise click.ClickException('Use a password with at least 12 characters.')

    init_db()
    db = get_db()
    try:
        with db:
            db.execute(
                'INSERT INTO users (username, password, role) VALUES (?, ?, ?)',
                (username, generate_password_hash(password), 'admin'),
            )
    except sqlite3.IntegrityError as exc:
        raise click.ClickException('That username already exists.') from exc
    finally:
        db.close()
    click.echo(f'Created administrator {username}.')


@app.cli.command('add-item')
@click.argument('sku')
@click.argument('name')
@click.option('--weight', required=True, type=click.FloatRange(min=0, min_open=True), help='Unit weight in pounds.')
@click.option('--stock', default=0, type=click.IntRange(min=0), help='Initial quantity on hand.')
@click.option('--category', default='general', show_default=True)
def add_item(sku, name, weight, stock, category):
    """Add an inventory SKU to the local catalog."""
    sku, name, category = sku.strip().upper(), name.strip(), category.strip().lower()
    if not sku or not name or not category:
        raise click.ClickException('SKU, name and category are required.')

    init_db()
    db = get_db()
    try:
        with db:
            db.execute(
                '''INSERT INTO inventory (sku, name, category, unit_weight_lbs, quantity_in_stock)
                   VALUES (?, ?, ?, ?, ?)''',
                (sku, name, category, weight, stock),
            )
    except sqlite3.IntegrityError as exc:
        raise click.ClickException('That SKU already exists.') from exc
    finally:
        db.close()
    click.echo(f'Added {sku}.')


@app.cli.command('seed-demo')
def seed_demo():
    """Add fictional sample inventory to try the shipment workflow."""
    init_db()
    db = get_db()
    try:
        with db:
            db.executemany(
                '''INSERT OR IGNORE INTO inventory
                   (sku, name, category, unit_weight_lbs, quantity_in_stock, reorder_level)
                   VALUES (?, ?, ?, ?, ?, ?)''',
                [
                    ('DEMO-PALLET', 'Boxed Parts Pallet', 'pallet', 240, 40, 5),
                    ('DEMO-CRATE', 'Machined Parts Crate', 'crate', 360, 24, 5),
                ],
            )
    finally:
        db.close()
    click.echo('Sample inventory is ready.')


# ============================================================
# Auth Routes
# ============================================================

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        db = get_db()
        auth_result = authenticate_user(db, username, password)
        if auth_result:
            login_user(User(
                auth_result['id'],
                auth_result['username'],
                auth_result['role'],
                auth_result['full_name'],
                account_id=auth_result.get('account_id'),
                employee_id=auth_result.get('employee_id')
            ))
            session['employee_id'] = auth_result.get('employee_id')
            return redirect(url_for(auth_result['redirect_endpoint']))

        flash('Invalid username or password.', 'danger')

    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('index'))

# ============================================================
# Routes
# ============================================================

@app.route('/')
@login_required
def index():
    db = get_db()
    inventory = db.execute('''
        SELECT i.*,
               COALESCE(SUM(si.quantity), 0) as quantity_shipped_out,
               (i.quantity_in_stock - COALESCE(SUM(si.quantity), 0)) as available
        FROM inventory i
        LEFT JOIN shipment_items si ON si.sku = i.sku AND si.shipment_id IN
            (SELECT id FROM shipments WHERE status NOT IN ('returned', 'cancelled'))
        GROUP BY i.id
        ORDER BY i.category, i.name
    ''').fetchall()

    # Active shipments
    active_shipments = db.execute('''
        SELECT * FROM shipments WHERE status != 'returned' AND status != 'cancelled'
        ORDER BY created_at DESC LIMIT 20
    ''').fetchall()

    # Low stock items
    low_stock = db.execute('''
        SELECT * FROM inventory
        WHERE quantity_in_stock <= reorder_level AND active = 1
        ORDER BY quantity_in_stock ASC
    ''').fetchall()

    dashboard_alerts = InventoryService(db, app.config['DATABASE']).dashboard_alerts()

    # --- Phase 6: Travel Budget Data (admin/manager only) ---
    travel_budget_data = None
    if current_user.role in ('admin', 'manager'):
        # Upcoming events with total estimated travel cost
        upcoming_events = db.execute('''
            SELECT DISTINCT tb.route_code,
                   COALESCE(SUM(tb.cost), 0) as total_cost,
                   COUNT(DISTINCT tb.employee_id) as emp_count,
                   MIN(tb.departure_date) as earliest_departure
            FROM travel_bookings tb
            WHERE tb.status IN ('booked', 'quoted') AND tb.departure_date >= date('now')
            GROUP BY tb.route_code
            ORDER BY earliest_departure ASC
        ''').fetchall()

        # Budget alerts that are over or near budget
        budget_alerts = db.execute(
            "SELECT * FROM budget_alerts WHERE budget_threshold > 0"
        ).fetchall()
        alert_warnings = []
        for ba in budget_alerts:
            route_total = db.execute(
                "SELECT COALESCE(SUM(cost), 0) FROM travel_bookings WHERE route_code = ?",
                (ba['route_code'],)
            ).fetchone()[0]
            pct = round(route_total / ba['budget_threshold'] * 100, 1) if ba['budget_threshold'] > 0 else 0
            over = route_total > ba['budget_threshold']
            near = not over and pct >= 80
            if over or near:
                alert_warnings.append({
                    'route_code': ba['route_code'],
                    'threshold': ba['budget_threshold'],
                    'actual': round(route_total, 2),
                    'pct': pct,
                    'over_budget': over,
                    'alert_level': ba['alert_level']
                })

        travel_budget_data = {
            'upcoming_events': upcoming_events,
            'total_upcoming_cost': sum(e['total_cost'] for e in upcoming_events) if upcoming_events else 0,
            'alert_warnings': alert_warnings
        }

    return render_template('index.html',
                         inventory=inventory,
                         active_shipments=active_shipments,
                         low_stock=low_stock,
                         dashboard_alerts=dashboard_alerts,
                         travel_budget_data=travel_budget_data)


@app.route('/compliance')
@login_required
def compliance_dashboard():
    denied = require_roles('admin', 'manager')
    if denied:
        return denied

    db = get_db()
    requested_diagram_id = request.args.get('diagram_id', type=int)
    diagrams = db.execute('''
        SELECT ld.id, ld.name, ld.shipment_id, ld.created_at,
               s.bol_number, s.route_code
        FROM load_diagrams ld
        JOIN shipments s ON s.id = ld.shipment_id
        ORDER BY ld.created_at DESC, ld.id DESC
    ''').fetchall()
    selected_diagram = None
    if requested_diagram_id is not None:
        selected_diagram = next(
            (diagram for diagram in diagrams if diagram['id'] == requested_diagram_id),
            None,
        )
        if selected_diagram is None:
            db.close()
            return 'Load diagram not found', 404
    elif diagrams:
        selected_diagram = diagrams[0]

    compliance_documents = db.execute('''
        SELECT * FROM compliance_documents
        ORDER BY generated_date DESC, id DESC LIMIT 20
    ''').fetchall()
    compliance_history = db.execute('''
        SELECT * FROM compliance_history
        ORDER BY created_at DESC, id DESC LIMIT 20
    ''').fetchall()
    regulatory_updates = db.execute('''
        SELECT title AS regulation_type, summary AS new_rule_description,
               effective_date, last_updated
        FROM regulatory_updates
        ORDER BY last_updated DESC, id DESC LIMIT 10
    ''').fetchall()
    current_score = None
    if selected_diagram and selected_diagram['bol_number']:
        score_row = db.execute('''
            SELECT new_compliance_score FROM compliance_history
            WHERE bol_number = ? ORDER BY created_at DESC, id DESC LIMIT 1
        ''', (selected_diagram['bol_number'],)).fetchone()
        if score_row:
            current_score = bool(score_row['new_compliance_score'])
    db.close()

    weight_data = {}
    if selected_diagram and selected_diagram['bol_number']:
        calculation = generate_bridge_formula_calculation(
            selected_diagram['bol_number'], app.config['DATABASE']
        )
        if not calculation.get('error'):
            weight_data = calculation

    return render_template(
        'compliance_dashboard.html',
        diagrams=diagrams,
        diagram_id=selected_diagram['id'] if selected_diagram else None,
        selected_diagram=selected_diagram,
        vehicle_type='standard',
        current_compliance_score=current_score,
        compliance_documents=compliance_documents,
        compliance_history=compliance_history,
        regulatory_updates=regulatory_updates,
        simulation_results=None,
        simulate_button_shown=bool(selected_diagram),
        total_payload_lbs=weight_data.get('total_payload_lbs', 0),
        kingpin_weight_lbs=weight_data.get('kingpin_drive_group', 0),
        tandem_weight_lbs=weight_data.get('axle_group_20k_max', 0),
    )


@app.route('/api/predictive-simulation/<int:diagram_id>', methods=['POST'])
@login_required
def api_predictive_simulation(diagram_id):
    denied = require_roles('admin', 'manager')
    if denied:
        return denied
    result = run_load_simulation(
        diagram_id,
        app.config['DATABASE'],
        request.form.get('vehicle_type', 'standard'),
    )
    if result.get('error'):
        status = 404 if 'not found' in result['error'].lower() else 400
        return jsonify(result), status
    return jsonify(result)


@app.route('/api/compliance/generate-all', methods=['POST'])
@login_required
def api_generate_all_compliance_certificates():
    denied = require_roles('admin', 'manager')
    if denied:
        return denied

    db = get_db()
    rows = db.execute('''
        SELECT DISTINCT s.bol_number
        FROM shipments s
        JOIN load_diagrams ld ON ld.shipment_id = s.id
        WHERE s.bol_number IS NOT NULL AND trim(s.bol_number) != ''
          AND NOT EXISTS (
              SELECT 1 FROM compliance_documents cd
              WHERE cd.bol_number = s.bol_number AND cd.doc_type = 'DOT_CERTIFICATE'
          )
        ORDER BY s.bol_number
    ''').fetchall()
    db.close()

    generated = []
    failures = []
    for row in rows:
        result = generate_dot_compliance_certificate(
            row['bol_number'], app.config['DATABASE']
        )
        if result.get('error'):
            failures.append({'bol_number': row['bol_number'], 'error': result['error']})
        else:
            generated.append(row['bol_number'])

    audit_db = get_db()
    audit_log(
        audit_db,
        'compliance.certificates_generate_all',
        'compliance_document',
        after={'generated': generated, 'failures': failures},
    )
    audit_db.commit()
    audit_db.close()
    status = 200 if not failures else 207
    return jsonify({
        'success': not failures,
        'generated_count': len(generated),
        'generated_bol_numbers': generated,
        'failures': failures,
    }), status


@app.route('/api/compliance/documents/<path:bol_number>')
@login_required
def api_compliance_documents(bol_number):
    denied = require_roles('admin', 'manager')
    if denied:
        return denied
    return jsonify(get_compliance_documents(bol_number.strip(), app.config['DATABASE']))


@app.route('/api/compliance/history/<path:bol_number>')
@login_required
def api_compliance_history(bol_number):
    denied = require_roles('admin', 'manager')
    if denied:
        return denied
    return jsonify(get_compliance_history(bol_number.strip(), app.config['DATABASE']))


@app.route('/shipments')
@login_required
def shipments_list():
    db = get_db()
    status_filter = request.args.get('status', '')

    params = []
    query = 'SELECT * FROM shipments'
    if status_filter:
        query += " WHERE status = ?"
        params.append(status_filter)
    query += " ORDER BY created_at DESC"

    shipments = db.execute(query, params).fetchall()
    return render_template('shipments.html', shipments=shipments, current_status=status_filter)


@app.route('/receiving_logs')
@login_required
def receiving_logs():
    db = get_db()

    # Get all receiving logs with shipment info, filter by wear level if specified
    status_filter = request.args.get('status', '')

    query = '''SELECT rl.*, s.route_code, s.bol_number, s.shipper_name,
                      s.consignee_name, s.delivery_date, s.status as shipment_status
               FROM receiving_logs rl
               JOIN shipments s ON rl.shipment_id = s.id'''

    params = []
    if status_filter:
        query += " WHERE rl.wear_level = ?"
        params.append(status_filter)

    query += " ORDER BY rl.received_date DESC"

    logs = db.execute(query, params).fetchall()

    return render_template('receiving_logs.html',
                         logs=logs, current_status=status_filter)


@app.route('/scan')
@login_required
def scan_page():
    scan_value = request.args.get('search_term') or request.args.get('scan') or ''
    result = handle_scan_result(scan_value, app.config['DATABASE']) if scan_value else None
    if scan_value:
        db = get_db()
        record_scan_audit(db, scan_value, result)
        db.commit()
        db.close()
    return render_template('scanning_input.html', result=result, scan_value=scan_value)


@app.route('/api/scanning/result', methods=['POST'])
@login_required
def api_scanning_result():
    payload = request.get_json(silent=True) or {}
    scan_value = payload.get('scan_value') or payload.get('value') or ''
    if not scan_value:
        return jsonify({'error': 'No scan value provided'}), 400
    result = handle_scan_result(scan_value, app.config['DATABASE'])
    db = get_db()
    record_scan_audit(db, scan_value, result)
    db.commit()
    db.close()
    return jsonify(result)


@app.route('/shipment/<int:shipment_id>')
@login_required
def shipment_detail(shipment_id):
    db = get_db()
    shipment = db.execute('SELECT * FROM shipments WHERE id = ?', (shipment_id,)).fetchone()

    if not shipment:
        return 'Shipment not found', 404

    items = db.execute('''
        SELECT si.*, i.name as master_name
        FROM shipment_items si
        LEFT JOIN inventory i ON si.sku = i.sku
        WHERE si.shipment_id = ?
        ORDER BY si.id
    ''', (shipment_id,)).fetchall()

    diagrams = LoadDiagramService(db).list_diagrams(shipment_id)
    logs = db.execute('SELECT * FROM receiving_logs WHERE shipment_id = ? ORDER BY received_date DESC', (shipment_id,)).fetchall()
    timeline_rows = db.execute('''
        SELECT action, actor_username, actor_role, before_json, after_json, created_at
        FROM audit_logs
        WHERE entity_type = 'shipment'
          AND entity_id = ?
          AND action IN ('shipment.status_update', 'shipment.pickup_compliance_override')
        ORDER BY created_at DESC, id DESC
        LIMIT 25
    ''', (str(shipment_id),)).fetchall()
    status_timeline = parse_shipment_timeline(timeline_rows)

    return render_template('shipment_detail.html',
                         shipment=shipment, items=items, diagrams=diagrams, logs=logs,
                         status_timeline=status_timeline)



@app.route('/bulk-shipment', methods=['GET', 'POST'])
@login_required
def bulk_shipment():
    denied = require_roles('admin', 'manager')
    if denied:
        return denied
    db = get_db()

    if request.method == 'POST':
        base_route = request.form.get('base_route_code', 'BULK')
        num_trucks = int(request.form.get('num_trucks', 1))

        shipper_name = request.form.get('shipper_name', '')
        shipper_address = request.form.get('shipper_address', '')
        shipper_contact = request.form.get('shipper_contact', '')
        consignee_name = request.form.get('consignee_name', '')
        consignee_address = request.form.get('consignee_address', '')
        consignee_contact = request.form.get('consignee_contact', '')

        skus = request.form.getlist('sku[]')
        names = request.form.getlist('item_name[]')
        crates = request.form.getlist('crate_color[]')
        quantities = request.form.getlist('quantity[]')
        weights = request.form.getlist('unit_weight[]')

        # Build master list of items
        master_items = []
        for i in range(len(skus)):
            if skus[i] and quantities[i]:
                master_items.append({
                    'sku': skus[i],
                    'name': names[i] if i < len(names) else skus[i],
                    'crate': crates[i] if i < len(crates) and crates[i] else None,
                    'qty': int(quantities[i]),
                    'weight': float(weights[i]) if i < len(weights) and weights[i] else 0.0
                })

        truck_allocations = allocate_bulk_shipment_items(master_items, num_trucks)
        # Create the shipments
        for t in range(num_trucks):
            route_name = f"{base_route} {t+1}"

            # Calculate totals for this truck
            total_weight = sum(i['qty'] * i['weight'] for i in truck_allocations[t])

            cursor = db.execute('''INSERT INTO shipments
                (route_code, shipper_name, shipper_address, shipper_contact, consignee_name, consignee_address, consignee_contact, total_weight_lbs, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (route_name, shipper_name, shipper_address, shipper_contact, consignee_name, consignee_address, consignee_contact, total_weight, 'draft'))

            shipment_id = cursor.lastrowid

            # Insert items
            for i in truck_allocations[t]:
                db.execute('''INSERT INTO shipment_items
                    (shipment_id, sku, item_name, quantity, unit_weight_lbs, line_total_lbs, crate_color)
                    VALUES (?, ?, ?, ?, ?, ?, ?)''',
                    (shipment_id, i['sku'], i['name'], i['qty'], i['weight'], i['qty'] * i['weight'], i['crate']))

        db.commit()
        return redirect(url_for('shipments_list'))

    inventory = db.execute("SELECT * FROM inventory ORDER BY name").fetchall()
    consignees = db.execute('SELECT DISTINCT consignee_name, consignee_address, consignee_contact FROM shipments WHERE consignee_name IS NOT NULL AND consignee_name != ""').fetchall()
    return render_template('bulk_shipment.html', inventory=inventory, consignees=consignees)

@app.route('/new-shipment', methods=['GET', 'POST'])
@login_required
def new_shipment():
    denied = require_roles('admin', 'manager')
    if denied:
        return denied
    db = get_db()

    if request.method == 'GET':
        inventory_items = db.execute('SELECT * FROM inventory WHERE active = 1 ORDER BY category, name').fetchall()
        consignees = db.execute('SELECT DISTINCT consignee_name, consignee_address, consignee_contact FROM shipments WHERE consignee_name IS NOT NULL AND consignee_name != ""').fetchall()

        # Suggest route codes based on recent shipments for same consignee (Phase 7 integration)
        suggested_routes = []
        if consignees:
            consignee_names = [c['consignee_name'] for c in consignees]
            placeholders = ','.join('?' for _ in consignee_names)
            suggested_routes = db.execute(f'''
                SELECT route_code, COUNT(*) as cnt
                FROM shipments
                WHERE consignee_name IN ({placeholders}) AND route_code IS NOT NULL AND route_code != ''
                GROUP BY route_code ORDER BY cnt DESC LIMIT 5
            ''', consignee_names).fetchall()

        return render_template('new_shipment.html', inventory=inventory_items, consignees=consignees, suggested_routes=suggested_routes)

    shipment_id = ShipmentService(db).create_shipment(request.form)
    return redirect(url_for('shipment_detail', shipment_id=shipment_id))


@app.route('/create-load-diagram/<int:shipment_id>', methods=['GET', 'POST'])
@login_required
def create_load_diagram(shipment_id):
    denied = require_roles('admin', 'manager')
    if denied:
        return denied
    service = LoadDiagramService(get_db())
    if request.method == 'POST':
        try:
            diagram_id = service.save_diagram(shipment_id, request.form)
        except DiagramValidationError as exc:
            return str(exc), 400
        if diagram_id is None:
            return 'Shipment not found', 404
        return redirect(url_for('shipment_detail', shipment_id=shipment_id))

    context = service.get_editor_context(shipment_id)
    if not context:
        return 'Shipment not found', 404
    regenerate_from = request.args.get('regenerate_from', type=int)
    if regenerate_from is not None:
        source = service.get_diagram(regenerate_from)
        if (
            not source or
            source['diagram']['shipment_id'] != shipment_id or
            source['version_status']['is_current']
        ):
            return 'Diagram is not eligible for regeneration', 404
        context['regeneration_source'] = {
            'id': source['diagram']['id'],
            'name': source['diagram']['name'],
        }
    return render_template('load_diagram.html', **context)


@app.route('/diagram/<int:diagram_id>/view')
@login_required
def view_load_diagram(diagram_id):
    result = LoadDiagramService(get_db()).get_diagram(diagram_id)
    if not result:
        return 'Diagram not found', 404
    return render_template('view_diagram.html', **result)

@app.route('/diagram/<int:diagram_id>/regenerate', methods=['POST'])
@login_required
def regenerate_load_diagram(diagram_id):
    denied = require_roles('admin', 'manager')
    if denied:
        return denied
    result = LoadDiagramService(get_db()).get_diagram(diagram_id)
    if not result:
        return 'Diagram not found', 404
    if result['version_status']['is_current']:
        return 'Diagram already uses the current rules', 400
    return redirect(url_for(
        'create_load_diagram',
        shipment_id=result['diagram']['shipment_id'],
        regenerate_from=diagram_id,
    ))

@app.route('/diagram/<int:diagram_id>/delete', methods=['POST'])
@login_required
def delete_diagram(diagram_id):
    denied = require_roles('admin', 'manager')
    if denied:
        return denied
    shipment_id = LoadDiagramService(get_db()).delete_diagram(diagram_id)
    if shipment_id is not None:
        return redirect(url_for('shipment_detail', shipment_id=shipment_id))
    return 'Diagram not found', 404



@app.route('/api/inventory')
@login_required
def api_inventory():
    db = get_db()
    inventory = db.execute('''
        SELECT i.*,
               COALESCE(SUM(si.quantity), 0) as quantity_shipped_out,
               (i.quantity_in_stock - COALESCE(SUM(si.quantity), 0)) as available
        FROM inventory i
        LEFT JOIN shipment_items si ON si.sku = i.sku AND si.shipment_id IN
            (SELECT id FROM shipments WHERE status NOT IN ('returned', 'cancelled'))


        GROUP BY i.id
        ORDER BY i.category, i.name
    ''').fetchall()

    result = []
    for row in inventory:
        d = dict(row)
        d['available'] = d.get('quantity_in_stock', 0) - d.get('quantity_shipped_out', 0)
        result.append(d)

    return jsonify(result)


@app.route('/developer-portal')
@login_required
def developer_portal():
    denied = require_roles('admin', 'manager')
    if denied:
        return denied

    db = get_db()

    # Read documentation files
    docs_path = os.path.join(os.path.dirname(__file__))

    def read_file_safe(filename):
        try:
            with open(os.path.join(docs_path, filename), 'r', encoding='utf-8') as f:
                return f.read()
        except:
            return f"# Error\nCould not load {filename}"

    readme = read_file_safe('README.md')
    usage_guide = read_file_safe('USAGE_GUIDE.md')

    # System Health
    db_size = os.path.getsize(app.config['DATABASE']) / 1024 / 1024
    backup_status = get_backup_status(app.config['DATABASE'])

    # DB Stats
    total_items = db.execute('SELECT COUNT(*) FROM inventory').fetchone()[0]
    total_shipments = db.execute('SELECT COUNT(*) FROM shipments').fetchone()[0]
    active_shipments = db.execute("SELECT COUNT(*) FROM shipments WHERE status != 'returned'").fetchone()[0]

    # Recent Transactions
    recent_txns = db.execute('''
        SELECT it.created_at, it.item_name, it.quantity_change, it.transaction_type
        FROM inventory_transactions it
        ORDER BY it.created_at DESC LIMIT 5
    ''').fetchall()

    return render_template('developer_portal.html',
                         readme=readme,
                         usage_guide=usage_guide,
                         db_size=db_size,
                         total_items=total_items,
                         total_shipments=total_shipments,
                         active_shipments=active_shipments,
                         recent_txns=recent_txns,
                         backup_status=backup_status,
                         current_time=datetime.now().strftime('%Y-%m-%d %H:%M:%S'))


@app.route('/api/transactions')
@login_required
def api_transactions():
    denied = require_roles('admin', 'manager')
    if denied:
        return denied

    db = get_db()
    txns = db.execute('''
        SELECT it.*, s.route_code, s.bol_number
        FROM inventory_transactions it
        LEFT JOIN shipments s ON it.shipment_id = s.id
        ORDER BY it.created_at DESC LIMIT 100
    ''').fetchall()
    return jsonify([dict(t) for t in txns])


@app.route('/api/audit-logs')
@login_required
def api_audit_logs():
    denied = require_roles('admin', 'manager')
    if denied:
        return denied

    filters = []
    params = []

    actor = request.args.get('actor', '').strip()
    if actor:
        filters.append("(actor_username LIKE ? OR actor_id LIKE ?)")
        params.extend([f"%{actor}%", f"%{actor}%"])

    action = request.args.get('action', '').strip()
    if action:
        filters.append("action LIKE ?")
        params.append(f"%{action}%")

    entity_type = request.args.get('entity_type', '').strip()
    if entity_type:
        filters.append("entity_type = ?")
        params.append(entity_type)

    date_from = request.args.get('date_from', '').strip()
    if date_from:
        filters.append("created_at >= ?")
        params.append(f"{date_from} 00:00:00")

    date_to = request.args.get('date_to', '').strip()
    if date_to:
        filters.append("created_at <= ?")
        params.append(f"{date_to} 23:59:59")

    try:
        limit = min(max(int(request.args.get('limit', 100)), 1), 500)
    except ValueError:
        limit = 100

    where_clause = f"WHERE {' AND '.join(filters)}" if filters else ""
    db = get_db()
    rows = db.execute(f'''
        SELECT id, actor_id, actor_username, actor_role, action, entity_type,
               entity_id, before_json, after_json, ip_address, user_agent, created_at
        FROM audit_logs
        {where_clause}
        ORDER BY created_at DESC, id DESC
        LIMIT ?
    ''', (*params, limit)).fetchall()

    return jsonify([dict(row) for row in rows])


@app.route('/api/scanning/activity')
@login_required
def api_scanning_activity():
    denied = require_roles('admin', 'manager')
    if denied:
        return denied

    filters = ["action = 'scan.lookup'"]
    params = []
    actor = request.args.get('actor', '').strip()
    if actor:
        filters.append("(actor_username LIKE ? OR actor_id LIKE ?)")
        params.extend([f"%{actor}%", f"%{actor}%"])
    date_from = request.args.get('date_from', '').strip()
    if date_from:
        filters.append('created_at >= ?')
        params.append(f'{date_from} 00:00:00')
    date_to = request.args.get('date_to', '').strip()
    if date_to:
        filters.append('created_at <= ?')
        params.append(f'{date_to} 23:59:59')
    try:
        limit = min(max(int(request.args.get('limit', 100)), 1), 500)
    except ValueError:
        limit = 100

    rows = get_db().execute(
        f"""
        SELECT actor_username, actor_role, entity_id, after_json, created_at
        FROM audit_logs WHERE {' AND '.join(filters)}
        ORDER BY created_at DESC, id DESC LIMIT ?
        """,
        (*params, limit),
    ).fetchall()
    result_type = request.args.get('result_type', '').strip()
    activity = []
    for row in rows:
        try:
            payload = json.loads(row['after_json']) if row['after_json'] else {}
        except (TypeError, json.JSONDecodeError):
            payload = {}
        if result_type and payload.get('result_type') != result_type:
            continue
        activity.append({
            'created_at': row['created_at'],
            'actor_username': row['actor_username'] or 'System',
            'actor_role': row['actor_role'],
            'scan_value': payload.get('scan_value'),
            'success': bool(payload.get('success')),
            'result_type': payload.get('result_type'),
            'matched_entity_type': payload.get('matched_entity_type'),
            'matched_entity_id': payload.get('matched_entity_id') or row['entity_id'],
            'receiving_log_id': payload.get('receiving_log_id'),
            'message': payload.get('message'),
        })
    return jsonify(activity)


register_backup_routes(app, get_db, require_roles, audit_log, run_migrations)


@app.route('/update-stock/<int:item_id>', methods=['POST'])
@login_required
def update_stock(item_id):
    denied = require_roles('admin', 'manager')
    if denied:
        return denied

    db = get_db()
    qty_change = int(request.form.get('qty_change', 0))
    notes = request.form.get('notes', '').strip() or 'Manual adjustment'

    item = db.execute('SELECT * FROM inventory WHERE id = ?', (item_id,)).fetchone()
    if not item:
        return jsonify({'error': 'Item not found'}), 404

    before = row_to_dict(item)
    new_qty = max(0, item['quantity_in_stock'] + qty_change)
    actual_change = new_qty - item['quantity_in_stock']
    db.execute('UPDATE inventory SET quantity_in_stock = ? WHERE id = ?', (new_qty, item_id))

    txn_type = 'return_in' if qty_change > 0 else 'adjustment'
    db.execute('''INSERT INTO inventory_transactions
        (sku, item_name, quantity_change, transaction_type, notes)
        VALUES (?, ?, ?, ?, ?)''',
        (item['sku'], item['name'], actual_change, txn_type, notes))
    audit_log(
        db,
        'inventory.adjust',
        'inventory',
        item_id,
        before=before,
        after={**before, 'quantity_in_stock': new_qty, 'requested_adjustment': qty_change,
               'adjustment': actual_change, 'notes': notes}
    )

    db.commit()
    return jsonify({'success': True, 'new_quantity': new_qty})


@app.route('/shipment/<int:shipment_id>/status', methods=['POST'])
@login_required
def update_shipment_status(shipment_id):
    denied = require_roles('admin', 'manager')
    if denied:
        return denied

    status = request.form.get('status')
    if not status:
        return jsonify({'error': 'No status provided'}), 400
    override_reason = request.form.get('override_reason', '').strip()
    override_requested = request.form.get('override_compliance') == '1' or bool(override_reason)
    result = ShipmentService(get_db()).update_status(
        shipment_id, status, override_requested, override_reason, audit_log
    )
    if result['status'] == 'not_found':
        return jsonify({'error': 'Shipment not found'}), 404
    if result['status'] == 'invalid_transition':
        return jsonify({
            'error': f"Invalid shipment status transition: {result['current_status']} -> {result['requested_status']}",
            'current_status': result['current_status'],
            'requested_status': result['requested_status'],
        }), 400
    if result['status'] in ('pickup_not_ready', 'override_reason_required'):
        readiness = result['readiness']
        error = (
            'Override reason is required when bypassing pickup compliance checks'
            if result['status'] == 'override_reason_required'
            else 'Shipment is not ready for pickup'
        )
        response = {'error': error, 'issues': readiness['issues'], 'details': readiness['details']}
        if result['status'] == 'pickup_not_ready':
            response['override_available'] = current_user.role in ('admin', 'manager')
        return jsonify(response), 400
    return jsonify({'success': True, 'inventory_event_applied': result['inventory_event_applied']})


@app.route('/shipment/<int:shipment_id>/delete', methods=['POST'])
@login_required
def delete_shipment(shipment_id):
    denied = require_roles('admin', 'manager')
    if denied:
        return denied

    result = ShipmentService(get_db()).delete_shipment(shipment_id, audit_log)
    if result['status'] == 'not_found':
        flash('Shipment not found.', 'warning')
        return redirect(url_for('shipments_list'))
    return redirect(url_for('shipments_list'))



@app.route('/shipment/<int:shipment_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_shipment(shipment_id):
    denied = require_roles('admin', 'manager')
    if denied:
        return denied
    service = ShipmentService(get_db())
    if request.method == 'POST':
        service.update_shipment(shipment_id, request.form)
        return redirect(url_for('shipment_detail', shipment_id=shipment_id))
    shipment = service.get_shipment(shipment_id)
    return render_template('edit_shipment.html', shipment=shipment)


@app.route('/shipment/<int:shipment_id>/receive', methods=['GET', 'POST'])
@login_required
def receive_shipment(shipment_id):
    denied = require_roles('admin', 'manager')
    if denied:
        return denied
    service = ShipmentService(get_db())
    shipment = service.get_shipment(shipment_id)
    if request.method == 'POST':
        result = service.receive_shipment(shipment_id, request.form, current_user.username, audit_log)
        if result['status'] == 'invalid_transition':
            flash(f"Shipment cannot be received from status '{result['current_status']}'.", 'danger')
            return redirect(url_for('shipment_detail', shipment_id=shipment_id))
        return redirect(url_for('shipment_detail', shipment_id=shipment_id))
    items = service.db.execute(
        'SELECT * FROM shipment_items WHERE shipment_id = ?', (shipment_id,)
    ).fetchall()
    return render_template('receive_shipment.html', shipment=shipment, items=items)


@app.route('/api/receiving-photo/<int:log_id>/upload', methods=['POST'])
@login_required
def upload_receiving_photo(log_id):
    """Upload photo evidence for a receiving log entry."""
    denied = require_roles('admin', 'manager')
    if denied:
        return denied

    if 'photo' not in request.files:
        return {'error': 'No file provided'}, 400

    file = request.files['photo']
    if file.filename == '':
        return {'error': 'No file selected'}, 400
    ext = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
    if ext not in {'png', 'jpg', 'jpeg', 'gif', 'webp'}:
        return {'error': 'Unsupported image format'}, 400
    file_bytes = file.read()
    if not is_valid_image(file_bytes):
        return {'error': 'Uploaded file is not a valid image'}, 400
    file.seek(0)

    # Create uploads directory if it doesn't exist
    upload_dir = os.path.join(os.path.dirname(app.config['DATABASE']), 'uploads', 'receiving')
    os.makedirs(upload_dir, exist_ok=True)

    # Save the photo with a unique name
    db = get_db()
    if not db.execute('SELECT 1 FROM receiving_logs WHERE id = ?', (log_id,)).fetchone():
        return {'error': 'Receiving log not found'}, 404
    original_name = secure_filename(file.filename)
    if not original_name:
        return {'error': 'Invalid filename'}, 400
    filename = f"receiving_{log_id}_{os.urandom(8).hex()[:12]}_{original_name}"
    filepath = os.path.join(upload_dir, filename)
    file.save(filepath)

    return {'url': f'/uploads/receiving/{filename}', 'filename': filename}


@app.route('/api/receiving-photo/<int:log_id>/delete', methods=['POST'])
@login_required
def delete_receiving_photo(log_id):
    """Delete a photo from a receiving log entry."""
    denied = require_roles('admin', 'manager')
    if denied:
        return denied

    data = request.json
    filename = data.get('filename')

    if not filename:
        return {'error': 'No filename provided'}, 400

    db = get_db()
    log = db.execute('SELECT * FROM receiving_logs WHERE id = ?', (log_id,)).fetchone()
    if not log:
        return {'error': 'Receiving log not found'}, 404
    current_photos = [p for p in (log['photo_evidence'] or '').split('|') if p]
    if filename not in current_photos:
        return {'error': 'Photo does not belong to this receiving log'}, 404
    upload_dir = os.path.realpath(os.path.join(os.path.dirname(app.config['DATABASE']), 'uploads', 'receiving'))
    filepath = os.path.realpath(os.path.join(upload_dir, filename))
    if os.path.commonpath([upload_dir, filepath]) != upload_dir:
        return {'error': 'Invalid filename'}, 400
    if os.path.isfile(filepath):
        os.remove(filepath)
    photos = [p for p in current_photos if p != filename]
    db.execute('UPDATE receiving_logs SET photo_evidence = ? WHERE id = ?', ('|'.join(photos), log_id))
    db.commit()

    return {'success': True}


@app.route('/uploads/receiving/<filename>')
@login_required
def serve_receiving_photo(filename):
    """Serve uploaded receiving photos."""
    import os

    upload_dir = os.path.join(os.path.dirname(app.config['DATABASE']), 'uploads', 'receiving')
    if not os.path.exists(upload_dir):
        abort(404)

    return send_from_directory(upload_dir, filename)

@app.route('/shipment/<int:shipment_id>/sign', methods=['POST'])
@login_required
def sign_bol(shipment_id):
    denied = require_roles('admin', 'manager')
    if denied:
        return denied
    db = get_db()
    data = request.json
    signature = data.get('signature')

    if not signature:
        return jsonify({'error': 'No signature provided'}), 400

    db.execute('UPDATE shipments SET driver_signature = ? WHERE id = ?', (signature, shipment_id))
    db.commit()

    return jsonify({'success': True})

@app.route('/print-bol/<int:shipment_id>')
@login_required
def print_bol(shipment_id):
    db = get_db()
    shipment = db.execute('SELECT * FROM shipments WHERE id = ?', (shipment_id,)).fetchone()

    if not shipment:
        return 'Shipment not found', 404

    # Remove the quantity > 0 filter to show ALL items
    items = db.execute('''
        SELECT si.*, i.name as master_name
        FROM shipment_items si
        LEFT JOIN inventory i ON si.sku = i.sku
        WHERE si.shipment_id = ?
        ORDER BY si.id
    ''', (shipment_id,)).fetchall()

    return render_template('print_bol.html', shipment=shipment, items=items)



@app.route('/reporting')
@login_required
def reporting():
    db = get_db()

    # --- Shipments per route (all time) ---
    shipments_per_route = db.execute('''
        SELECT route_code, COUNT(*) as total_shipments, SUM(total_weight_lbs) as total_weight
        FROM shipments GROUP BY route_code ORDER BY total_shipments DESC
    ''').fetchall()

    # --- Shipments by status (all time) ---
    shipments_by_status = db.execute('''
        SELECT status, COUNT(*) as cnt FROM shipments GROUP BY status ORDER BY cnt DESC
    ''').fetchall()

    # --- Total inventory stats ---
    total_skus = db.execute("SELECT COUNT(*) FROM inventory WHERE active = 1").fetchone()[0]

    # Calculate shipped quantities from shipment_items (no quantity_shipped_out column exists)
    in_stock_count = db.execute('''
        SELECT COUNT(*) FROM inventory i
        WHERE i.active = 1 AND i.quantity_in_stock > COALESCE(
            (SELECT SUM(si.quantity) FROM shipment_items si WHERE si.sku = i.sku), 0
        )
    ''').fetchone()[0]

    low_stock_count = db.execute("SELECT COUNT(*) FROM inventory WHERE quantity_in_stock <= reorder_level AND active = 1").fetchone()[0]

    # --- Inventory turnover: total items shipped out / current stock (approximate) ---
    # Since inventory_transactions is empty, we use shipment_items as proxy for historical volume
    total_shipped_out = db.execute("SELECT COALESCE(SUM(quantity), 0) FROM shipment_items").fetchone()[0]

    total_current_stock = db.execute('''
        SELECT COALESCE(SUM(i.quantity_in_stock - COALESCE(
            (SELECT SUM(si.quantity) FROM shipment_items si WHERE si.sku = i.sku), 0
        )), 0) FROM inventory i WHERE i.active = 1
    ''').fetchone()[0]

    # --- Top SKUs by volume shipped ---
    top_skus = db.execute('''
        SELECT si.sku, i.name, SUM(si.quantity) as total_qty
        FROM shipment_items si
        LEFT JOIN inventory i ON si.sku = i.sku
        GROUP BY si.sku ORDER BY total_qty DESC LIMIT 10
    ''').fetchall()

    # --- Utilization: location_inventory vs total inventory ---
    locations = db.execute("SELECT DISTINCT location_name FROM location_inventory").fetchall()
    utilization_data = []
    for loc in locations:
        loc_name = loc['location_name'] if isinstance(loc, dict) else loc[0]
        items_at_loc = db.execute(
            "SELECT COUNT(*) FROM location_inventory WHERE location_name = ?", (loc_name,)
        ).fetchone()[0]
        total_items_at_loc = db.execute(
            "SELECT COALESCE(SUM(quantity), 0) FROM location_inventory WHERE location_name = ?", (loc_name,)
        ).fetchone()[0]
        utilization_data.append({
            'location': loc_name,
            'items_count': items_at_loc,
            'total_quantity': total_items_at_loc
        })

    # --- Recent activity (last 15 inventory transactions) ---
    recent_txns = db.execute('''
        SELECT it.*, s.bol_number
        FROM inventory_transactions it
        LEFT JOIN shipments s ON it.shipment_id = s.id
        ORDER BY it.created_at DESC LIMIT 15
    ''').fetchall()

    return render_template('reporting.html',
                         shipments_per_route=shipments_per_route,
                         shipments_by_status=shipments_by_status,
                         total_skus=total_skus,
                         in_stock_count=in_stock_count,
                         low_stock_count=low_stock_count,
                         total_shipped_out=total_shipped_out,
                         total_current_stock=total_current_stock,
                         top_skus=top_skus,
                         utilization_data=utilization_data,
                         recent_txns=recent_txns)


# ============================================================================
# Phase 6 — Reporting & Alerts
# ============================================================================

@app.route('/reports/travel')
@login_required
def report_travel():
    """Travel cost report: spend by route, per-employee totals, airline breakdown."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    db = get_db()

    # Total spend by route/event
    spend_by_route = db.execute('''
        SELECT route_code,
               COUNT(DISTINCT employee_id) as emp_count,
               SUM(COALESCE(cost, 0)) as total_cost,
               SUM(CASE WHEN status = 'booked' THEN COALESCE(cost, 0) ELSE 0 END) as booked_cost,
               SUM(CASE WHEN status = 'quoted' THEN COALESCE(cost, 0) ELSE 0 END) as quoted_cost
        FROM travel_bookings GROUP BY route_code ORDER BY total_cost DESC
    ''').fetchall()

    # Per-employee totals across all events
    spend_by_employee = db.execute('''
        SELECT e.id, e.first_name, e.last_name,
               COUNT(DISTINCT tb.route_code) as event_count,
               SUM(COALESCE(tb.cost, 0)) as total_cost,
               SUM(CASE WHEN tb.status = 'booked' THEN COALESCE(tb.cost, 0) ELSE 0 END) as booked_cost
        FROM employees e
        LEFT JOIN travel_bookings tb ON e.id = tb.employee_id
        GROUP BY e.id ORDER BY total_cost DESC NULLS LAST
    ''').fetchall()

    # Airline breakdown (cheapest first)
    airline_breakdown = db.execute('''
        SELECT COALESCE(airline, 'Unknown') as airline,
               COUNT(*) as trip_count,
               ROUND(AVG(COALESCE(cost, 0)), 2) as avg_cost,
               SUM(COALESCE(cost, 0)) as total_cost
        FROM travel_bookings WHERE cost IS NOT NULL AND cost > 0
        GROUP BY airline ORDER BY avg_cost ASC
    ''').fetchall()

    # All bookings for detailed table
    all_bookings = db.execute('''
        SELECT tb.*, e.first_name, e.last_name
        FROM travel_bookings tb
        JOIN employees e ON tb.employee_id = e.id
        ORDER BY tb.departure_date DESC NULLS FIRST
    ''').fetchall()

    # Budget alerts for routes that have thresholds set
    budget_alerts = db.execute('SELECT * FROM budget_alerts WHERE budget_threshold > 0').fetchall()
    alert_data = []
    for alert in budget_alerts:
        route_total = db.execute(
            "SELECT COALESCE(SUM(cost), 0) FROM travel_bookings WHERE route_code = ?",
            (alert['route_code'],)
        ).fetchone()[0]
        pct = round(route_total / alert['budget_threshold'] * 100, 1) if alert['budget_threshold'] > 0 else 0
        over = route_total > alert['budget_threshold']
        alert_data.append({
            'route_code': alert['route_code'],
            'threshold': alert['budget_threshold'],
            'actual': round(route_total, 2),
            'pct_of_budget': pct,
            'over_budget': over,
            'alert_level': alert['alert_level']
        })

    # CSV export
    csv_format = request.args.get('csv', '')
    if csv_format == '1':
        lines = ['Route Code,Employees,Total Cost,Booked Cost,Quoted Cost']
        for r in spend_by_route:
            lines.append(f"{r['route_code']},{r['emp_count']},{r['total_cost']:.2f},{r['booked_cost']:.2f},{r['quoted_cost']:.2f}")
        resp = '\n'.join(lines) + '\n'
        return Response(resp, mimetype='text/csv', headers={'Content-Disposition': 'attachment;filename=travel_costs.csv'})

    return render_template('report_travel.html',
                         spend_by_route=spend_by_route,
                         spend_by_employee=spend_by_employee,
                         airline_breakdown=airline_breakdown,
                         all_bookings=all_bookings,
                         alert_data=alert_data)


@app.route('/reports/utilization')
@login_required
def report_utilization():
    """Employee utilization: events per employee, assignment gaps, avg cost."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    db = get_db()

    # Date range filters
    start_date = request.args.get('start_date', '')
    end_date = request.args.get('end_date', '')

    date_filter = ''
    params = []
    if start_date and end_date:
        date_filter = " AND ra.assigned_date >= ? AND (ra.end_date <= ? OR ra.end_date IS NULL)"
        params = [start_date, end_date]

    # Events per employee with cost data
    utilization = db.execute(f'''
        SELECT e.id, e.first_name, e.last_name, e.role,
               COUNT(DISTINCT ra.route_code) as event_count,
               ROUND(AVG(COALESCE(
                   (SELECT SUM(tb.cost) FROM travel_bookings tb WHERE tb.employee_id = e.id AND tb.route_code IN (
                       SELECT DISTINCT ra2.route_code FROM route_assignments ra2 {date_filter}
                   ) GROUP BY tb.employee_id), 0)), 2) as avg_cost_per_event,
               SUM(COALESCE(
                   (SELECT SUM(tb.cost) FROM travel_bookings tb WHERE tb.employee_id = e.id AND tb.route_code IN (
                       SELECT DISTINCT ra2.route_code FROM route_assignments ra2 {date_filter}
                   ) GROUP BY tb.employee_id), 0)) as total_travel_cost,
               GROUP_CONCAT(DISTINCT ra.route_code) as assigned_routes
        FROM employees e
        LEFT JOIN route_assignments ra ON e.id = ra.employee_id {date_filter}
        GROUP BY e.id ORDER BY event_count DESC NULLS LAST
    ''', params).fetchall()

    # All known routes for gap analysis
    all_routes = db.execute('''
        SELECT DISTINCT route_code FROM route_assignments
        UNION
        SELECT DISTINCT route_code FROM travel_bookings
        UNION
        SELECT DISTINCT route_code FROM shipments WHERE route_code IS NOT NULL
    ''').fetchall()
    all_route_codes = [r['route_code'] for r in all_routes]

    # Gap analysis: employees not assigned to each route
    gaps = []
    for rc in all_route_codes:
        assigned_ids = db.execute(
            "SELECT employee_id FROM route_assignments WHERE route_code = ?", (rc,)
        ).fetchall()
        assigned_set = set(r['employee_id'] for r in assigned_ids)

        unassigned = []
        for emp in db.execute("SELECT id, first_name, last_name, role FROM employees ORDER BY last_name").fetchall():
            if emp['id'] not in assigned_set:
                # Check if they have ANY assignment (not just this route)
                has_any = db.execute(
                    "SELECT 1 FROM route_assignments WHERE employee_id = ? LIMIT 1",
                    (emp['id'],)
                ).fetchone()
                unassigned.append({
                    'id': emp['id'],
                    'name': f"{emp['first_name']} {emp['last_name']}",
                    'role': emp['role'],
                    'has_any_assignment': bool(has_any)
                })

        if unassigned:
            gaps.append({'route_code': rc, 'unassigned': unassigned})

    return render_template('report_utilization.html',
                         utilization=utilization,
                         all_route_codes=all_route_codes,
                         gaps=gaps,
                         start_date=start_date,
                         end_date=end_date)


@app.route('/reports/route/<code>')
@login_required
def report_route_summary(code):
    """Full route summary: employees, costs, equipment, status."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    db = get_db()

    # Route info from shipments
    shipment = db.execute(
        "SELECT * FROM shipments WHERE route_code = ? ORDER BY created_at DESC LIMIT 1", (code,)
    ).fetchone()

    # All employees assigned to this route
    assignments = db.execute('''
        SELECT ra.*, e.first_name, e.last_name, e.phone, e.email, e.role as emp_role,
               ea.username, ea.status as account_status
        FROM route_assignments ra
        JOIN employees e ON ra.employee_id = e.id
        LEFT JOIN employee_accounts ea ON ea.employee_id = e.id
        WHERE ra.route_code = ?
        ORDER BY e.last_name
    ''', (code,)).fetchall()

    # Travel cost summary for this route
    travel_summary = db.execute('''
        SELECT COUNT(*) as total_bookings,
               SUM(COALESCE(cost, 0)) as total_cost,
               SUM(CASE WHEN status = 'booked' THEN COALESCE(cost, 0) ELSE 0 END) as booked_cost,
               SUM(CASE WHEN status = 'quoted' THEN COALESCE(cost, 0) ELSE 0 END) as quoted_cost,
               COUNT(DISTINCT employee_id) as emp_count
        FROM travel_bookings WHERE route_code = ?
    ''', (code,)).fetchone()

    # Individual bookings for this route
    bookings = db.execute('''
        SELECT tb.*, e.first_name, e.last_name
        FROM travel_bookings tb
        JOIN employees e ON tb.employee_id = e.id
        WHERE tb.route_code = ?
        ORDER BY tb.departure_date DESC NULLS FIRST
    ''', (code,)).fetchall()

    # Shipments for this route
    shipments = db.execute(
        "SELECT * FROM shipments WHERE route_code = ? ORDER BY created_at DESC", (code,)
    ).fetchall()

    # Budget alert for this route
    budget_alert = db.execute(
        "SELECT * FROM budget_alerts WHERE route_code = ?", (code,)
    ).fetchone()

    return render_template('report_route_summary.html',
                         code=code, shipment=shipment, assignments=assignments,
                         travel_summary=travel_summary, bookings=bookings,
                         shipments=shipments, budget_alert=budget_alert)


@app.route('/alert/settings', methods=['GET', 'POST'])
@login_required
def alert_settings():
    """Set/manage budget thresholds per route."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    db = get_db()

    if request.method == 'POST':
        route_code = request.form.get('route_code', '').strip().upper()
        threshold = float(request.form.get('threshold', 0) or 0)
        alert_level = request.form.get('alert_level', 'warning')

        if not route_code:
            flash('Route code is required.', 'danger')
            return redirect(url_for('report_travel'))

        db.execute('''
            INSERT INTO budget_alerts (route_code, budget_threshold, alert_level)
            VALUES (?, ?, ?)
            ON CONFLICT(route_code) DO UPDATE SET
                budget_threshold = excluded.budget_threshold,
                alert_level = excluded.alert_level,
                updated_at = CURRENT_TIMESTAMP
        ''', (route_code, threshold, alert_level))
        db.commit()

        flash(f'Budget alert set for {route_code}: ${threshold:,.2f}', 'success')
        return redirect(url_for('report_travel'))

    # GET: show current alerts
    alerts = db.execute("SELECT * FROM budget_alerts ORDER BY route_code").fetchall()
    all_routes = db.execute('''
        SELECT DISTINCT route_code FROM (
            SELECT route_code FROM route_assignments
            UNION SELECT route_code FROM travel_bookings
            UNION SELECT route_code FROM shipments WHERE route_code IS NOT NULL
        )
    ''').fetchall()

    return render_template('alert_settings.html', alerts=alerts, all_routes=all_routes)


# ============================================================================
# Phase 1 — Employee Directory Routes
# ============================================================================

@app.route('/employees')
@login_required
def employees_list():
    """List all employees with search/filter. Admin/manager only."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    search = request.args.get('search', '').strip()
    role_filter = request.args.get('role', '')
    status_filter = request.args.get('status', '')
    employees = EmployeeService(get_db()).list_employees(search, role_filter, status_filter)

    return render_template('employees.html', employees=employees,
                         search=search, role_filter=role_filter,
                         status_filter=status_filter)


@app.route('/employees/new', methods=['GET', 'POST'])
@login_required
def new_employee():
    """Create employee + auto-create worker account. Admin/manager only."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    if request.method == 'POST':
        result = EmployeeService(get_db()).create_employee(request.form)
        if result['status'] == 'invalid':
            flash('First name and last name are required.', 'danger')
            return render_template('new_employee.html')
        if result['status'] == 'duplicate':
            flash(f"Employee '{result['first_name']} {result['last_name']}' already exists.", 'warning')
            return redirect(url_for('employees_list'))

        first_name = result['first_name']
        last_name = result['last_name']
        username = result['username']
        temp_password = result['temp_password']
        flash(f"Employee '{first_name} {last_name}' created. Username: {username}, Temp password: {temp_password} — copy it now, it will not be shown again. Have them change it on first login.", 'success')
        return redirect(url_for('employees_list'))

    return render_template('new_employee.html')


@app.route('/employee/<int:emp_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_employee(emp_id):
    """Edit employee + account settings. Admin/manager only."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    employee_service = EmployeeService(get_db())
    emp = employee_service.get_employee(emp_id)
    if not emp:
        flash('Employee not found.', 'danger')
        return redirect(url_for('employees_list'))

    account = employee_service.get_account(emp_id)

    if request.method == 'POST':
        result = employee_service.update_employee(emp_id, request.form)
        if result['status'] == 'username_taken':
            flash('Username already taken.', 'warning')
            return render_template('edit_employee.html', emp=emp, account=account)
        if result['status'] == 'invalid':
            flash('First name and last name are required.', 'danger')
            return render_template('edit_employee.html', emp=emp, account=account)
        emp_first = result['first_name']
        emp_last = result['last_name']
        flash(f"Employee '{emp_first} {emp_last}' updated.", 'success')
        return redirect(url_for('employees_list'))

    return render_template('edit_employee.html', emp=emp, account=account)


@app.route('/employee/<int:emp_id>/toggle_status', methods=['POST'])
@login_required
def toggle_employee_status(emp_id):
    """Activate/deactivate employee. Admin/manager only."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    result = EmployeeService(get_db()).toggle_status(emp_id)
    if not result:
        flash('Employee not found.', 'danger')
        return redirect(url_for('employees_list'))

    emp, new_status = result
    flash(f"{emp['first_name']} {emp['last_name']}'s status changed to '{new_status}'.", 'info')
    return redirect(url_for('employees_list'))


@app.route('/api/employees/active')
@login_required
def api_active_employees():
    """JSON endpoint for dropdown selects. Returns active employees."""
    rows = EmployeeService(get_db()).active_employees()
    result = [{'id': r['id'], 'name': f"{r['first_name']} {r['last_name']}", 'role': r['role']} for r in rows]
    return jsonify(result)


# ============================================================================
# Phase 2 — Route Assignments & Worker Accounts Routes
# ============================================================================

@app.route('/routes/assignments')
@login_required
def route_assignments():
    """List all route assignments grouped by route code. Admin/manager only."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    db = get_db()

    # Get unique route codes from shipments (existing routes)
    existing_routes = db.execute(
        "SELECT DISTINCT route_code FROM shipments WHERE route_code IS NOT NULL AND route_code != '' ORDER BY route_code"
    ).fetchall()

    # Get all assignments with employee names
    assignments = db.execute('''
        SELECT ra.*, e.first_name, e.last_name, e.role as emp_role
        FROM route_assignments ra
        JOIN employees e ON ra.employee_id = e.id
        ORDER BY ra.route_code, e.last_name, e.first_name
    ''').fetchall()

    # Group assignments by route code
    routes_dict = {}
    for r in existing_routes:
        rc = r['route_code']
        routes_dict[rc] = {
            'code': rc,
            'assignments': [dict(a) for a in assignments if a['route_code'] == rc],
            'assigned_count': 0
        }

    # Also include routes from assignments that aren't in shipments yet
    all_route_codes = set(r['route_code'] for r in existing_routes)
    for a in assignments:
        if a['route_code'] not in all_route_codes:
            routes_dict[a['route_code']] = {
                'code': a['route_code'],
                'assignments': [],
                'assigned_count': 0
            }

    # Count assigned per route
    for rc, data in routes_dict.items():
        data['assigned_count'] = len(data['assignments'])

    # Get all active employees for the assign modal dropdown
    employees = db.execute(
        "SELECT id, first_name, last_name, role FROM employees WHERE status = 'active' ORDER BY last_name, first_name"
    ).fetchall()

    return render_template('route_assignments.html', routes=routes_dict, employees=employees, today=date.today().isoformat())


@app.route('/route/<code>/assign', methods=['POST'])
@login_required
def assign_to_route(code):
    """Assign employees to a route code. Admin/manager only."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    employee_ids = request.form.getlist('employee_ids')
    role_on_route = request.form.get('role_on_route', 'crew')
    assigned_date = request.form.get('assigned_date', date.today().isoformat())
    end_date = request.form.get('end_date', '').strip() or None
    notes = request.form.get('notes', '').strip() or None

    if not employee_ids:
        flash('Select at least one employee.', 'warning')
        return redirect(url_for('route_assignments'))

    db = get_db()

    # Ensure route exists in shipments table (create placeholder)
    existing = db.execute(
        "SELECT id FROM shipments WHERE route_code = ? LIMIT 1", (code,)
    ).fetchone()
    if not existing:
        db.execute(
            """INSERT INTO shipments (bol_number, route_code, status, created_at)
               VALUES (?, ?, 'draft', ?)""",
            (f"ROUTE-{code.replace(' ', '-')}-001", code, datetime.now().isoformat())
        )

    # Assign each employee
    for eid in employee_ids:
        db.execute(
            """INSERT OR IGNORE INTO route_assignments (employee_id, route_code, assigned_date, end_date, role_on_route, notes)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (int(eid), code, assigned_date, end_date, role_on_route, notes)
        )

    db.commit()

    # Phase 7: Auto-generate travel booking templates (one outbound + one return per employee)
    try:
        for eid in employee_ids:
            emp_id = int(eid)
            # Check if bookings already exist for this employee on this route
            existing_outbound = db.execute(
                "SELECT id FROM travel_bookings WHERE employee_id = ? AND route_code = ? AND trip_type = 'outbound' LIMIT 1",
                (emp_id, code)
            ).fetchone()
            existing_return = db.execute(
                "SELECT id FROM travel_bookings WHERE employee_id = ? AND route_code = ? AND trip_type = 'return' LIMIT 1",
                (emp_id, code)
            ).fetchone()

            if not existing_outbound:
                db.execute('''INSERT INTO travel_bookings
                    (employee_id, route_code, trip_type, status, cost, notes, created_by, created_at)
                    VALUES (?, ?, 'outbound', 'quoted', 0, 'Auto-generated template — enter flight details', ?, CURRENT_TIMESTAMP)''',
                    (emp_id, code, current_user.account_id))
            if not existing_return:
                db.execute('''INSERT INTO travel_bookings
                    (employee_id, route_code, trip_type, status, cost, notes, created_by, created_at)
                    VALUES (?, ?, 'return', 'quoted', 0, 'Auto-generated template — enter flight details', ?, CURRENT_TIMESTAMP)''',
                    (emp_id, code, current_user.account_id))
        db.commit()
    except Exception:
        pass  # Non-critical — don't break assignment if travel template creation fails

    flash(f"Assigned {len(employee_ids)} employee(s) to route '{code}'.", 'success')
    return redirect(url_for('route_assignments'))


@app.route('/route/<code>/unassign', methods=['POST'])
@login_required
def unassign_from_route(code):
    """Remove all assignments for a route code. Admin/manager only."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    db = get_db()
    db.execute("DELETE FROM route_assignments WHERE route_code = ?", (code,))
    db.commit()
    flash(f"Removed all assignments from route '{code}'.", 'info')
    return redirect(url_for('route_assignments'))


@app.route('/employee/<int:emp_id>/account', methods=['GET'])
@login_required
def employee_account(emp_id):
    """View worker account details. Admin/manager only."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    db = get_db()
    employee_service = EmployeeService(db)
    emp = employee_service.get_employee(emp_id)
    if not emp:
        flash('Employee not found.', 'danger')
        return redirect(url_for('employees_list'))

    account = employee_service.get_account(emp_id)

    # Get route assignments for this employee
    routes = db.execute('''
        SELECT ra.*, s.route_code as route
        FROM route_assignments ra
        LEFT JOIN shipments s ON ra.route_code = s.route_code
        ORDER BY ra.assigned_date DESC
    ''').fetchall()

    return render_template('employee_account.html', emp=emp, account=account)


@app.route('/employee/<int:emp_id>/account/update', methods=['POST'])
@login_required
def update_employee_account(emp_id):
    """Update worker account settings. Admin/manager only."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    result = EmployeeService(get_db()).update_account(emp_id, request.form)
    if result['status'] == 'not_found':
        flash('Employee not found.', 'danger')
        return redirect(url_for('employees_list'))
    if result['status'] == 'username_taken':
        flash('Username already taken.', 'warning')
        return redirect(url_for('employee_account', emp_id=emp_id))
    if result['status'] in ('invalid', 'account_not_found'):
        flash('A valid worker account username is required.', 'warning')
        return redirect(url_for('employee_account', emp_id=emp_id))

    emp = result['employee']
    flash(f"Account for '{emp['first_name']} {emp['last_name']}' updated.", 'success')
    return redirect(url_for('employee_account', emp_id=emp_id))


# ============================================================================
# Phase 3 — Travel & Flight Tracking Routes
# ============================================================================

@app.route('/travel/<route_code>')
@login_required
def travel_summary(route_code):
    """Travel summary for a specific route/event. Admin/manager only."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    summary = TravelService(get_db()).route_summary(route_code)
    return render_template('travel_summary.html', route_code=route_code, **summary)


@app.route('/travel/new', methods=['GET', 'POST'])
@login_required
def new_travel_booking():
    """Create a travel booking entry. Admin/manager only."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    travel_service = TravelService(get_db())
    employees = travel_service.active_employees()
    routes_list = travel_service.route_codes()

    if request.method == 'POST':
        route_code = travel_service.create_booking(request.form, current_user.account_id)
        employee_id = request.form.get('employee_id')
        if not route_code:
            flash('Employee and route are required.', 'danger')
            return render_template('new_travel_booking.html', employees=employees, routes=routes_list)

        flash(f"Travel booking created for {employee_id} → {route_code}.", 'success')
        return redirect(url_for('travel_summary', route_code=route_code))

    return render_template('new_travel_booking.html', employees=employees, routes=routes_list)


@app.route('/travel/<int:booking_id>/update', methods=['POST'])
@login_required
def update_travel_booking(booking_id):
    """Edit a travel booking. Admin/manager only."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    db = get_db()
    booking = db.execute("SELECT * FROM travel_bookings WHERE id = ?", (booking_id,)).fetchone()
    if not booking:
        flash('Booking not found.', 'danger')
        return redirect(url_for('index'))

    TravelService(db).update_booking(booking_id, request.form, current_user.account_id)
    flash(f"Booking #{booking_id} updated.", 'success')
    return redirect(url_for('travel_summary', route_code=booking['route_code']))


@app.route('/travel/<int:booking_id>/delete', methods=['POST'])
@login_required
def delete_travel_booking(booking_id):
    """Remove a travel booking. Admin/manager only."""
    if current_user.role not in ('admin', 'manager'):
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))

    booking = TravelService(get_db()).delete_booking(booking_id)
    if not booking:
        flash('Booking not found.', 'danger')
        return redirect(url_for('index'))
    flash(f"Booking #{booking_id} deleted.", 'info')
    return redirect(url_for('travel_summary', route_code=booking['route_code']))


@app.route('/api/travel/summary')
@login_required
def api_travel_summary():
    """JSON summary of travel costs per route. Admin/manager only."""
    if current_user.role not in ('admin', 'manager'):
        return jsonify({'error': 'Access denied'}), 403

    return jsonify(TravelService(get_db()).summary_api(request.args.get('route_code')))


# ============================================================
# Phase 4: Hybrid Flight Search Widget Routes
# ============================================================

@app.route('/api/flights/search', methods=['POST'])
@login_required
def api_flight_search():
    """Search flights via SerpAPI. Manager/admin only."""
    if current_user.role not in ('admin', 'manager'):
        return jsonify({'error': 'Access denied'}), 403

    data = request.get_json() or {}
    origin = (data.get('origin') or '').strip().upper()
    destination = (data.get('destination') or '').strip().upper()
    departure_date = data.get('departure_date', '').strip()
    return_date = (data.get('return_date') or '').strip() or None
    trip_type = data.get('trip_type', 'round-trip')

    if not origin or not destination or not departure_date:
        return jsonify({'error': 'Origin, destination, and departure date are required.'}), 400

    # Validate date format
    try:
        datetime.strptime(departure_date, '%Y-%m-%d')
        if return_date:
            datetime.strptime(return_date, '%Y-%m-%d')
    except ValueError:
        return jsonify({'error': 'Invalid date format. Use YYYY-MM-DD.'}), 400

    # Import and call flight search module
    import flight_search
    result = flight_search.search_flights(origin, destination, departure_date, return_date, trip_type)

    if not result['success']:
        return jsonify({'error': result.get('error', 'Search failed')}), 502

    # Store results in DB with a search_id
    search_id = str(uuid.uuid4())[:12]
    stored_quotes = flight_search.store_quotes(search_id, result['data'])

    response_data = {
        'success': True,
        'search_id': search_id,
        'cached': result.get('cached', False),
        'message': result.get('message', ''),
        'flights': stored_quotes,
    }

    return jsonify(response_data)


@app.route('/flights/quotes/<search_id>')
@login_required
def view_flight_quotes(search_id):
    """View all quotes from a search session. Manager/admin only."""
    if current_user.role not in ('admin', 'manager'):
        return redirect(url_for('index'))

    import flight_search
    quotes = flight_search.get_quotes_by_search_id(search_id)

    travel_service = TravelService(get_db())

    return render_template('flight_quotes.html',
                         search_id=search_id,
                         quotes=quotes,
                         employees=travel_service.active_employees(),
                         routes=travel_service.route_codes())


@app.route('/travel/from-quote/<int:quote_id>', methods=['POST'])
@login_required
def convert_quote_to_booking(quote_id):
    """Convert a flight quote to a travel booking. Manager/admin only."""
    if current_user.role not in ('admin', 'manager'):
        if request.is_json:
            return jsonify({'error': 'Access denied'}), 403
        return redirect(url_for('index'))

    data = request.get_json() or {}
    employee_id = TravelService._positive_int(data.get('employee_id'))
    route_code = (data.get('route_code') or '').strip()
    trip_type = data.get('trip_type', 'outbound')

    if not employee_id or not route_code:
        return jsonify({'error': 'Employee and route are required.'}), 400

    quote = TravelService(get_db()).create_booking_from_quote(
        quote_id, employee_id, route_code, trip_type, current_user.account_id
    )
    if not quote:
        return jsonify({'error': 'Quote not found.'}), 404

    if request.is_json:
        return jsonify({'success': True, 'redirect_url': url_for('travel_summary', route_code=route_code)})

    flash(f"Flight booked: {quote['airline']} → {route_code}", 'success')
    return redirect(url_for('travel_summary', route_code=route_code))


# ============================================================
# Crew-Facing Routes (Phase 5 — Worker Login)
# ============================================================

@app.route('/crew/dashboard')
@login_required
def crew_dashboard():
    """Worker's personal dashboard. Shows upcoming trips, flights, and pending tasks."""
    if current_user.role != 'worker':
        flash('Access denied.', 'warning')
        return redirect(url_for('index'))

    employee_id = session.get('employee_id') or current_user.employee_id
    return render_template('crew_dashboard.html', **CrewService(get_db()).dashboard(employee_id))


@app.route('/crew/flights')
@login_required
def crew_flights():
    """List all travel bookings for this worker."""
    if current_user.role != 'worker':
        flash('Access denied.', 'warning')
        return redirect(url_for('index'))

    employee_id = session.get('employee_id') or current_user.employee_id
    return render_template('crew_flights.html', flights=CrewService(get_db()).flights(employee_id))


@app.route('/crew/material/receive', methods=['POST'])
@login_required
def crew_receive_materials():
    """Mark materials as received. Worker confirms quantities."""
    if current_user.role != 'worker':
        flash('Access denied.', 'warning')
        return redirect(url_for('index'))

    employee_id = session.get('employee_id') or current_user.employee_id
    result = CrewService(get_db()).record_receipt(employee_id, request.form)
    if result['status'] == 'shipment_required':
        flash('Shipment is required.', 'danger')
        return redirect(url_for('crew_dashboard'))
    if result['status'] == 'shipment_not_found':
        flash('Shipment not found.', 'danger')
        return redirect(url_for('crew_dashboard'))
    if result['status'] == 'not_assigned':
        flash('You are not assigned to this route.', 'warning')
        return redirect(url_for('crew_dashboard'))
    if result['status'] == 'no_items':
        flash('No items found for this shipment.', 'warning')
        return redirect(url_for('crew_dashboard'))

    flash(f"Materials received for BOL #{result['shipment_id']}. Thank you!", 'success')
    return redirect(url_for('crew_dashboard'))


@app.route('/crew/load/confirm', methods=['POST'])
@login_required
def crew_confirm_load():
    """Confirm a load was completed. Worker signs off with signature."""
    if current_user.role != 'worker':
        flash('Access denied.', 'warning')
        return redirect(url_for('index'))

    employee_id = session.get('employee_id') or current_user.employee_id
    result = CrewService(get_db()).confirm_load(employee_id, request.form)
    if result['status'] == 'shipment_required':
        flash('Shipment is required.', 'danger')
        return redirect(url_for('crew_dashboard'))
    if result['status'] == 'shipment_not_found':
        flash('Shipment not found.', 'danger')
        return redirect(url_for('crew_dashboard'))
    if result['status'] == 'not_assigned':
        flash('You are not assigned to this route.', 'warning')
        return redirect(url_for('crew_dashboard'))
    if result['status'] == 'already_confirmed':
        flash('You have already confirmed this load.', 'info')
        return redirect(url_for('crew_dashboard'))
    flash('Load confirmed successfully!', 'success')
    return redirect(url_for('crew_dashboard'))


# ============================================================
# Crew Page Routes (GET — display forms)
# ============================================================

@app.route('/crew/material/receive/<int:shipment_id>')
@login_required
def crew_receive_materials_page(shipment_id):
    """Show the material receipt form for a shipment."""
    if current_user.role != 'worker':
        flash('Access denied.', 'warning')
        return redirect(url_for('index'))

    emp_id = session.get('employee_id') or current_user.employee_id
    receipt_form = CrewService(get_db()).receipt_form(emp_id, shipment_id)
    if receipt_form['status'] == 'shipment_not_found':
        flash('Shipment not found.', 'danger')
        return redirect(url_for('crew_dashboard'))
    if receipt_form['status'] == 'not_assigned':
        flash('You are not assigned to this route.', 'warning')
        return redirect(url_for('crew_dashboard'))

    route_code = request.args.get('route_code', '') or receipt_form['shipment']['route_code']
    return render_template('crew_receive_materials.html',
                         shipment=receipt_form['shipment'], items=receipt_form['items'], route_code=route_code)


@app.route('/crew/load/confirm/<int:shipment_id>')
@login_required
def crew_confirm_load_page(shipment_id):
    """Show the load confirmation form for a shipment."""
    if current_user.role != 'worker':
        flash('Access denied.', 'warning')
        return redirect(url_for('index'))

    emp_id = session.get('employee_id') or current_user.employee_id
    confirmation_form = CrewService(get_db()).confirmation_form(emp_id, shipment_id)
    if confirmation_form['status'] == 'shipment_not_found':
        flash('Shipment not found.', 'danger')
        return redirect(url_for('crew_dashboard'))
    if confirmation_form['status'] == 'not_assigned':
        flash('You are not assigned to this route.', 'warning')
        return redirect(url_for('crew_dashboard'))

    return render_template('crew_confirm_load.html',
                         shipment=confirmation_form['shipment'],
                         items=confirmation_form['items'],
                         already_confirmed=confirmation_form['already_confirmed'])


if __name__ == '__main__':
    if not _secret_key_from_env and os.environ.get('FLASK_ENV') != 'development':
        raise RuntimeError("SECRET_KEY environment variable must be set before starting WMS outside development.")
    init_db()
    start_backup_scheduler(app.config['DATABASE'])
    debug_enabled = os.environ.get('FLASK_ENV') == 'development'
    app.run(host=os.environ.get('WMS_HOST', '127.0.0.1'), debug=debug_enabled, port=int(os.environ.get('PORT', 5000)))
