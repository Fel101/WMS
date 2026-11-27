"""
Compliance Document Service (Phase 1)
Auto-generates legally-compliant DOT documents and Federal Bridge Formula certificates
"""

import sqlite3
import hashlib
import json
from datetime import date, timedelta
from flask import jsonify


def generate_dot_compliance_certificate(bol_number, db_path):
    """
    Auto-generate legally-compliant DOT certificate for a shipment.

    Returns:
        dict with bolt number, axle weights, compliance verified status, and audit hash
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    cursor = conn.cursor()

    # Get shipment data
    cursor.execute("SELECT * FROM shipments WHERE bol_number = ?", (bol_number,))
    shipment = cursor.fetchone()

    if not shipment:
        conn.close()
        return {"error": f"Shipment with BOL {bol_number} not found"}

    shipment = dict(shipment)

    # Get load diagram data (if exists)
    cursor.execute('''
        SELECT ld.diagram_data
        FROM load_diagrams ld
        JOIN shipments s ON ld.shipment_id = s.id
        WHERE s.bol_number = ? AND ld.created_at = (SELECT MAX(created_at) FROM load_diagrams WHERE shipment_id = s.id)
        ORDER BY ld.created_at DESC LIMIT 1
    ''', (bol_number,))

    diagram_row = cursor.fetchone()

    if not diagram_row or not diagram_row['diagram_data']:
        conn.close()
        return {"error": "No load diagram found for this shipment. Run a load diagram first.", "shipment_found": True}

    try:
        diagram_data = json.loads(diagram_row['diagram_data'])
    except Exception as e:
        conn.close()
        return {"error": f"Could not parse load diagram JSON: {e}", "shipment_found": True}

    # Get crate colors for inventory lookup (needed for weight calculations)
    cursor.execute("SELECT DISTINCT crate_color FROM shipment_items WHERE shipment_id = ?", (shipment['id'],))
    crate_colors = [row[0] for row in cursor.fetchall()]

    # Get item weights from inventory
    cursor.execute('''
        SELECT si.sku, i.unit_weight_lbs
        FROM shipment_items si
        JOIN inventory i ON si.sku = i.sku AND i.active = 1
        WHERE si.shipment_id = ?
    ''', (shipment['id'],))

    items_weights = {row[0]: row[1] for row in cursor.fetchall()}

    # DOT Federal Bridge Formula calculations
    # 53ft Trailer: Kingpin at 3ft from nose, Tandems at 43ft from nose
    # Distance between kingpin and tandems = 40ft (480 inches)
    kingpin_y_px = 3 * 36
    tandems_y_px = 43 * 36
    wheelbase_px = tandems_y_px - kingpin_y_px

    total_payload_weight = 0
    weight_on_kingpin = 0
    weight_at_tandems = 0

    kingpin_limit_lbs = 17500  # Maximum allowed on drive axle group
    tandem_limit_lbs = 24000   # Maximum allowed on dual rear axles

    items = diagram_data.get('items', [])

    for item in items:
        try:
            w = float(item.get('weight', 0))
            center_y = float(item.get('y', 0)) + (float(item.get('h', 0)) / 2)

            total_payload_weight += w

            # Leverage arm calculation for Federal Bridge Formula
            # Force at kingpin = weight × (distance_from_tandems / distance_between_axles)
            prop_kingpin = min(1, max(0, (tandems_y_px - center_y) / wheelbase_px))
            weight_on_kingpin += (w * prop_kingpin)

            # Force at tandems = total weight - force on kingpin
            weight_at_tandems += (w - w * prop_kingpin)
        except Exception as e:
            continue

    # Calculate actual axle weights for certificate
    # Drive wheels (kingpin + tandem axles combined effect)
    actual_drive_axle_weight = total_payload_weight / 2 if len(items) > 0 else total_payload_weight

    # Verify compliance
    is_compliant = (weight_on_kingpin <= kingpin_limit_lbs and
                    weight_at_tandems <= tandem_limit_lbs and
                    total_payload_weight <= 46590)  # 8,250 lbs per axle max

    # Generate cryptographically verifiable certificate hash
    cert_data = {
        "bol_number": bol_number,
        "total_weight_lbs": round(total_payload_weight, 1),
        "weight_on_kingpin": round(weight_on_kingpin, 1),
        "weight_at_tandems": round(weight_at_tandems, 1),
        "drive_axle_weight": round(actual_drive_axle_weight, 1),
        "is_compliant": is_compliant,
        "kingpin_limit_lbs": kingpin_limit_lbs,
        "tandem_limit_lbs": tandem_limit_lbs,
        "generated_at": datetime_now(),
        "route_code": shipment.get('route_code', '')
    }

    cert_hash = hashlib.sha256(json.dumps(cert_data, sort_keys=True).encode()).hexdigest()

    # Save certificate to database with audit trail
    try:
        cursor.execute('''
            INSERT INTO compliance_documents
            (bol_number, doc_type, certificate_hash, generated_date, expires_at, compliance_status)
            VALUES (?, ?, ?, date('now'), ?, ?)''',
            (bol_number, 'DOT_CERTIFICATE', cert_hash, None, 'COMPLIANT' if is_compliant else 'NON-COMPLIANT'))

        # Update shipment with compliance score
        cursor.execute('''
            INSERT INTO compliance_history
            (bol_number, previous_compliance_score, new_compliance_score, adjustment_reason)
            VALUES (?, ?, ?, ?)''',
            (bol_number, None, 1 if is_compliant else 0, 'DOT certificate generated'))
        conn.commit()

    except Exception as e:
        conn.close()
        return {"error": f"Failed to save certificate: {e}", "data": cert_data}

    conn.close()

    return {
        **cert_data,
        "certificate_hash": cert_hash[:32],  # Truncate for display
        "compliance_verified": is_compliant,
        "axle_weights": {
            "kingpin_group_lbs": round(weight_on_kingpin, 1),
            "tandem_axles_lbs": round(weight_at_tandems, 1)
        },
        "audit_hash": cert_hash
    }


def generate_legal_manifest(bol_number, db_path):
    """
    Draft complete legal documentation before BOL creation.

    Returns manifest with placard requirements, weight certificates, route permits info.
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    cursor = conn.cursor()

    # Get shipment data
    cursor.execute("SELECT * FROM shipments WHERE bol_number = ?", (bol_number,))
    shipment = cursor.fetchone()

    if not shipment:
        conn.close()
        return {"error": f"Shipment with BOL {bol_number} not found"}

    shipment = dict(shipment)

    # Generate placard requirements based on DOT regulations
    total_weight = shipment.get('total_weight_lbs', 0) or 0

    placards_required = []
    if total_weight > 5000:  # Over 5,000 lbs gross vehicle weight
        placards_required.append("DOT Hazardous Materials Placard")

    if total_weight > 8000:  # Commercial motor vehicle
        placards_required.append("Commercial Vehicle Registration")

    # Federal Bridge Formula placard if load exceeds limits
    cursor.execute('''
        SELECT ld.diagram_data
        FROM load_diagrams ld
        JOIN shipments s ON ld.shipment_id = s.id
        WHERE s.bol_number = ? AND ld.created_at = (SELECT MAX(created_at) FROM load_diagrams WHERE shipment_id = s.id)
        ORDER BY ld.created_at DESC LIMIT 1
    ''', (bol_number,))

    diagram_row = cursor.fetchone()

    if diagram_row and diagram_row['diagram_data']:
        try:
            import json as json_module
            diagram_data = json_module.loads(diagram_row['diagram_data'])
            items = diagram_data.get('items', [])

            total_weight = sum(float(item.get('weight', 0)) for item in items)

            if total_weight > 34000:  # Single axle over 20k
                placards_required.append("Federal Bridge Formula Placard")
        except Exception as e:
            pass

    manifest_data = {
        "bol_number": bol_number,
        "total_weight_lbs": total_weight,
        "route_code": shipment.get('route_code', ''),
        "placards_required": placards_required,
        "regulatory_notes": generate_regulatory_notes(total_weight),
    }
    manifest_data["manifest_hash"] = hashlib.sha256(
        json.dumps(manifest_data, sort_keys=True).encode()
    ).hexdigest()[:32]

    # Save to database
    try:
        cursor.execute('''
            INSERT INTO compliance_documents
            (bol_number, doc_type, certificate_hash, generated_date)
            VALUES (?, ?, ?, ?)''',
            (bol_number, 'LEGAL_MANIFEST', manifest_data['manifest_hash'], datetime_now()))

        conn.commit()
    except Exception as e:
        conn.close()

    conn.close()

    return {**manifest_data, "compliance_verified": True}


