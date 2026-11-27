import sqlite3
from datetime import datetime

from load_diagram_profiles import parse_structured_load_instructions


def _table_exists(db, table_name):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone() is not None


def _column_exists(db, table_name, column_name):
    if not _table_exists(db, table_name):
        return False
    return column_name in [row["name"] for row in db.execute(f"PRAGMA table_info({table_name})")]


def _add_column(db, table_name, column_definition):
    if not _table_exists(db, table_name):
        return
    column_name = column_definition.split()[0]
    if not _column_exists(db, table_name, column_name):
        db.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_definition}")


def _migration_001_core_hardening(db):
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_id TEXT,
            actor_username TEXT,
            actor_role TEXT,
            action TEXT NOT NULL,
            entity_type TEXT,
            entity_id TEXT,
            before_json TEXT,
            after_json TEXT,
            ip_address TEXT,
            user_agent TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS compliance_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bol_number TEXT NOT NULL,
            doc_type TEXT NOT NULL,
            certificate_hash TEXT,
            generated_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            expires_at DATE,
            compliance_status TEXT
        );

        CREATE TABLE IF NOT EXISTS compliance_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bol_number TEXT NOT NULL,
            previous_compliance_score REAL,
            new_compliance_score REAL,
            adjustment_reason TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS regulatory_updates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            summary TEXT,
            effective_date DATE,
            last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    for col in ("damage_report TEXT DEFAULT ''", "wear_level TEXT DEFAULT ''", "missing_parts TEXT DEFAULT ''", "photo_evidence TEXT DEFAULT ''"):
        _add_column(db, "receiving_logs", col)
    _add_column(db, "inventory_transactions", "event_key TEXT")
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_inventory_transactions_event_key "
        "ON inventory_transactions(event_key) WHERE event_key IS NOT NULL"
    )
    _add_column(db, "travel_bookings", "updated_by INTEGER DEFAULT NULL")
    _add_column(db, "travel_bookings", "updated_at TIMESTAMP DEFAULT NULL")


