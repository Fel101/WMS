from datetime import date


class CrewService:
    """Worker-scoped dashboard, receiving, and load-confirmation operations."""

    def __init__(self, db):
        self.db = db

    def dashboard(self, employee_id):
        today = date.today().isoformat()
        upcoming_routes = self.db.execute(
            """
            SELECT ra.*, e.first_name, e.last_name, e.role AS emp_role
            FROM route_assignments ra
            JOIN employees e ON ra.employee_id = e.id
            WHERE ra.employee_id = ? AND (ra.end_date IS NULL OR ra.end_date >= ?)
              AND NOT EXISTS (
                  SELECT 1 FROM route_assignments ra2
                  WHERE ra2.employee_id = ra.employee_id
                    AND ra2.route_code = ra.route_code AND ra2.id < ra.id
              )
            ORDER BY ra.assigned_date DESC LIMIT 5
            """,
            (employee_id, today),
        ).fetchall()
        active_routes = self.db.execute(
            """
            SELECT DISTINCT ra.route_code FROM route_assignments ra
            WHERE ra.employee_id = ? AND (ra.end_date IS NULL OR ra.end_date >= ?)
              AND NOT EXISTS (
                  SELECT 1 FROM route_assignments ra2
                  WHERE ra2.employee_id = ra.employee_id
                    AND ra2.route_code = ra.route_code AND ra2.id < ra.id
              )
            """,
            (employee_id, today),
        ).fetchall()
        route_codes = [route['route_code'] for route in active_routes]
        flights = self._active_route_flights(employee_id, route_codes)
        pending_loads = self._pending_loads(employee_id, route_codes)
        pending_materials = self.db.execute(
            """
            SELECT mr.*, s.bol_number, s.route_code AS ship_route, s.consignee_name
            FROM material_receipts mr
            LEFT JOIN shipments s ON mr.shipment_id = s.id
            WHERE mr.employee_id = ? AND mr.quantity_received < mr.quantity_expected
            ORDER BY mr.received_at DESC LIMIT 10
            """,
            (employee_id,),
        ).fetchall()
        employee = self.db.execute(
            "SELECT * FROM employees WHERE id = ?", (employee_id,)
        ).fetchone()
        return {
            'emp': employee,
            'upcoming_routes': upcoming_routes,
            'flights': flights,
            'pending_materials': pending_materials,
            'pending_loads': pending_loads,
        }

    def flights(self, employee_id):
        return self.db.execute(
            """
            SELECT tb.*, e.first_name, e.last_name, e.role AS emp_role
            FROM travel_bookings tb
            JOIN employees e ON tb.employee_id = e.id
            WHERE tb.employee_id = ? ORDER BY departure_date DESC
            """,
            (employee_id,),
        ).fetchall()

    def receipt_form(self, employee_id, shipment_id):
        shipment = self._shipment(shipment_id)
        if not shipment:
            return {'status': 'shipment_not_found'}
        if not self._assigned_to_route(employee_id, shipment['route_code']):
            return {'status': 'not_assigned'}
        return {
            'status': 'ok',
            'shipment': shipment,
            'items': self._items(shipment_id),
        }

    def record_receipt(self, employee_id, form):
        shipment_id = self._positive_int(form.get('shipment_id'))
        if not shipment_id:
            return {'status': 'shipment_required'}
        shipment = self._shipment(shipment_id)
        if not shipment:
            return {'status': 'shipment_not_found'}
        if not self._assigned_to_route(employee_id, shipment['route_code']):
            return {'status': 'not_assigned'}
        items = self._items(shipment_id)
        if not items:
            return {'status': 'no_items'}

        route_code = (form.get('route_code') or shipment['route_code'] or '').strip()
        notes = (form.get('condition_notes') or '').strip()
        total_expected = total_received = 0
        for item in items:
            expected = item['quantity'] or 0
            received = max(0, self._int_value(form.get(f"qty_{item['id']}")))
            total_expected += expected
            total_received += received
            existing = self.db.execute(
                """
                SELECT id FROM material_receipts
                WHERE employee_id = ? AND shipment_id = ? AND item_sku = ?
                """,
                (employee_id, shipment_id, item['sku']),
            ).fetchone()
            if existing:
                self.db.execute(
                    """
                    UPDATE material_receipts
                    SET quantity_received = ?, condition_notes = ?, received_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (received, notes, existing['id']),
                )
            else:
                self.db.execute(
                    """
                    INSERT INTO material_receipts
                    (employee_id, route_code, shipment_id, item_sku, item_name,
                     quantity_expected, quantity_received, condition_notes)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (employee_id, route_code, shipment_id, item['sku'], item['item_name'],
                     expected, received, notes),
                )

        employee = self.db.execute(
            "SELECT first_name, last_name FROM employees WHERE id = ?", (employee_id,)
        ).fetchone()
        received_by = f"{employee['first_name']} {employee['last_name']}" if employee else 'Unknown'
        discrepancies = (
            f"Expected: {total_expected}, Received: {total_received}"
            if total_expected != total_received else 'All items received'
        )
        self.db.execute(
            """
            INSERT INTO receiving_logs
            (shipment_id, received_by, received_date, condition_notes, discrepancies)
            VALUES (?, ?, CURRENT_TIMESTAMP, ?, ?)
            """,
            (shipment_id, received_by, notes, discrepancies),
        )
        self.db.commit()
        return {'status': 'recorded', 'shipment_id': shipment_id}

    def confirmation_form(self, employee_id, shipment_id):
        shipment = self._shipment(shipment_id)
        if not shipment:
            return {'status': 'shipment_not_found'}
        if not self._assigned_to_route(employee_id, shipment['route_code']):
            return {'status': 'not_assigned'}
        existing = self.db.execute(
            "SELECT id FROM load_confirmations WHERE employee_id = ? AND shipment_id = ?",
            (employee_id, shipment_id),
        ).fetchone()
        return {
            'status': 'ok',
            'shipment': shipment,
            'items': self._items(shipment_id),
            'already_confirmed': bool(existing),
        }

    def confirm_load(self, employee_id, form):
        shipment_id = self._positive_int(form.get('shipment_id'))
        if not shipment_id:
            return {'status': 'shipment_required'}
        shipment = self._shipment(shipment_id)
        if not shipment:
            return {'status': 'shipment_not_found'}
        if not self._assigned_to_route(employee_id, shipment['route_code']):
            return {'status': 'not_assigned'}
        if self.db.execute(
            "SELECT id FROM load_confirmations WHERE employee_id = ? AND shipment_id = ?",
            (employee_id, shipment_id),
        ).fetchone():
            return {'status': 'already_confirmed'}
        self.db.execute(
            """
            INSERT INTO load_confirmations (shipment_id, employee_id, notes, signature_data)
            VALUES (?, ?, ?, ?)
            """,
            (shipment_id, employee_id, (form.get('notes') or '').strip(),
             (form.get('signature_data') or '').strip()),
        )
        self.db.commit()
        return {'status': 'confirmed'}

    def _active_route_flights(self, employee_id, route_codes):
        if not route_codes:
            return []
        placeholders = ','.join('?' for _ in route_codes)
        return self.db.execute(
            f"""
            SELECT * FROM travel_bookings
            WHERE employee_id = ? AND route_code IN ({placeholders}) AND status = 'booked'
            ORDER BY departure_date ASC
            """,
            [employee_id, *route_codes],
        ).fetchall()

    def _pending_loads(self, employee_id, route_codes):
        if not route_codes:
            return []
        placeholders = ','.join('?' for _ in route_codes)
        return self.db.execute(
            f"""
            SELECT s.*, COUNT(lc.id) AS confirmation_count
            FROM shipments s
            LEFT JOIN load_confirmations lc ON lc.shipment_id = s.id AND lc.employee_id = ?
            WHERE s.route_code IN ({placeholders}) AND s.status NOT IN ('returned', 'cancelled')
              AND (lc.id IS NULL OR lc.employee_id != ?)
            GROUP BY s.id HAVING confirmation_count = 0
            ORDER BY s.pickup_date DESC LIMIT 10
            """,
            [employee_id, *route_codes, employee_id],
        ).fetchall()

    def _assigned_to_route(self, employee_id, route_code):
        return self.db.execute(
            """
            SELECT 1 FROM route_assignments
            WHERE employee_id = ? AND route_code = ?
              AND (end_date IS NULL OR end_date >= date('now'))
            """,
            (employee_id, route_code),
        ).fetchone() is not None

    def _shipment(self, shipment_id):
        return self.db.execute("SELECT * FROM shipments WHERE id = ?", (shipment_id,)).fetchone()

    def _items(self, shipment_id):
        return self.db.execute(
            "SELECT * FROM shipment_items WHERE shipment_id = ? ORDER BY item_name", (shipment_id,)
        ).fetchall()

    @staticmethod
    def _positive_int(value):
        value = CrewService._int_value(value)
        return value if value > 0 else None

    @staticmethod
    def _int_value(value):
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0
