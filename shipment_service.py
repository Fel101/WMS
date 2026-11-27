import json

from load_diagram_profiles import parse_structured_load_instructions


ALLOWED_STATUS_TRANSITIONS = {
    'pending': {'picked_up', 'cancelled'},
    'draft': {'picked_up', 'cancelled'},
    'picked_up': {'in_transit', 'delivered', 'returned'},
    'in_transit': {'delivered', 'returned'},
    'delivered': {'received', 'returned'},
    'received': {'returned'},
    'returned': set(),
    'cancelled': set(),
}


def allocate_bulk_shipment_items(master_items, num_trucks):
    """Split freight in descending unit-weight order among the lightest trucks."""
    num_trucks = max(1, int(num_trucks or 1))
    allocations = [{} for _ in range(num_trucks)]
    total_weights = [0.0] * num_trucks
    total_units = [0] * num_trucks
    ordered_items = sorted(
        enumerate(master_items),
        key=lambda entry: float(entry[1].get('weight') or 0),
        reverse=True,
    )
    for line_index, item in ordered_items:
        weight = float(item.get('weight') or 0)
        for _ in range(max(0, int(item.get('qty') or 0))):
            truck = min(
                range(num_trucks),
                key=lambda index: (total_weights[index], total_units[index], index),
            )
            entry = allocations[truck].setdefault(line_index, {**item, 'qty': 0, 'weight': weight})
            entry['qty'] += 1
            total_weights[truck] += weight
            total_units[truck] += 1
    return [list(allocation.values()) for allocation in allocations]


