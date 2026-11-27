from werkzeug.security import check_password_hash


def authenticate_user(db, username, password):
    user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if user and check_password_hash(user['password'], password):
        user_dict = dict(user)
        return {
            "kind": "user",
            "id": f"user:{user_dict['id']}",
            "username": user_dict['username'],
            "role": user_dict.get('role', 'worker'),
            "full_name": user_dict.get('full_name', ''),
            "account_id": user_dict['id'],
            "employee_id": None,
            "redirect_endpoint": "index",
        }

    account = db.execute(
        "SELECT ea.*, e.first_name, e.last_name FROM employee_accounts ea JOIN employees e ON ea.employee_id = e.id WHERE ea.username = ?",
        (username,)
    ).fetchone()
    if account and check_password_hash(account['password_hash'], password):
        full_name = f"{account['first_name']} {account['last_name']}"
        return {
            "kind": "employee",
            "id": f"employee:{account['employee_id']}",
            "username": account['username'],
            "role": "worker",
            "full_name": full_name,
            "account_id": None,
            "employee_id": account['employee_id'],
            "redirect_endpoint": "crew_dashboard",
        }

    return None
