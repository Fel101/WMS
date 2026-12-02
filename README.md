# Warehouse Management System

I have worked in warehousing and third-party logistics for over 20 years, and I decided to build my own warehouse management system.

A Flask and SQLite application for inventory, shipments, bills of lading, receiving, and trailer load planning. It also includes barcode lookup, role-based accounts, reporting, and database backups.

## Run locally

Use Python 3.12. In PowerShell, run these commands from the project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:SECRET_KEY = .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
.\.venv\Scripts\python.exe -m flask --app app create-admin admin
.\.venv\Scripts\python.exe .\app.py
```

Open [WMS](http://127.0.0.1:5000) and sign in with the password you entered at the prompt. First startup creates an empty SQLite database at `data/wms.db`. Keep the secret in your environment or a local secret store. `DATABASE_PATH` can point to another SQLite file.

To try the workflow with sample stock, run:

```powershell
.\.venv\Scripts\python.exe -m flask --app app seed-demo
```

To add a different inventory item, run:

```powershell
.\.venv\Scripts\python.exe -m flask --app app add-item PARTS-01 "Boxed Parts" --weight 240 --stock 40 --category pallet
```

## Run with Docker Compose

Set `SECRET_KEY` in the shell or a local `.env` file, then run:

```text
docker compose build
docker compose run --rm wms python -m flask --app app create-admin admin
docker compose up
```

The Compose service listens on localhost and keeps its database, receiving photos, and backups in the `wms-data` volume.

## Tests

```text
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

See [Usage guide](USAGE_GUIDE.md) for the shipment workflow and load planning. Flight quotes are optional and require a `SERPAPI_API_KEY` in the process environment.