class ShipmentService:
    def __init__(self, db):
        self.db = db

    def _has_load_instruction_table(self):
        return self.db.execute(
            """
            SELECT 1 FROM sqlite_master
            WHERE type = 'table' AND name = 'shipment_load_instructions'
            """
        ).fetchone() is not None

    def _sync_load_instructions(self, shipment_id, notes):
        if not self._has_load_instruction_table():
            return
        self.db.execute(
            """
            DELETE FROM shipment_load_instructions
            WHERE shipment_id = ? AND source_kind = 'shipment_notes'
            """,
            (shipment_id,),
        )
        for instruction in parse_structured_load_instructions(notes):
            self.db.execute(
                """
                INSERT INTO shipment_load_instructions (
                    shipment_id, instruction_type, sku, item_name, quantity,
                    unit_weight_lbs, placement_rule, render_on_diagram,
                    source_text, source_key, source_kind
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'shipment_notes')
                """,
                (
                    shipment_id,
                    instruction["instruction_type"],
                    instruction.get("sku"),
                    instruction["item_name"],
                    instruction.get("quantity", 1),
                    instruction.get("unit_weight_lbs", 0),
                    instruction.get("placement_rule"),
                    1 if instruction.get("render_on_diagram") else 0,
                    instruction.get("source_text"),
                    instruction["source_key"],
                ),
            )

    def create_shipment(self, form):
        shipment_values = (
            form.get('bol_number', '').strip() or None,
            form.get('route_code', '').strip(),
            form.get('shipper_name', '').strip(),
            form.get(
                'shipper_address',
                '',
            ).strip(),
            form.get('shipper_contact', '').strip(),
            form.get('consignee_name', '').strip(),
            form.get('consignee_address', '').strip(),
            form.get('consignee_contact', '').strip(),
            form.get('pickup_date', '') or None,
            form.get('delivery_date', '') or None,
            form.get('trailer_number', '').strip() or None,
            form.get('seal_number', '').strip() or None,
            form.get('ss_truck', '').strip() or None,
            form.get('carrier', '').strip() or None,
            form.get('notes', '').strip() or None,
        )
        route_code = shipment_values[1]
        item_names = form.getlist('item_name[]')
        quantities = form.getlist('quantity[]')
        skus = form.getlist('sku[]')
        crate_colors = form.getlist('crate_color[]')
        submitted_weights = form.getlist('unit_weight[]')

        try:
            cursor = self.db.execute(
                '''INSERT INTO shipments
                   (bol_number, route_code, shipper_name, shipper_address, shipper_contact,
                    consignee_name, consignee_address, consignee_contact, pickup_date,
                    delivery_date, trailer_number, seal_number, ss_truck_number,
                    carrier_name, notes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                shipment_values,
            )
            shipment_id = cursor.lastrowid
            total_weight = 0

            for index, item_name in enumerate(item_names):
                name = item_name.strip()
                quantity = int(quantities[index]) if quantities[index] else 0
                sku = skus[index].strip() if index < len(skus) and skus[index] else None
                crate_color = (
                    crate_colors[index].strip()
                    if index < len(crate_colors) and crate_colors[index]
                    else None
                )
                weight_key = f'unit_weight_{index}'
                if weight_key in form:
                    raw_weight = form.get(weight_key, 0)
                elif index < len(submitted_weights):
                    raw_weight = submitted_weights[index]
                else:
                    raw_weight = 0
                unit_weight = float(raw_weight or 0)
                if not unit_weight:
                    inventory_item = self.db.execute(
                        'SELECT unit_weight_lbs FROM inventory WHERE sku = ?', (sku,)
                    ).fetchone()
                    unit_weight = (
                        inventory_item['unit_weight_lbs']
                        if inventory_item and inventory_item['unit_weight_lbs']
                        else 0
                    )

                line_total = quantity * unit_weight
                total_weight += line_total
                self.db.execute(
                    '''INSERT INTO shipment_items
                       (shipment_id, sku, item_name, quantity, unit_weight_lbs,
                        line_total_lbs, crate_color)
                       VALUES (?, ?, ?, ?, ?, ?, ?)''',
                    (
                        shipment_id, sku, name, quantity, unit_weight,
                        line_total, crate_color,
                    ),
                )

                if sku and quantity > 0:
                    self.db.execute(
                        '''UPDATE inventory
                           SET quantity_in_stock = MAX(0, quantity_in_stock - ?)
                           WHERE sku = ?''',
                        (quantity, sku),
                    )
                    self.db.execute(
                        '''INSERT INTO inventory_transactions
                           (sku, item_name, quantity_change, transaction_type,
                            shipment_id, notes)
                           VALUES (?, ?, ?, 'shipment_out', ?, ?)''',
                        (
                            sku, name, -quantity, shipment_id,
                            f'Shipped via {route_code}',
                        ),
                    )

            self.db.execute(
                'UPDATE shipments SET total_weight_lbs = ? WHERE id = ?',
                (total_weight, shipment_id),
            )
            self._sync_load_instructions(shipment_id, shipment_values[-1])
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

        return shipment_id

    def validate_pickup_readiness(self, shipment_id):
        issues = []
        shipment = self.db.execute('SELECT * FROM shipments WHERE id = ?', (shipment_id,)).fetchone()
        if not shipment:
            return {"ready": False, "issues": ["Shipment not found"], "details": {}}

        items = self.db.execute('SELECT * FROM shipment_items WHERE shipment_id = ?', (shipment_id,)).fetchall()
        if not items:
            issues.append("No shipment items are attached to this BOL")

        missing_weights = [
            item['item_name'] for item in items
            if not item['unit_weight_lbs'] or float(item['unit_weight_lbs']) <= 0
        ]
        if missing_weights:
            issues.append(f"{len(missing_weights)} shipment item(s) are missing unit weight")

        diagram = self.db.execute('''
            SELECT * FROM load_diagrams
            WHERE shipment_id = ?
            ORDER BY created_at DESC, id DESC
            LIMIT 1
        ''', (shipment_id,)).fetchone()
        if not diagram or not diagram['diagram_data']:
            issues.append("No load diagram exists for this shipment")
            return {
                "ready": False,
                "issues": issues,
                "details": {"missing_weights": missing_weights, "has_load_diagram": False}
            }

        try:
            diagram_data = json.loads(diagram['diagram_data'])
            diagram_items = diagram_data.get('items', [])
        except Exception as e:
            issues.append(f"Load diagram JSON is invalid: {e}")
            diagram_items = []

        if not diagram_items:
            issues.append("Load diagram has no positioned items")

        total_weight = 0
        cargo_on_drives = 0
        cargo_on_tandems = 0
        out_of_bounds_items = []
        invalid_position_items = []
        diagram_quantities = {}
        kingpin_y_px = 3 * 36
        tandems_y_px = 43 * 36
        wheelbase_px = tandems_y_px - kingpin_y_px

        for item in diagram_items:
            try:
                weight = float(item.get('weight') or 0)
                x = float(item.get('x') or 0)
                y = float(item.get('y') or 0)
                width = float(item.get('w') or 0)
                height = float(item.get('h') or 0)
            except (TypeError, ValueError):
                invalid_position_items.append(item.get('name') or 'Unknown item')
                continue

            if x < 0 or y < 0 or x + width > 306 or y + height > 1908:
                out_of_bounds_items.append(item.get('name') or 'Unknown item')

            if weight <= 0:
                continue

            sku = str(item.get('sku') or '').strip().upper()
            name = ' '.join(str(item.get('name') or '').strip().lower().split())
            quantity_key = f"sku:{sku}" if sku else f"name:{name}"
            try:
                unit_count = int(item.get('unit_count') or 1)
            except (TypeError, ValueError):
                unit_count = 1
            diagram_quantities[quantity_key] = (
                diagram_quantities.get(quantity_key, 0) + max(1, unit_count)
            )

            center_y_px = y + (height / 2)
            tandem_ratio = (center_y_px - kingpin_y_px) / wheelbase_px
            item_tandem_weight = weight * tandem_ratio
            item_drive_weight = weight - item_tandem_weight
            total_weight += weight
            cargo_on_tandems += item_tandem_weight
            cargo_on_drives += item_drive_weight

        max_payload = 45000
        max_cargo_per_axle_group = 22500
        if total_weight <= 0:
            issues.append("Load diagram does not include weight data")
        bol_weight = float(shipment['total_weight_lbs'] or 0)
        if total_weight > 0 and bol_weight > 0 and abs(total_weight - bol_weight) > 1:
            issues.append(
                f"Load diagram weight ({total_weight:,.0f} lbs) does not match "
                f"BOL weight ({bol_weight:,.0f} lbs)"
            )
        if invalid_position_items:
            issues.append(
                f"{len(invalid_position_items)} load diagram item(s) have invalid position data"
            )
        if out_of_bounds_items:
            issues.append(
                f"{len(out_of_bounds_items)} load diagram item(s) extend outside the 102-inch x 53-foot trailer"
            )

        expected_quantities = {}
        for shipment_item in items:
            sku = str(shipment_item['sku'] or '').strip().upper()
            name = ' '.join(str(shipment_item['item_name'] or '').strip().lower().split())
            sku_key = f"sku:{sku}" if sku else ''
            quantity_key = (
                sku_key if sku_key and sku_key in diagram_quantities
                else f"name:{name}"
            )
            expected_quantities[quantity_key] = (
                expected_quantities.get(quantity_key, 0) +
                int(shipment_item['quantity'] or 0)
            )
        weighted_diagram_items = []
        for item in diagram_items:
            try:
                if float(item.get('weight') or 0) > 0:
                    weighted_diagram_items.append(item)
            except (TypeError, ValueError):
                continue
        supports_quantity_reconciliation = bool(weighted_diagram_items) and all(
            'unit_count' in item for item in weighted_diagram_items
        )
        quantity_mismatches = []
        extra_quantity_keys = []
        if supports_quantity_reconciliation:
            quantity_mismatches = [
                key for key, expected in expected_quantities.items()
                if diagram_quantities.get(key, 0) != expected
            ]
            extra_quantity_keys = [
                key for key in diagram_quantities
                if key not in expected_quantities
            ]
        if quantity_mismatches or extra_quantity_keys:
            issues.append(
                "Load diagram quantities do not match the BOL shipment items"
            )

        requires_strap = any(
            instruction["instruction_type"] == "restraint"
            for instruction in parse_structured_load_instructions(shipment["notes"])
        )
        has_strap = any(
            "item-strap" in str(item.get("cls") or "").split()
            for item in diagram_items
        )
        if requires_strap and not has_strap:
            issues.append("Load diagram is missing the required load strap")

        if total_weight > max_payload:
            issues.append(f"Total payload exceeds {max_payload:,} lbs")
        if cargo_on_drives > max_cargo_per_axle_group:
            issues.append(f"Drive axle cargo estimate exceeds {max_cargo_per_axle_group:,} lbs")
        if cargo_on_tandems > max_cargo_per_axle_group:
            issues.append(f"Tandem axle cargo estimate exceeds {max_cargo_per_axle_group:,} lbs")

        return {
            "ready": not issues,
            "issues": issues,
            "details": {
                "missing_weights": missing_weights,
                "has_load_diagram": bool(diagram),
                "load_diagram_id": diagram['id'] if diagram else None,
                "total_weight_lbs": round(total_weight, 1),
                "bol_weight_lbs": round(bol_weight, 1),
                "out_of_bounds_items": out_of_bounds_items,
                "quantity_mismatches": quantity_mismatches,
                "has_required_strap": has_strap if requires_strap else None,
                "drive_axle_cargo_lbs": round(cargo_on_drives, 1),
                "tandem_axle_cargo_lbs": round(cargo_on_tandems, 1),
                "max_payload_lbs": max_payload,
                "max_cargo_per_axle_group_lbs": max_cargo_per_axle_group,
            }
        }

    def get_shipment(self, shipment_id):
        return self.db.execute(
            'SELECT * FROM shipments WHERE id = ?', (shipment_id,)
        ).fetchone()

    def update_shipment(self, shipment_id, form):
        values = {
            'bol_number': form.get('bol_number', '').strip() or None,
            'route_code': form.get('route_code', '').strip(),
            'pickup_date': form.get('pickup_date', '') or None,
            'delivery_date': form.get('delivery_date', '') or None,
            'trailer_number': form.get('trailer_number', '').strip() or None,
            'seal_number': form.get('seal_number', '').strip() or None,
            'ss_truck': form.get('ss_truck', '').strip() or None,
            'carrier': form.get('carrier', '').strip() or None,
            'notes': form.get('notes', '').strip() or None,
            'consignee_name': form.get('consignee_name', '').strip() or None,
            'consignee_address': form.get('consignee_address', '').strip() or None,
            'consignee_contact': form.get('consignee_contact', '').strip() or None,
        }
        try:
            updated = self.db.execute(
                '''UPDATE shipments
                   SET bol_number=?, route_code=?, pickup_date=?, delivery_date=?,
                       trailer_number=?, seal_number=?, ss_truck_number=?, carrier_name=?, notes=?,
                       consignee_name=?, consignee_address=?, consignee_contact=?
                   WHERE id=?''',
                (*values.values(), shipment_id),
            )
            if updated.rowcount == 1:
                self._sync_load_instructions(shipment_id, values["notes"])
            self.db.commit()
            return updated.rowcount == 1
        except Exception:
            self.db.rollback()
            raise

    def receive_shipment(self, shipment_id, form, actor_username, audit_log):
        shipment = self.get_shipment(shipment_id)
        if not shipment:
            return {'status': 'not_found'}
        current_status = shipment['status'] or 'pending'
        if 'received' not in ALLOWED_STATUS_TRANSITIONS.get(current_status, set()):
            return {'status': 'invalid_transition', 'current_status': current_status}
        fields = (
            'received_date', 'condition_notes', 'discrepancies',
            'damage_report', 'wear_level', 'missing_parts', 'photo_evidence',
        )
        values = [form.get(field, '').strip() for field in fields]
        try:
            self.db.execute(
                '''INSERT INTO receiving_logs
                   (shipment_id, received_by, received_date, condition_notes, discrepancies,
                    damage_report, wear_level, missing_parts, photo_evidence)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (shipment_id, actor_username, *values),
            )
            self.db.execute(
                "UPDATE shipments SET status = 'received', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (shipment_id,),
            )
            audit_log(
                self.db, 'shipment.status_update', 'shipment', shipment_id,
                before=dict(shipment),
                after={'status': 'received', 'inventory_event_applied': False},
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return {'status': 'received'}

    def update_status(self, shipment_id, status, override_requested, override_reason, audit_log):
        shipment = self.db.execute(
            'SELECT * FROM shipments WHERE id = ?', (shipment_id,)
        ).fetchone()
        if not shipment:
            return {'status': 'not_found'}

        current_status = shipment['status'] or 'pending'
        if status not in ALLOWED_STATUS_TRANSITIONS.get(current_status, set()) and status != current_status:
            return {
                'status': 'invalid_transition',
                'current_status': current_status,
                'requested_status': status,
            }

        before = dict(shipment)
        pickup_readiness = None
        if status == 'picked_up':
            pickup_readiness = self.validate_pickup_readiness(shipment_id)
            if not pickup_readiness['ready']:
                if not override_requested:
                    return {'status': 'pickup_not_ready', 'readiness': pickup_readiness}
                if not override_reason:
                    return {'status': 'override_reason_required', 'readiness': pickup_readiness}
                audit_log(
                    self.db,
                    'shipment.pickup_compliance_override',
                    'shipment',
                    shipment_id,
                    before=before,
                    after={'reason': override_reason, 'readiness': pickup_readiness},
                )

        event_key = f'shipment:{shipment_id}:status:{status}'
        already_applied = self.db.execute(
            'SELECT id FROM inventory_transactions WHERE event_key = ? OR event_key LIKE ? LIMIT 1',
            (event_key, f'{event_key}:item:%'),
        ).fetchone() is not None
        if not already_applied:
            self._apply_status_inventory_event(shipment, status, event_key)

        self.db.execute(
            'UPDATE shipments SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?',
            (status, shipment_id),
        )
        audit_log(
            self.db,
            'shipment.status_update',
            'shipment',
            shipment_id,
            before=before,
            after={
                'status': status,
                'inventory_event_applied': not already_applied,
                'pickup_readiness': pickup_readiness,
                'override_reason': override_reason or None,
            },
        )
        self.db.commit()
        return {
            'status': 'updated',
            'inventory_event_applied': not already_applied,
            'pickup_readiness': pickup_readiness,
        }

    def delete_shipment(self, shipment_id, audit_log):
        shipment = self.db.execute(
            'SELECT * FROM shipments WHERE id = ?', (shipment_id,)
        ).fetchone()
        if not shipment:
            return {'status': 'not_found'}

        items = self.db.execute(
            'SELECT * FROM shipment_items WHERE shipment_id = ?', (shipment_id,)
        ).fetchall()
        before = {'shipment': dict(shipment), 'items': [dict(item) for item in items]}
        restored_items = []

        try:
            if shipment['status'] in ('picked_up', 'in_transit', 'delivered'):
                for item in items:
                    if not item['sku'] or int(item['quantity'] or 0) <= 0:
                        continue
                    updated = self.db.execute(
                        'UPDATE inventory SET quantity_in_stock = quantity_in_stock + ? WHERE sku = ?',
                        (item['quantity'], item['sku']),
                    )
                    if updated.rowcount != 1:
                        continue
                    self.db.execute(
                        """
                        INSERT INTO inventory_transactions
                        (sku, item_name, quantity_change, transaction_type, shipment_id, notes,
                         event_key)
                        VALUES (?, ?, ?, 'return_in', ?, ?, ?)
                        """,
                        (item['sku'], item['item_name'], item['quantity'], shipment_id,
                         'Deleted shipment - restored to stock',
                         f'shipment:{shipment_id}:delete:restore:{item["sku"]}'),
                    )
                    restored_items.append({'sku': item['sku'], 'quantity': item['quantity']})

            # material_receipts predates its foreign key and otherwise becomes orphaned.
            self.db.execute('DELETE FROM material_receipts WHERE shipment_id = ?', (shipment_id,))
            self.db.execute('DELETE FROM shipments WHERE id = ?', (shipment_id,))
            audit_log(
                self.db,
                'shipment.delete',
                'shipment',
                shipment_id,
                before=before,
                after={'deleted': True, 'restored_items': restored_items},
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return {'status': 'deleted', 'restored_items': restored_items}

    def _apply_status_inventory_event(self, shipment, status, event_key):
        shipment_id = shipment['id']
        items = self.db.execute(
            'SELECT * FROM shipment_items WHERE shipment_id = ?', (shipment_id,)
        ).fetchall()
        if status == 'picked_up':
            shipper = shipment['shipper_name'] or 'Warehouse'
            for item in items:
                item_event_key = f'{event_key}:item:{item["id"]}'
                if item['sku']:
                    self.db.execute(
                        'INSERT OR IGNORE INTO location_inventory (location_name, sku, quantity) VALUES (?, ?, 0)',
                        (shipper, item['sku']),
                    )
                    self.db.execute(
                        'UPDATE location_inventory SET quantity = quantity - ? WHERE location_name = ? AND sku = ?',
                        (item['quantity'], shipper, item['sku']),
                    )
                    self.db.execute(
                        """
                        INSERT INTO inventory_transactions
                        (sku, item_name, quantity_change, transaction_type, shipment_id, notes, event_key)
                        VALUES (?, ?, ?, 'transfer_out', ?, ?, ?)
                        """,
                        (item['sku'], item['item_name'], -item['quantity'], shipment_id,
                         f'Picked up from {shipper}', item_event_key),
                    )
        elif status == 'delivered':
            consignee = shipment['consignee_name'] or 'Unknown Location'
            for item in items:
                item_event_key = f'{event_key}:item:{item["id"]}'
                if item['sku']:
                    self.db.execute(
                        'INSERT OR IGNORE INTO location_inventory (location_name, sku, quantity) VALUES (?, ?, 0)',
                        (consignee, item['sku']),
                    )
                    self.db.execute(
                        'UPDATE location_inventory SET quantity = quantity + ? WHERE location_name = ? AND sku = ?',
                        (item['quantity'], consignee, item['sku']),
                    )
                    self.db.execute(
                        """
                        INSERT INTO inventory_transactions
                        (sku, item_name, quantity_change, transaction_type, shipment_id, notes, event_key)
                        VALUES (?, ?, ?, 'transfer_in', ?, ?, ?)
                        """,
                        (item['sku'], item['item_name'], item['quantity'], shipment_id,
                         f'Delivered to {consignee}', item_event_key),
                    )
        elif status == 'returned':
            for item in items:
                item_event_key = f'{event_key}:item:{item["id"]}'
                if item['sku']:
                    self.db.execute(
                        'UPDATE inventory SET quantity_in_stock = quantity_in_stock + ? WHERE sku = ?',
                        (item['quantity'], item['sku']),
                    )
                    self.db.execute(
                        """
                        INSERT INTO inventory_transactions
                        (sku, item_name, quantity_change, transaction_type, shipment_id, notes, event_key)
                        VALUES (?, ?, ?, 'return_in', ?, ?, ?)
                        """,
                        (item['sku'], item['item_name'], item['quantity'], shipment_id,
                         'Return from route', item_event_key),
                    )