def _migration_002_employee_travel_schema(db):
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS employees (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            first_name TEXT NOT NULL,
            last_name TEXT NOT NULL,
            phone TEXT,
            email TEXT,
            role TEXT DEFAULT 'crew',
            status TEXT DEFAULT 'active',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS employee_accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id INTEGER UNIQUE NOT NULL,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT DEFAULT 'worker',
            status TEXT DEFAULT 'active',
            FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS route_assignments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id INTEGER NOT NULL,
            route_code TEXT NOT NULL,
            assigned_date DATE DEFAULT CURRENT_DATE,
            end_date DATE,
            role_on_route TEXT,
            notes TEXT,
            FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS travel_bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id INTEGER NOT NULL,
            route_code TEXT NOT NULL,
            trip_type TEXT DEFAULT 'outbound',
            airline TEXT,
            flight_number TEXT,
            departure_airport TEXT,
            arrival_airport TEXT,
            departure_date DATE,
            departure_time TEXT,
            return_date DATE,
            return_time TEXT,
            cost REAL DEFAULT 0,
            booking_reference TEXT,
            status TEXT DEFAULT 'quoted',
            seat_assignment TEXT,
            notes TEXT,
            created_by INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_by INTEGER,
            updated_at TIMESTAMP,
            FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS flight_quotes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            search_id TEXT NOT NULL,
            employee_id INTEGER,
            route_code TEXT,
            trip_type TEXT,
            airline TEXT,
            flight_number TEXT,
            departure_airport TEXT,
            arrival_airport TEXT,
            departure_date DATE,
            cost REAL,
            cabin_class TEXT DEFAULT 'economy',
            stops INTEGER,
            status TEXT DEFAULT 'quoted',
            searched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS material_receipts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id INTEGER NOT NULL,
            route_code TEXT NOT NULL,
            shipment_id INTEGER,
            item_sku TEXT,
            item_name TEXT,
            quantity_expected INTEGER DEFAULT 0,
            quantity_received INTEGER DEFAULT 0,
            condition_notes TEXT,
            received_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS load_confirmations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shipment_id INTEGER NOT NULL,
            employee_id INTEGER NOT NULL,
            loaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            notes TEXT,
            signature_data TEXT,
            FOREIGN KEY (shipment_id) REFERENCES shipments(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS budget_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            route_code TEXT UNIQUE NOT NULL,
            budget_threshold REAL DEFAULT 0,
            alert_level TEXT DEFAULT 'warning',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )

    for table, columns in {
        "employees": ("created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP",),
        "flight_quotes": ("status TEXT DEFAULT 'quoted'",),
        "travel_bookings": (
            "return_date DATE",
            "return_time TEXT",
            "seat_assignment TEXT",
            "updated_by INTEGER DEFAULT NULL",
            "updated_at TIMESTAMP DEFAULT NULL",
        ),
    }.items():
        for col in columns:
            _add_column(db, table, col)


def _migration_003_workflow_indexes(db):
    db.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_flight_quotes_search_id
            ON flight_quotes(search_id);
        CREATE INDEX IF NOT EXISTS idx_material_receipts_worker_shipment
            ON material_receipts(employee_id, shipment_id);
        CREATE INDEX IF NOT EXISTS idx_load_confirmations_worker_shipment
            ON load_confirmations(employee_id, shipment_id);
        """
    )


def _migration_004_scan_activity_index(db):
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_audit_logs_action_created_at "
        "ON audit_logs(action, created_at DESC)"
    )


def _migration_005_core_operational_schema(db):
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS inventory (
            id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
            category TEXT DEFAULT 'general', unit_weight_lbs REAL DEFAULT 0, crate_color TEXT,
            description TEXT, quantity_in_stock INTEGER DEFAULT 0, reorder_level INTEGER DEFAULT 5,
            active INTEGER DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS shipments (
            id INTEGER PRIMARY KEY AUTOINCREMENT, bol_number TEXT UNIQUE, route_code TEXT NOT NULL,
            shipper_name TEXT, shipper_address TEXT,
            shipper_contact TEXT, consignee_name TEXT, consignee_address TEXT, consignee_contact TEXT,
            pickup_date DATE, delivery_date DATE, total_weight_lbs REAL DEFAULT 0, trailer_number TEXT,
            seal_number TEXT, ss_truck_number TEXT, carrier_name TEXT, status TEXT DEFAULT 'draft',
            notes TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS shipment_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT, shipment_id INTEGER NOT NULL, sku TEXT,
            item_name TEXT NOT NULL, quantity INTEGER DEFAULT 0, unit_weight_lbs REAL DEFAULT 0,
            line_total_lbs REAL DEFAULT 0, crate_color TEXT, notes TEXT,
            FOREIGN KEY (shipment_id) REFERENCES shipments(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS load_diagrams (
            id INTEGER PRIMARY KEY AUTOINCREMENT, shipment_id INTEGER NOT NULL, name TEXT NOT NULL,
            description TEXT, diagram_data TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (shipment_id) REFERENCES shipments(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS receiving_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, shipment_id INTEGER NOT NULL, received_by TEXT,
            received_date DATETIME DEFAULT CURRENT_TIMESTAMP, condition_notes TEXT, discrepancies TEXT,
            damage_report TEXT, wear_level TEXT, missing_parts TEXT, photo_evidence TEXT,
            FOREIGN KEY (shipment_id) REFERENCES shipments(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS returns (
            id INTEGER PRIMARY KEY AUTOINCREMENT, shipment_id INTEGER NOT NULL, return_bol_number TEXT,
            shipped_back_date DATE, status TEXT DEFAULT 'pending', notes TEXT,
            FOREIGN KEY (shipment_id) REFERENCES shipments(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS inventory_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT NOT NULL, item_name TEXT NOT NULL,
            quantity_change INTEGER NOT NULL, transaction_type TEXT NOT NULL, shipment_id INTEGER,
            notes TEXT, event_key TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS crate_types (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, color_code TEXT, description TEXT
        );
        """
    )


