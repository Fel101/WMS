from backup_service import get_backup_status


class InventoryService:
    def __init__(self, db, db_path):
        self.db = db
        self.db_path = db_path

    def dashboard_alerts(self):
        return {
            'missing_load_diagrams': self.db.execute('''
                SELECT COUNT(*) FROM shipments s
                WHERE s.status NOT IN ('returned', 'cancelled', 'received')
                  AND NOT EXISTS (SELECT 1 FROM load_diagrams ld WHERE ld.shipment_id = s.id)
            ''').fetchone()[0],
            'invalid_weights': self.db.execute('''
                SELECT COUNT(DISTINCT s.id)
                FROM shipments s
                JOIN shipment_items si ON si.shipment_id = s.id
                WHERE s.status NOT IN ('returned', 'cancelled', 'received')
                  AND COALESCE(si.unit_weight_lbs, 0) <= 0
            ''').fetchone()[0],
            'unconfirmed_crew_loads': self.db.execute('''
                SELECT COUNT(*) FROM shipments s
                WHERE s.status NOT IN ('returned', 'cancelled', 'received')
                  AND EXISTS (SELECT 1 FROM route_assignments ra WHERE ra.route_code = s.route_code)
                  AND NOT EXISTS (SELECT 1 FROM load_confirmations lc WHERE lc.shipment_id = s.id)
            ''').fetchone()[0],
            'upcoming_shipments': self.db.execute('''
                SELECT COUNT(*) FROM shipments
                WHERE status NOT IN ('returned', 'cancelled', 'received')
                  AND pickup_date IS NOT NULL
                  AND pickup_date BETWEEN date('now') AND date('now', '+7 days')
            ''').fetchone()[0],
            'backup_status': get_backup_status(self.db_path)
        }
