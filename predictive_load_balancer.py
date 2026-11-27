"""Predictive load-distribution simulation helpers."""

import json
import random
import sqlite3


SIMULATION_RUNS = 100
TRAILER_LENGTH_PX = 53 * 36
KINGPIN_Y_PX = 3 * 36
TANDEMS_Y_PX = 43 * 36
WHEELBASE_PX = TANDEMS_Y_PX - KINGPIN_Y_PX


def _as_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _item_axle_weights(item, y_offset=0.0):
    """Estimate cargo supported by the drive and tandem groups."""
    weight = max(0.0, _as_float(item.get("weight")))
    center_y = _as_float(item.get("y")) + (_as_float(item.get("h")) / 2) + y_offset
    tandem_ratio = min(1.0, max(0.0, (center_y - KINGPIN_Y_PX) / WHEELBASE_PX))
    tandem_weight = weight * tandem_ratio
    return weight - tandem_weight, tandem_weight, weight


def run_load_simulation(diagram_id, db_path, vehicle_type="standard"):
    """Run 100 small position variations and return the best-balanced result."""
    if vehicle_type not in {"standard", "short_deck", "long_truck"}:
        return {"error": "Unsupported vehicle type"}

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        diagram = conn.execute(
            """
            SELECT ld.id AS diagram_id, ld.shipment_id, s.bol_number, ld.diagram_data
            FROM load_diagrams ld
            JOIN shipments s ON s.id = ld.shipment_id
            WHERE ld.id = ?
            """,
            (diagram_id,),
        ).fetchone()
        if not diagram:
            return {"error": f"Load diagram ID {diagram_id} not found"}

        try:
            diagram_data = json.loads(diagram["diagram_data"] or "{}")
        except (TypeError, json.JSONDecodeError) as exc:
            return {"error": f"Could not parse load diagram JSON: {exc}"}

        items = diagram_data.get("items")
        if not isinstance(items, list) or not items:
            return {"error": "Load diagram has no positioned items"}

        simulations = []
        for simulation_id in range(SIMULATION_RUNS):
            drive_weight = 0.0
            tandem_weight = 0.0
            total_payload = 0.0
            scenario_items = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                y_offset = random.uniform(-2, 2)
                drive, tandem, weight = _item_axle_weights(item, y_offset)
                drive_weight += drive
                tandem_weight += tandem
                total_payload += weight
                scenario_items.append({
                    "sku": item.get("sku"),
                    "name": item.get("name") or item.get("item_name"),
                    "x": round(_as_float(item.get("x")), 1),
                    "y": round(min(TRAILER_LENGTH_PX, max(0.0, _as_float(item.get("y")) + y_offset)), 1),
                    "weight_lbs": round(weight, 1),
                })

            balance_variance = abs(drive_weight - tandem_weight)
            simulations.append({
                "simulation_id": simulation_id,
                "total_payload_lbs": round(total_payload, 1),
                "kingpin_group_lbs": round(drive_weight, 1),
                "tandem_axles_lbs": round(tandem_weight, 1),
                "load_balance_variance": round(balance_variance, 2),
                "scenario": scenario_items,
            })

        best = min(simulations, key=lambda result: result["load_balance_variance"])
        recommended_scenario = best.pop("scenario")
        return {
            "diagram_id": diagram_id,
            "shipments_bol_number": diagram["bol_number"],
            "vehicle_type": vehicle_type,
            "total_simulations_run": SIMULATION_RUNS,
            "best_simulation_results": best,
            "recommended_scenario_json": recommended_scenario,
            "recommendation_summary": generate_recommendation(best),
        }
    finally:
        conn.close()


def calculate_variance(values):
    """Calculate sample variance for callers that use the legacy helper."""
    if len(values) < 2:
        return 0
    mean = sum(values) / len(values)
    return sum((value - mean) ** 2 for value in values) / (len(values) - 1)


def generate_recommendation(result):
    """Return concise, data-derived load observations."""
    recommendations = []
    if result["total_payload_lbs"] > 46590:
        recommendations.append("Warning: total payload exceeds 46,590 lbs")
    else:
        recommendations.append("Total payload is within the configured limit")
    if result["kingpin_group_lbs"] > 17500:
        recommendations.append("Warning: drive axle cargo estimate exceeds 17,500 lbs")
    if result["tandem_axles_lbs"] > 24000:
        recommendations.append("Warning: tandem axle cargo estimate exceeds 24,000 lbs")
    recommendations.append(
        f"Estimated axle-group difference: {result['load_balance_variance']:.1f} lbs"
    )
    return recommendations


def get_compliance_history(bol_number, db_path):
    """Retrieve compliance score history for a shipment."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT * FROM compliance_history
            WHERE bol_number = ?
            ORDER BY created_at DESC, id DESC LIMIT 10
            """,
            (bol_number,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()
