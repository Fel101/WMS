"""
Phase 2c: HTML5 Camera Scanning Service
Enables QR/Barcode scanning via browser (no app needed)
Integrates with html5-qrcode JavaScript library
API Endpoints in app.py:
  POST /api/scanning/init   - Initialize scanner session
  POST /api/scanning/result - Process decoded barcode value
"""

import re
from flask import jsonify

# Scanner session storage (in production, use Redis/DB)
scanner_sessions = {}


def init_scanner_session(bol_hint=None):
    """
    Initialize scanning session for mobile device
    Response: {status: "initialized", instructions: "..."}
    """
    session_id = bol_hint or len(scanner_sessions)
    scanner_sessions[session_id] = {
        "bol_hint": bol_hint,
        "ready": True,
        "scans_since_init": 0
    }

    return {
        "status": "initialized",
        "message": "Camera access ready - point camera at QR/barcode to scan",
        "session_id": str(session_id),
        "supported_formats": ["QR_CODE", "EAN_13", "CODE_128", "CODE_39", "PDF417"],
        "instructions": (
            "Point your camera at any QR code or barcode. Supported formats: "
            "QR Code, EAN-13, CODE 128, CODE 39, PDF417. Scan results automatically populate the input field."
        )
    }


def create_scanner_result_message(scan_value, session_id):
    """Create response message for scanned value"""
    scanner_sessions.get(session_id, {}).setdefault("scans_since_init", 0) + 1

    result = {
        "type": "text_lookup",
        "value": scan_value,
        "matched": False,
        "message": f"Searched for: '{scan_value[:30]}{'...' if len(scan_value) > 30 else ''}'",
        "raw": True
    }
    return result


def extract_bol_number_from_scan(scan_value):
    """
    Extract potential BOL number from scan value.
    Returns dict with 'bol', 'matched' status, and suggestion text.
    """
    # Try exact match first (BOL-* format)
    if re.match(r'^BOL-\d+$', scan_value.replace(' ', '')):
        clean_bol = scan_value.replace(' ', '').upper()
        return {
            "type": "bol",
            "bol": clean_bol,
            "matched": True,
            "message": f"Shipment found: {clean_bol}"
        }

    # Try numeric extraction (might be incomplete BOL entry)
    match = re.search(r'-?\d+', scan_value.strip())
    if match:
        potential_number = match.group()

        # Try to find partial match in database format
        db_format = f"BOL{potential_number}"
        numeric_only_match = f"BOL-{potential_number.lstrip('-')}"

        return {
            "type": "partial_bol_hint",
            "bol_hint": potential_number,
            "formatted_db": db_format,
            "formatted_numeric": numeric_only_match,
            "message": f"Detected numeric pattern. Possible BOL: {numeric_only_match}",
            "raw": True
        }

    # Free text - treat as SKU or description lookup
    return {
        "type": "text_lookup",
        "value": scan_value.strip(),
        "matched": False,
        "message": f"Searched for: '{scan_value[:30]}{'...' if len(scan_value.strip()) > 30 else ''}'",
        "raw": True
    }


def handle_scan_result(scan_value, db_path):
    """
    Main scan handling function. Tries multiple patterns:
    1. Exact BOL match (BOL-* pattern)
    2. Partial BOL numeric match
    3. SKU lookup
    4. Free text (phone/email/description)

    Args:
        scan_value: The raw scanned string (e.g., "123456789" or "BOL-ABC-123")
        db_path: Database path

    Returns dict with 'success', 'type', and relevant data/error message
    """
    import sqlite3

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    # Step 1: Try exact BOL pattern (BOL-* or just numbers)
    if re.match(r'^[A-Z0-9\-]+$', scan_value):
        # Exact alphanumeric format (like BOL-SOMETHING)
        db_bol = f"BOL-{scan_value.upper()}"
        cursor.execute(
            "SELECT * FROM shipments WHERE bol_number = ? AND status != 'cancelled'",
            (db_bol,)
        )
        shipment = cursor.fetchone()

        if shipment:
            return {
                "success": True,
                "type": "bol_matched",
                "bol": dict(shipment)["bol_number"],
                "data": dict(shipment),
                "message": f"Shipment loaded from scanned barcode: {db_bol}"
            }

    # Step 2: Try numeric BOL extraction (might be incomplete scan)
    number_match = re.search(r'-?\d+', scan_value)
    if number_match:
        numeric_bol = number_match.group()

        # Try with leading dash and without
        for fmt in [f"BOL-{numeric_bol}", f"BOL{numeric_bol}"]:
            cursor.execute(
                "SELECT * FROM shipments WHERE bol_number = ? AND status != 'cancelled'",
                (fmt,)
            )
            shipment = cursor.fetchone()

            if shipment:
                return {
                    "success": True,
                    "type": "bol_matched",
                    "bol": dict(shipment)["bol_number"],
                    "matched_from_scan": numeric_bol,
                    "data": dict(shipment),
                    "message": f"Found by numeric pattern scan ({numeric_bol}): BOL {dict(shipment)['bol_number']}"
                }

    # Step 3: No direct BOL - try SKU lookup
    cursor.execute("SELECT sku, name FROM inventory WHERE active = ?", (1,))
    all_skus = [dict(row) for row in cursor.fetchall()]

    if len(all_skus) <= 50:  # Small inventory - exact or partial match
        found_sku = None

        for item in all_skus:
            # Exact SKU match
            if item['sku'] == scan_value.strip():
                return {
                    "success": True,
                    "type": "sku_matched",
                    "data": item,
                    "message": f"SKU found: {item['sku']} - {item['name']}"
                }

            # Partial SKU match (for incomplete scans)
            if scan_value.strip().lower() in item['sku'].lower():
                found_sku = item

        if found_sku:
            return {
                "success": True,
                "type": "partial_sku_match",
                "data": found_sku,
                "matches_all": [item["sku"] for item in all_skus if scan_value.strip().lower() in item['sku'].lower()],
                "matched_from_scan": scan_value.strip().replace(' ', ''),
                "message": f"SKU matched from partial scan: {found_sku['sku']}"
            }

    # Step 4: Treat as free text (phone number, etc.)
    # Check phone pattern
    if re.match(r"^\(?[\d\s\-+\.]{8,}$|^[\d\-\s]+(?::?\d+)?$", scan_value):
        return {
            "success": False,
            "type": "unrecognized_pattern",
            "pattern_detected": "phone_number",
            "normalized": re.sub(r"[^0-9]", "", scan_value),
            "message": f"Detected phone: {re.sub(r'[^\d]', '', scan_value)} - Needs manual review"
        }

    # Check email/URL patterns
    if "@" in scan_value and any(ext in scan_value for ext in [".com", ".net", ".org"]):
        return {
            "success": False,
            "type": "unrecognized_pattern",
            "pattern_detected": "email_address",
            "message": "Email address detected - no automatic workflow"
        }

    conn.close()

    # No meaningful pattern found
    return {
        "success": False,
        "type": "scan_value_received",
        "value_received": scan_value.strip(),
        "raw": True,
        "message": f"Raw value received: '{scan_value}' - Please review in system logs"
    }