def _migration_006_schema_completion(db):
    """Create legacy tables/columns that were previously assumed to exist."""
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'worker',
            full_name TEXT
        );
        CREATE TABLE IF NOT EXISTS location_inventory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            location_name TEXT NOT NULL,
            sku TEXT NOT NULL,
            quantity INTEGER DEFAULT 0,
            UNIQUE(location_name, sku)
        );
        CREATE INDEX IF NOT EXISTS idx_location_inventory_location
            ON location_inventory(location_name);
        """
    )
    _add_column(db, "shipments", "driver_signature TEXT")
    db.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_shipment_items_shipment_id ON shipment_items(shipment_id);
        CREATE INDEX IF NOT EXISTS idx_load_diagrams_shipment_id ON load_diagrams(shipment_id);
        CREATE INDEX IF NOT EXISTS idx_receiving_logs_shipment_id ON receiving_logs(shipment_id, received_date DESC);
        """
    )


def _insert_load_instruction(
    db,
    shipment_id,
    instruction,
    source_kind="shipment_notes",
):
    db.execute(
        """
        INSERT OR REPLACE INTO shipment_load_instructions (
            shipment_id, instruction_type, sku, item_name, quantity,
            unit_weight_lbs, placement_rule, render_on_diagram,
            source_text, source_key, source_kind
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            shipment_id,
            instruction["instruction_type"],
            instruction.get("sku"),
            instruction["item_name"],
            instruction.get("quantity", 1),
            instruction.get("unit_weight_lbs", 0),
            instruction.get("placement_rule"),
            1 if instruction.get("render_on_diagram") else 0,
            instruction.get("source_text"),
            instruction["source_key"],
            source_kind,
        ),
    )


def _migration_007_structured_load_instructions(db):
    """Persist operational items and rules previously embedded in BOL prose."""
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS shipment_load_instructions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shipment_id INTEGER NOT NULL,
            instruction_type TEXT NOT NULL,
            sku TEXT,
            item_name TEXT NOT NULL,
            quantity INTEGER NOT NULL DEFAULT 1,
            unit_weight_lbs REAL NOT NULL DEFAULT 0,
            placement_rule TEXT,
            render_on_diagram INTEGER NOT NULL DEFAULT 0,
            source_text TEXT,
            source_key TEXT NOT NULL,
            source_kind TEXT NOT NULL DEFAULT 'shipment_notes',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (shipment_id) REFERENCES shipments(id) ON DELETE CASCADE,
            UNIQUE (shipment_id, source_key)
        );
        CREATE INDEX IF NOT EXISTS idx_load_instructions_shipment
            ON shipment_load_instructions(shipment_id, instruction_type);
        """
    )
    for shipment in db.execute(
        "SELECT id, notes FROM shipments WHERE notes IS NOT NULL AND notes != ''"
    ).fetchall():
        for instruction in parse_structured_load_instructions(shipment["notes"]):
            _insert_load_instruction(db, shipment["id"], instruction)



MIGRATIONS = [
    # Core operational tables must exist before older hardening migrations add
    # columns and indexes. Version names remain stable for existing databases.
    ("005_core_operational_schema", _migration_005_core_operational_schema),
    ("001_core_hardening", _migration_001_core_hardening),
    ("002_employee_travel_schema", _migration_002_employee_travel_schema),
    ("003_workflow_indexes", _migration_003_workflow_indexes),
    ("004_scan_activity_index", _migration_004_scan_activity_index),
    ("006_schema_completion", _migration_006_schema_completion),
    ("007_structured_load_instructions", _migration_007_structured_load_instructions),
]


def run_migrations(db_path):
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            applied_at TIMESTAMP NOT NULL
        )
        """
    )
    applied = {
        row["version"]
        for row in db.execute("SELECT version FROM schema_migrations").fetchall()
    }

    applied_now = []
    try:
        for version, migration in MIGRATIONS:
            if version in applied:
                continue
            migration(db)
            db.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (version, datetime.now().isoformat(timespec="seconds")),
            )
            applied_now.append(version)
        db.commit()
        return applied_now
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