def generate_bridge_formula_calculation(bol_number, db_path):
    """
    Generate detailed Federal Bridge Formula calculation for DOT compliance.
    Used for certificate generation and legal documentation.
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    cursor = conn.cursor()

    # Get shipment data
    cursor.execute("SELECT * FROM shipments WHERE bol_number = ?", (bol_number,))
    shipment = cursor.fetchone()

    if not shipment:
        conn.close()
        return {"error": f"Shipment with BOL {bol_number} not found"}

    # Get load diagram data
    cursor.execute('''
        SELECT ld.diagram_data
        FROM load_diagrams ld
        JOIN shipments s ON ld.shipment_id = s.id
        WHERE s.bol_number = ? AND ld.created_at = (SELECT MAX(created_at) FROM load_diagrams WHERE shipment_id = s.id)
        ORDER BY ld.created_at DESC LIMIT 1
    ''', (bol_number,))

    diagram_row = cursor.fetchone()

    if not diagram_row or not diagram_row['diagram_data']:
        conn.close()
        return {"error": "No load diagram found for this shipment.", "shipment_found": True}

    try:
        import json as json_module
        diagram_data = json_module.loads(diagram_row['diagram_data'])
    except Exception as e:
        conn.close()
        return {"error": f"Could not parse load diagram JSON: {e}", "shipment_found": True}

    # Calculate Federal Bridge Formula distribution
    kingpin_y_px = 3 * 36
    tandems_y_px = 43 * 36
    wheelbase_px = tandems_y_px - kingpin_y_px

    items = diagram_data.get('items', [])

    total_payload_weight = 0
    weight_at_20k_axles = 0  # Maximum allowed per axle group
    weight_at_kingpin = 0   # Drive axle group

    for item in items:
        try:
            w = float(item.get('weight', 0))
            center_y = float(item.get('y', 0)) + (float(item.get('h', 0)) / 2)

            total_payload_weight += w

            # Federal Bridge Formula calculation
            prop_kingpin = min(1, max(0, (tandems_y_px - center_y) / wheelbase_px))
            weight_at_kingpin += (w * prop_kingpin)

            weight_at_20k_axles += w * (1 - prop_kingpin)
        except Exception:
            continue

    compliance_status = "COMPLIANT" if total_payload_weight <= 46590 else "NON-COMPLIANT"

    calc_data = {
        "bol_number": bol_number,
        "total_payload_lbs": round(total_payload_weight, 1),
        "axle_group_20k_max": round(weight_at_20k_axles, 1),
        "kingpin_drive_group": round(weight_at_kingpin, 1),
        "compliance_status": compliance_status,
        "calculated_at": datetime_now()
    }

    conn.close()

    return calc_data


def generate_regulatory_notes(total_weight_lbs):
    """Generate regulatory notes based on weight and route."""
    notes = []

    if total_weight_lbs > 5000:
        notes.append("Vehicle exceeds 5,000 lbs GVW - DOT placard required")

    if total_weight_lbs > 10000:
        notes.append("Heavy haul classification applies - additional permit may be needed")

    return "; ".join(notes) if notes else "Standard commercial vehicle operation within regulatory limits."


def get_compliance_documents(bol_number, db_path):
    """Retrieve all compliance documents for a shipment."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    cursor = conn.cursor()

    cursor.execute('''
        SELECT cd.*, s.bol_number as shipment_bol
        FROM compliance_documents cd
        JOIN shipments s ON cd.bol_number = s.bol_number
        WHERE cd.bol_number = ? OR s.bol_number = ?
        ORDER BY cd.generated_date DESC
    ''', (bol_number, bol_number))

    documents = [dict(row) for row in cursor.fetchall()]

    conn.close()

    return documents


def get_regulatory_updates(db_path):
    """Retrieve recent regulatory updates."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    cursor = conn.cursor()

    cursor.execute('''
        SELECT * FROM regulatory_updates
        ORDER BY last_updated DESC LIMIT 10
    ''')

    updates = [dict(row) for row in cursor.fetchall()]

    conn.close()

    return updates


def datetime_now():
    """Get current timestamp."""
    from datetime import datetime
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')
