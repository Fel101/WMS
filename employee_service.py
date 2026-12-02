import secrets
import string

from werkzeug.security import generate_password_hash

_TEMP_PASSWORD_CHARS = string.ascii_letters + string.digits


def generate_temp_password(length=14):
    """Random one-time password for a new worker account. Shown once to the admin."""
    return ''.join(secrets.choice(_TEMP_PASSWORD_CHARS) for _ in range(length))


class EmployeeService:
    """Database operations for employees and their worker accounts."""

    def __init__(self, db):
        self.db = db

    def list_employees(self, search='', role_filter='', status_filter=''):
        query = "SELECT * FROM employees WHERE 1=1"
        params = []
        if search:
            query += " AND (first_name LIKE ? OR last_name LIKE ? OR email LIKE ?)"
            like = f"%{search}%"
            params.extend([like, like, like])
        if role_filter:
            query += " AND role = ?"
            params.append(role_filter)
        if status_filter:
            query += " AND status = ?"
            params.append(status_filter)
        query += " ORDER BY last_name, first_name"
        return self.db.execute(query, params).fetchall()

    def active_employees(self):
        return self.db.execute(
            "SELECT id, first_name, last_name, role FROM employees "
            "WHERE status = 'active' ORDER BY last_name, first_name"
        ).fetchall()

    def get_employee(self, employee_id):
        return self.db.execute(
            "SELECT * FROM employees WHERE id = ?", (employee_id,)
        ).fetchone()

    def get_account(self, employee_id):
        return self.db.execute(
            "SELECT * FROM employee_accounts WHERE employee_id = ?", (employee_id,)
        ).fetchone()

    def create_employee(self, form):
        first_name = (form.get('first_name') or '').strip()
        last_name = (form.get('last_name') or '').strip()
        if not first_name or not last_name:
            return {'status': 'invalid'}

        existing = self.db.execute(
            "SELECT id FROM employees WHERE LOWER(first_name) = ? AND LOWER(last_name) = ?",
            (first_name.lower(), last_name.lower()),
        ).fetchone()
        if existing:
            return {'status': 'duplicate', 'first_name': first_name, 'last_name': last_name}

        cursor = self.db.execute(
            """
            INSERT INTO employees (first_name, last_name, phone, email, role, status)
            VALUES (?, ?, ?, ?, ?, 'active')
            """,
            (
                first_name,
                last_name,
                (form.get('phone') or '').strip() or None,
                (form.get('email') or '').strip() or None,
                form.get('role', 'crew'),
            ),
        )
        employee_id = cursor.lastrowid
        base_username = f"{first_name.lower()}.{last_name.lower()}"
        username = base_username
        if self.db.execute(
            "SELECT id FROM employee_accounts WHERE username = ?", (username,)
        ).fetchone():
            username = f"{base_username}.{employee_id}"

        temp_password = generate_temp_password()
        self.db.execute(
            """
            INSERT INTO employee_accounts (employee_id, username, password_hash, role)
            VALUES (?, ?, ?, 'worker')
            """,
            (employee_id, username, generate_password_hash(temp_password)),
        )
        self.db.commit()
        return {
            'status': 'created',
            'employee_id': employee_id,
            'first_name': first_name,
            'last_name': last_name,
            'username': username,
            'temp_password': temp_password,
        }

    def update_employee(self, employee_id, form):
        employee = self.get_employee(employee_id)
        if not employee:
            return {'status': 'not_found'}

        account = self.get_account(employee_id)
        username = (form.get('username') or '').strip()
        if account and username and username != account['username']:
            duplicate = self.db.execute(
                "SELECT id FROM employee_accounts WHERE username = ? AND employee_id != ?",
                (username, employee_id),
            ).fetchone()
            if duplicate:
                return {'status': 'username_taken', 'employee': employee, 'account': account}

        first_name = (form.get('first_name') or '').strip()
        last_name = (form.get('last_name') or '').strip()
        if not first_name or not last_name:
            return {'status': 'invalid', 'employee': employee, 'account': account}

        self.db.execute(
            """
            UPDATE employees SET first_name=?, last_name=?, phone=?, email=?, role=?
            WHERE id=?
            """,
            (
                first_name,
                last_name,
                (form.get('phone') or '').strip() or None,
                (form.get('email') or '').strip() or None,
                form.get('role', 'crew'),
                employee_id,
            ),
        )
        if account:
            if username and username != account['username']:
                self.db.execute(
                    "UPDATE employee_accounts SET username = ? WHERE employee_id = ?",
                    (username, employee_id),
                )
            password = (form.get('password') or '').strip()
            if password:
                self.db.execute(
                    "UPDATE employee_accounts SET password_hash = ? WHERE employee_id = ?",
                    (generate_password_hash(password), employee_id),
                )
        self.db.commit()
        return {'status': 'updated', 'first_name': first_name, 'last_name': last_name}

    def toggle_status(self, employee_id):
        employee = self.get_employee(employee_id)
        if not employee:
            return None
        status = 'inactive' if employee['status'] == 'active' else 'active'
        self.db.execute("UPDATE employees SET status = ? WHERE id = ?", (status, employee_id))
        self.db.commit()
        return employee, status

    def update_account(self, employee_id, form):
        employee = self.get_employee(employee_id)
        if not employee:
            return {'status': 'not_found'}

        account = self.get_account(employee_id)
        if not account:
            return {'status': 'account_not_found', 'employee': employee}

        username = (form.get('username') or '').strip()
        if not username:
            return {'status': 'invalid', 'employee': employee}
        duplicate = self.db.execute(
            "SELECT id FROM employee_accounts WHERE username = ? AND employee_id != ?",
            (username, employee_id),
        ).fetchone()
        if duplicate:
            return {'status': 'username_taken', 'employee': employee}

        self.db.execute(
            "UPDATE employee_accounts SET username = ? WHERE employee_id = ?",
            (username, employee_id),
        )
        password = (form.get('password') or '').strip()
        if password:
            self.db.execute(
                "UPDATE employee_accounts SET password_hash = ? WHERE employee_id = ?",
                (generate_password_hash(password), employee_id),
            )
        self.db.commit()
        return {'status': 'updated', 'employee': employee}
