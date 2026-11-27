
import json
import secrets
import sqlite3
from contextlib import closing

import pytest

from app import app, init_db
from shipment_service import allocate_bulk_shipment_items


@pytest.fixture
def database(tmp_path, monkeypatch):
    path = tmp_path / "wms.db"
    monkeypatch.setitem(app.config, "DATABASE", str(path))
    monkeypatch.setitem(app.config, "SECRET_KEY", secrets.token_hex(32))
    monkeypatch.setitem(app.config, "TESTING", True)
    init_db()
    with closing(sqlite3.connect(path)) as db:
        yield db


@pytest.fixture
def admin_client(database, monkeypatch):
    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", False)
    password = secrets.token_urlsafe(18)
    result = app.test_cli_runner().invoke(
        args=["create-admin", "operator"],
        input=f"{password}\n{password}\n",
    )
    assert result.exit_code == 0, result.output
    with app.test_client() as client:
        assert client.post(
            "/login", data={"username": "operator", "password": password}
        ).status_code == 302
        yield client


def test_empty_database_and_optional_sample_inventory(database):
    for table in ["users", "shipments", "inventory", "employees"]:
        assert database.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
    assert app.test_client().get("/healthz").status_code == 200

    runner = app.test_cli_runner()
    for _ in range(2):
        assert runner.invoke(args=["seed-demo"]).exit_code == 0
    assert database.execute("SELECT sku FROM inventory ORDER BY sku").fetchall() == [
        ("DEMO-CRATE",), ("DEMO-PALLET",)
    ]


def test_dashboard_shipment_layout_pickup_and_receiving(admin_client, database):
    assert app.test_cli_runner().invoke(args=["seed-demo"]).exit_code == 0
    for path in ("/", "/new-shipment", "/bulk-shipment", "/shipments", "/developer-portal"):
        assert admin_client.get(path).status_code == 200

    response = admin_client.post("/new-shipment", data={
        "route_code": "DEMO-01",
        "bol_number": "DEMO-BOL-01",
        "shipper_name": "Example Warehouse",
        "consignee_name": "Example Receiving",
        "sku[]": "DEMO-PALLET",
        "item_name[]": "Boxed Parts Pallet",
        "quantity[]": "1",
        "unit_weight[]": "240",
    })
    assert response.status_code == 302
    shipment_id = database.execute("SELECT id FROM shipments").fetchone()[0]
    diagram_path = f"/create-load-diagram/{shipment_id}"
    assert admin_client.get(diagram_path).status_code == 200

    position = {
        "sku": "DEMO-PALLET", "name": "Boxed Parts Pallet", "unit_count": 1,
        "cls": "item-block item-generic", "x": 25, "y": 120, "w": 120, "h": 144,
        "weight": 240,
    }
    bad_position = {**position, "x": 290}
    assert admin_client.post(diagram_path, data={
        "positions_data": json.dumps([bad_position])
    }).status_code == 400
    assert admin_client.post(diagram_path, data={
        "diagram_name": "Example load", "positions_data": json.dumps([position])
    }).status_code == 302
    diagram_id = database.execute("SELECT id FROM load_diagrams").fetchone()[0]
    assert admin_client.get(f"/diagram/{diagram_id}/view").status_code == 200
    assert b"Example Warehouse" in admin_client.get(f"/print-bol/{shipment_id}").data

    for status in ("picked_up", "in_transit", "delivered"):
        response = admin_client.post(
            f"/shipment/{shipment_id}/status", data={"status": status}
        )
        assert response.status_code == 200, response.get_json()
        assert response.get_json()["success"]
    assert admin_client.post(f"/shipment/{shipment_id}/receive", data={
        "received_date": "2026-01-15", "condition_notes": "Intact"
    }).status_code == 302
    assert database.execute("SELECT status FROM shipments").fetchone() == ("received",)
    assert database.execute(
        "SELECT received_by, condition_notes FROM receiving_logs"
    ).fetchone() == ("operator", "Intact")


def test_bulk_splitter_preserves_units_and_balances_weight():
    master_items = [
        {"sku": "HEAVY", "name": "Heavy freight", "qty": 2, "weight": 300},
        {"sku": "LIGHT", "name": "Light freight", "qty": 3, "weight": 100},
    ]
    trucks = allocate_bulk_shipment_items(master_items, 2)
    assert sum(item["qty"] for truck in trucks for item in truck) == 5
    assert sorted(sum(item["qty"] * item["weight"] for item in truck) for truck in trucks) == [400, 500]
