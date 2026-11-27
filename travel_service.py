class TravelService:
    """Database operations for travel bookings and flight quotes."""

    def __init__(self, db):
        self.db = db

    def active_employees(self):
        return self.db.execute(
            "SELECT id, first_name, last_name, role FROM employees "
            "WHERE status = 'active' ORDER BY last_name, first_name"
        ).fetchall()

    def route_codes(self):
        shipment_routes = self.db.execute(
            "SELECT DISTINCT route_code FROM shipments "
            "WHERE route_code IS NOT NULL AND route_code != ''"
        ).fetchall()
        assignment_routes = self.db.execute(
            "SELECT DISTINCT route_code FROM route_assignments "
            "WHERE route_code IS NOT NULL AND route_code != ''"
        ).fetchall()
        return sorted({row['route_code'] for row in shipment_routes + assignment_routes})

    def route_summary(self, route_code):
        bookings = self.db.execute(
            """
            SELECT tb.*, e.first_name, e.last_name, e.role AS emp_role
            FROM travel_bookings tb
            JOIN employees e ON tb.employee_id = e.id
            WHERE tb.route_code = ?
            ORDER BY e.last_name, e.first_name, tb.trip_type DESC
            """,
            (route_code,),
        ).fetchall()
        employees = {}
        for booking in bookings:
            employee_id = booking['employee_id']
            if employee_id not in employees:
                employees[employee_id] = {
                    'id': employee_id,
                    'name': f"{booking['first_name']} {booking['last_name']}",
                    'role': booking['emp_role'],
                    'bookings': [],
                }
            employees[employee_id]['bookings'].append(dict(booking))

        shipment = self.db.execute(
            "SELECT * FROM shipments WHERE route_code = ? LIMIT 1", (route_code,)
        ).fetchone()
        total_cost = sum(booking['cost'] or 0 for booking in bookings)
        booked_cost = sum(
            (booking['cost'] or 0) for booking in bookings if booking['status'] == 'booked'
        )
        quoted_cost = sum(
            (booking['cost'] or 0) for booking in bookings if booking['status'] == 'quoted'
        )
        return {
            'employees': list(employees.values()),
            'total_cost': total_cost,
            'booked_cost': booked_cost,
            'quoted_cost': quoted_cost,
            'shipment': dict(shipment) if shipment else None,
        }

    def create_booking(self, form, created_by):
        booking = self._booking_fields(form, include_status=True)
        employee_id = self._positive_int(form.get('employee_id'))
        route_code = (form.get('route_code') or '').strip()
        if not employee_id or not route_code:
            return None

        self.db.execute(
            """
            INSERT INTO travel_bookings (
                employee_id, route_code, trip_type, airline, flight_number,
                departure_airport, arrival_airport, departure_date, departure_time,
                return_date, return_time, cost, booking_reference, status,
                seat_assignment, notes, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (employee_id, route_code, *booking.values(), created_by),
        )
        self.db.commit()
        return route_code

    def update_booking(self, booking_id, form, updated_by):
        booking = self.get_booking(booking_id)
        if not booking:
            return None

        fields = self._booking_fields(form, include_status=True)
        self.db.execute(
            """
            UPDATE travel_bookings SET
                trip_type=?, airline=?, flight_number=?, departure_airport=?, arrival_airport=?,
                departure_date=?, departure_time=?, return_date=?, return_time=?, cost=?,
                booking_reference=?, status=?, seat_assignment=?, notes=?, updated_by=?,
                updated_at=CURRENT_TIMESTAMP
            WHERE id=?
            """,
            (*fields.values(), updated_by, booking_id),
        )
        self.db.commit()
        return booking

    def delete_booking(self, booking_id):
        booking = self.get_booking(booking_id)
        if not booking:
            return None
        self.db.execute("DELETE FROM travel_bookings WHERE id = ?", (booking_id,))
        self.db.commit()
        return booking

    def get_booking(self, booking_id):
        return self.db.execute(
            "SELECT * FROM travel_bookings WHERE id = ?", (booking_id,)
        ).fetchone()

    def summary_api(self, route_code=None):
        if route_code:
            rows = self.db.execute(
                """
                SELECT tb.*, e.first_name, e.last_name
                FROM travel_bookings tb
                JOIN employees e ON tb.employee_id = e.id
                WHERE tb.route_code = ?
                """,
                (route_code,),
            ).fetchall()
        else:
            rows = self.db.execute(
                """
                SELECT route_code, COUNT(*) AS total_bookings, SUM(cost) AS total_cost,
                       SUM(CASE WHEN status = 'booked' THEN cost ELSE 0 END) AS booked_cost
                FROM travel_bookings GROUP BY route_code ORDER BY total_cost DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def create_booking_from_quote(self, quote_id, employee_id, route_code, trip_type, created_by):
        quote = self.db.execute(
            "SELECT * FROM flight_quotes WHERE id = ?", (quote_id,)
        ).fetchone()
        if not quote:
            return None

        self.db.execute(
            """
            INSERT INTO travel_bookings (
                employee_id, route_code, trip_type, airline, flight_number,
                departure_airport, arrival_airport, departure_date, cost,
                booking_reference, status, notes, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'booked',
                      'Booked via Flight Search Widget', ?)
            """,
            (
                employee_id, route_code, trip_type, quote['airline'], quote['flight_number'],
                quote['departure_airport'], quote['arrival_airport'], quote['departure_date'],
                quote['cost'], '', created_by,
            ),
        )
        self.db.execute("UPDATE flight_quotes SET status = 'booked' WHERE id = ?", (quote_id,))
        self.db.commit()
        return quote

    @staticmethod
    def _positive_int(value):
        try:
            value = int(value or 0)
        except (TypeError, ValueError):
            return None
        return value if value > 0 else None

    @staticmethod
    def _booking_fields(form, include_status):
        cost_value = (form.get('cost') or '').strip()
        try:
            cost = float(cost_value) if cost_value else None
        except ValueError:
            cost = None

        fields = {
            'trip_type': form.get('trip_type', 'outbound'),
            'airline': (form.get('airline') or '').strip() or None,
            'flight_number': (form.get('flight_number') or '').strip() or None,
            'departure_airport': (form.get('departure_airport') or '').strip().upper() or None,
            'arrival_airport': (form.get('arrival_airport') or '').strip().upper() or None,
            'departure_date': form.get('departure_date') or None,
            'departure_time': form.get('departure_time') or None,
            'return_date': form.get('return_date') or None,
            'return_time': form.get('return_time') or None,
            'cost': cost,
            'booking_reference': (form.get('booking_reference') or '').strip() or None,
        }
        if include_status:
            fields['status'] = form.get('status', 'quoted')
        fields['seat_assignment'] = (form.get('seat_assignment') or '').strip() or None
        fields['notes'] = (form.get('notes') or '').strip() or None
        return fields
