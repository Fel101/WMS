import json
import math
import re

from load_diagram_profiles import (
    PACKING_RULE_VERSION,
    PROFILE_REVISION,
    enrich_load_items,
    get_transport_profile,
)


def _quantity_key(item):
    sku = str(item.get('sku') or '').strip().upper()
    if sku:
        return f'sku:{sku}'
    name = ' '.join(
        str(
            item.get('master_name') or
            item.get('item_name') or
            item.get('name') or ''
        ).strip().lower().split()
    )
    return f'name:{name}'


def _number(value, default=0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _positive_int(value, default=1):
    number = _number(value, None)
    if number is None or number < 1 or not number.is_integer():
        return default
    return int(number)


def _decode_diagram_data(value):
    try:
        data = json.loads(value or '{}')
    except (TypeError, ValueError):
        data = {}
    return data if isinstance(data, dict) else {}


def _row_value(row, key, default=None):
    try:
        value = row[key]
    except (KeyError, TypeError, IndexError):
        return default
    return default if value is None else value


def _position_classes(position):
    return set(str(position.get('cls') or '').split())


def calculate_axle_summary(positions):
    """Calculate the same cargo-only axle estimate used by the editor."""
    total_weight = 0.0
    weighted_y_sum = 0.0
    drive_weight = 0.0
    tandem_weight = 0.0
    kingpin_y_px = 3 * 36
    tandem_y_px = 43 * 36
    wheelbase_px = tandem_y_px - kingpin_y_px

    for position in positions if isinstance(positions, list) else []:
        if 'item-strap' in _position_classes(position):
            continue
        weight = _number(position.get('weight'))
        if weight <= 0:
            continue
        center_y_px = (
            _number(position.get('y')) +
            (_number(position.get('h')) / 2)
        )
        tandem_ratio = (center_y_px - kingpin_y_px) / wheelbase_px
        item_tandem_weight = weight * tandem_ratio
        total_weight += weight
        weighted_y_sum += weight * center_y_px
        tandem_weight += item_tandem_weight
        drive_weight += weight - item_tandem_weight

    if total_weight <= 0:
        return {
            'total_weight_lbs': 0,
            'cg_feet_from_nose': 0,
            'drive_weight_lbs': 0,
            'tandem_weight_lbs': 0,
            'status': 'No weighted cargo',
            'status_key': 'empty',
        }

    if total_weight > 45000:
        status = 'Overweight (> 45,000 lb)'
        status_key = 'error'
    elif tandem_weight > 22500:
        status = 'Heavy on tandems (> 22,500 lb cargo)'
        status_key = 'warning'
    elif drive_weight > 22500:
        status = 'Heavy on drives (> 22,500 lb cargo)'
        status_key = 'warning'
    else:
        status = 'DOT cargo estimate compliant'
        status_key = 'ready'

    return {
        'total_weight_lbs': round(total_weight),
        'cg_feet_from_nose': round(
            (weighted_y_sum / total_weight) / 36,
            1,
        ),
        'drive_weight_lbs': round(drive_weight),
        'tandem_weight_lbs': round(tandem_weight),
        'status': status,
        'status_key': status_key,
    }


def _position_label(position):
    return str(
        position.get('display_name') or
        position.get('name') or
        position.get('item_name') or
        'Unlabeled equipment'
    ).strip()


def _loading_sequence(positions):
    cargo = [
        position for position in positions
        if 'item-strap' not in _position_classes(position)
    ]
    cargo.sort(key=lambda item: (
        _number(item.get('y')),
        _number(item.get('x')),
        0 if item.get('stack_position') == 'bottom' else 1,
    ))

    grouped_rows = []
    for position in cargo:
        y = _number(position.get('y'))
        if not grouped_rows or abs(y - grouped_rows[-1]['anchor_y']) > 6:
            grouped_rows.append({'anchor_y': y, 'items': []})
        grouped_rows[-1]['items'].append(position)

    sequence = []
    for number, row in enumerate(grouped_rows, start=1):
        parts = []
        by_label = {}
        for position in row['items']:
            label = _position_label(position)
            key = label.casefold()
            quantity = max(1, int(_number(position.get('unit_count'), 1)))
            if key not in by_label:
                part = {
                    'label': label,
                    'quantity': 0,
                    'instructional': bool(position.get('instructional')),
                }
                by_label[key] = part
                parts.append(part)
            by_label[key]['quantity'] += quantity
        for part in parts:
            label_has_quantity = bool(re.match(
                r'^\s*\d+\s*(?:[x×]\s*|\b)',
                part['label'],
                re.IGNORECASE,
            ))
            part['display_text'] = (
                f"{part['quantity']} × {part['label']}"
                if part['quantity'] > 1 and not label_has_quantity
                else part['label']
            )
        sequence.append({
            'number': number,
            'feet_from_nose': round(row['anchor_y'] / 36, 1),
            'parts': parts,
            'weight_lbs': round(sum(
                _number(position.get('weight'))
                for position in row['items']
            )),
        })
    return sequence


_LEGEND_CLASSES = (
    ('item-generic', 'Cargo'),
    ('item-strap', 'Load strap'),
)


def build_loader_print_summary(shipment, data, version_status):
    """Build a safe, deterministic loader handoff from saved diagram data."""
    data = data if isinstance(data, dict) else {}
    positions = [
        position for position in data.get('items', [])
        if isinstance(position, dict)
    ] if isinstance(data.get('items'), list) else []
    sequence = _loading_sequence(positions)
    sequence_by_row = {
        round(step['feet_from_nose'] * 36): step['number']
        for step in sequence
    }

    straps = []
    diagram_items = []
    for position in positions:
        item = dict(position)
        y = _number(item.get('y'))
        if 'item-strap' in _position_classes(item):
            straps.append({
                'feet_from_nose': round(
                    (y + (_number(item.get('h')) / 2)) / 36,
                    1,
                ),
                'label': _position_label(item),
            })
        else:
            nearest_row = min(
                sequence_by_row,
                key=lambda row_y: abs(row_y - y),
                default=None,
            )
            item['loading_step'] = (
                sequence_by_row.get(nearest_row)
                if nearest_row is not None and abs(nearest_row - y) <= 6
                else None
            )
        diagram_items.append(item)

    instructions = []
    seen_instructions = set()
    shipment_notes = str(_row_value(shipment, 'shipment_notes', '') or '')
    for instruction in re.split(r'\s*(?:\||[\r\n]+)\s*', shipment_notes):
        instruction = instruction.strip()
        key = instruction.casefold()
        if instruction and key not in seen_instructions:
            instructions.append(instruction)
            seen_instructions.add(key)
    for position in positions:
        callout = str(position.get('callout_text') or '').strip()
        key = callout.casefold()
        if callout and key not in seen_instructions:
            instructions.append(callout)
            seen_instructions.add(key)
    for instruction in data.get('load_instructions', []):
        if not isinstance(instruction, dict):
            continue
        text = str(
            instruction.get('source_text') or
            instruction.get('item_name') or ''
        ).strip()
        key = text.casefold()
        if text and key not in seen_instructions:
            instructions.append(text)
            seen_instructions.add(key)

    present_classes = set().union(*(
        _position_classes(position) for position in positions
    )) if positions else set()
    legend = [
        {'css_class': css_class, 'label': label}
        for css_class, label in _LEGEND_CLASSES
        if css_class in present_classes
    ]
    if straps:
        legend.append({'css_class': 'item-strap', 'label': 'Load strap'})

    confidence = str(
        data.get('confidence_status') or 'Needs manual review'
    )
    is_confident = confidence in {
        'Verified reference match',
        'Validated material pattern',
    }
    is_current = bool((version_status or {}).get('is_current'))

    return {
        'bol_number': _row_value(shipment, 'bol_number', '') or 'Not assigned',
        'route_code': _row_value(shipment, 'route_code', '') or 'Unassigned',
        'bol_weight_lbs': round(_number(
            _row_value(shipment, 'shipment_total_weight_lbs', 0)
        )),
        'confidence_status': confidence,
        'readiness_status': (
            'Ready for warehouse use'
            if is_confident and is_current
            else 'Manual review required'
        ),
        'readiness_key': (
            'ready' if is_confident and is_current else 'review'
        ),
        'version_message': (version_status or {}).get('message', ''),
        'axles': calculate_axle_summary(positions),
        'loading_sequence': sequence,
        'straps': straps,
        'instructions': instructions,
        'legend': legend,
        'diagram_items': diagram_items,
    }


def get_diagram_version_status(data):
    """Compare saved diagram metadata with the current server-owned rules."""
    data = data if isinstance(data, dict) else {}
    saved_packing = str(data.get('packing_rule_version') or '').strip()
    saved_profiles = str(data.get('profile_revision') or '').strip()
    current = {
        'packing_rule_version': PACKING_RULE_VERSION,
        'profile_revision': PROFILE_REVISION,
    }

    if not saved_packing or not saved_profiles:
        return {
            **current,
            'saved_packing_rule_version': saved_packing or None,
            'saved_profile_revision': saved_profiles or None,
            'status': 'legacy',
            'is_current': False,
            'message': (
                'This diagram predates rule-version tracking and should be '
                'regenerated before warehouse use.'
            ),
        }

    changes = []
    if saved_packing != PACKING_RULE_VERSION:
        changes.append('packing rules')
    if saved_profiles != PROFILE_REVISION:
        changes.append('material profiles')
    if changes:
        return {
            **current,
            'saved_packing_rule_version': saved_packing,
            'saved_profile_revision': saved_profiles,
            'status': 'outdated',
            'is_current': False,
            'message': (
                f"This diagram uses older {' and '.join(changes)} and should "
                'be regenerated before warehouse use.'
            ),
        }
    return {
        **current,
        'saved_packing_rule_version': saved_packing,
        'saved_profile_revision': saved_profiles,
        'status': 'current',
        'is_current': True,
        'message': 'This diagram uses the current packing rules and material profiles.',
    }


HARD_VALIDATION_FINDINGS = frozenset({
    'invalid_payload',
    'quantity',
    'instruction',
    'weight',
    'item_weight',
    'bounds',
    'stack_limit',
    'strap',
})

VALIDATION_FINDING_MESSAGES = {
    'invalid_payload': 'The diagram contains malformed placement data.',
    'quantity': 'Diagram material quantities do not match the shipment.',
    'instruction': 'Required diagram accessories are missing or do not match.',
    'weight': 'Diagram weight does not match the BOL weight.',
    'item_weight': 'One or more material weights do not match the shipment.',
    'bounds': 'One or more items extend outside the 102-inch by 53-foot trailer.',
    'stack_limit': 'One or more stacks exceed a verified material limit.',
    'strap': 'A required load strap is missing.',
    'missing_profile': 'One or more materials lack verified dimensional data.',
    'bol_weight_missing': 'The shipment has no BOL weight for comparison.',
    'manual_review': 'A manager review instruction applies to this shipment.',
}


class DiagramValidationError(ValueError):
    """Raised when a diagram fails an authoritative server-side safety check."""

    def __init__(self, findings):
        self.findings = tuple(findings)
        details = [
            VALIDATION_FINDING_MESSAGES.get(finding, finding)
            for finding in self.findings
        ]
        super().__init__(' '.join(details))


def evaluate_diagram_validation(
    shipment,
    items,
    positions,
    load_instructions=None,
):
    """Return server-owned confidence and validation findings for a diagram."""
    reference_match = None
    missing_profiles = [
        item for item in items
        if not item.get('diagram_instruction') and not item.get('transport_profile')
    ]

    findings = []
    if (
        not isinstance(positions, list) or
        any(not isinstance(position, dict) for position in positions)
    ):
        findings.append('invalid_payload')
    valid_positions = [
        position for position in positions
        if isinstance(position, dict)
    ] if isinstance(positions, list) else []

    cargo_positions = []
    for position in valid_positions:
        classes = set(str(position.get('cls') or '').split())
        if 'item-strap' not in classes:
            cargo_positions.append(position)

    expected_quantities = {}
    for item in items:
        if item.get('diagram_instruction'):
            continue
        key = _quantity_key(item)
        expected_quantities[key] = (
            expected_quantities.get(key, 0) + int(item.get('quantity') or 0)
        )

    placed_quantities = {}
    for position in cargo_positions:
        if position.get('instructional'):
            continue
        key = _quantity_key(position)
        placed_quantities[key] = (
            placed_quantities.get(key, 0) +
            _positive_int(position.get('unit_count'))
        )
    if placed_quantities != expected_quantities:
        findings.append('quantity')

    expected_instruction_quantities = {}
    for item in items:
        if not item.get('diagram_instruction'):
            continue
        key = _quantity_key(item)
        expected_instruction_quantities[key] = (
            expected_instruction_quantities.get(key, 0) +
            int(item.get('quantity') or 0)
        )
    placed_instruction_quantities = {}
    for position in cargo_positions:
        if not position.get('instructional'):
            continue
        key = _quantity_key(position)
        placed_instruction_quantities[key] = (
            placed_instruction_quantities.get(key, 0) +
            _positive_int(position.get('unit_count'))
        )
    if placed_instruction_quantities != expected_instruction_quantities:
        findings.append('instruction')

    expected_weight = _number(shipment['total_weight_lbs'])
    placed_weight = sum(_number(position.get('weight')) for position in cargo_positions)
    if expected_weight <= 0:
        findings.append('bol_weight_missing')
    elif abs(placed_weight - expected_weight) > 1:
        findings.append('weight')

    expected_material_weights = {}
    for item in items:
        if item.get('diagram_instruction'):
            continue
        key = _quantity_key(item)
        expected_material_weights[key] = (
            expected_material_weights.get(key, 0) +
            (
                _number(item.get('unit_weight_lbs')) *
                int(item.get('quantity') or 0)
            )
        )
    placed_material_weights = {}
    for position in cargo_positions:
        if position.get('instructional'):
            continue
        key = _quantity_key(position)
        placed_material_weights[key] = (
            placed_material_weights.get(key, 0) +
            _number(position.get('weight'))
        )
    if any(
        abs(placed_material_weights.get(key, 0) - expected_weight) > 1
        for key, expected_weight in expected_material_weights.items()
    ):
        findings.append('item_weight')

    for position in valid_positions:
        x = _number(position.get('x'), None)
        y = _number(position.get('y'), None)
        width = _number(position.get('w'), None)
        height = _number(position.get('h'), None)
        if (
            None in (x, y, width, height) or
            width <= 0 or height <= 0 or
            x < 0 or y < 0 or x + width > 306 or y + height > 1908
        ):
            findings.append('bounds')
            break

    if any(
        (get_transport_profile(position) or {}).get('stack_limit', 0) > 0 and
        _positive_int(position.get('stack_count')) >
        (get_transport_profile(position) or {}).get('stack_limit', 0)
        for position in cargo_positions
    ):
        findings.append('stack_limit')

    requires_strap = any(
        instruction.get('instruction_type') == 'restraint'
        for instruction in load_instructions or []
    )
    has_strap = any(
        'item-strap' in set(str(position.get('cls') or '').split())
        for position in valid_positions
    )
    if requires_strap and not has_strap:
        findings.append('strap')
    if any(
        instruction.get('instruction_type') == 'manual_review'
        for instruction in load_instructions or []
    ):
        findings.append('manual_review')

    if missing_profiles:
        findings.append('missing_profile')

    reference_name = reference_match['name'] if reference_match else None
    if missing_profiles:
        confidence_status = 'Missing dimensional data'
    elif findings:
        confidence_status = 'Needs manual review'
    elif reference_match:
        confidence_status = 'Verified reference match'
    else:
        confidence_status = 'Validated material pattern'
    return {
        'confidence_status': confidence_status,
        'reference_match': reference_name,
        'findings': tuple(dict.fromkeys(findings)),
        'hard_errors': tuple(
            finding for finding in dict.fromkeys(findings)
            if finding in HARD_VALIDATION_FINDINGS
        ),
    }


def classify_diagram_confidence(
    shipment,
    items,
    positions,
    load_instructions=None,
):
    """Compute saved confidence from server-known material and layout data."""
    result = evaluate_diagram_validation(
        shipment,
        items,
        positions,
        load_instructions,
    )
    return result['confidence_status'], result['reference_match']


class LoadDiagramService:
    def __init__(self, db):
        self.db = db

    def _load_instructions(self, shipment_id):
        table = self.db.execute(
            """
            SELECT 1 FROM sqlite_master
            WHERE type = 'table' AND name = 'shipment_load_instructions'
            """
        ).fetchone()
        if not table:
            return None
        return [
            dict(row) for row in self.db.execute(
                """
                SELECT instruction_type, sku, item_name, quantity,
                       unit_weight_lbs, placement_rule, render_on_diagram,
                       source_text, source_key, source_kind
                FROM shipment_load_instructions
                WHERE shipment_id = ?
                ORDER BY id
                """,
                (shipment_id,),
            ).fetchall()
        ]

    def get_editor_context(self, shipment_id):
        shipment = self.db.execute(
            'SELECT * FROM shipments WHERE id = ?', (shipment_id,)
        ).fetchone()
        if not shipment:
            return None

        items = self.db.execute(
            '''SELECT si.*, i.name AS master_name
               FROM shipment_items si
               LEFT JOIN inventory i ON si.sku = i.sku
               WHERE si.shipment_id = ? AND si.quantity > 0
               ORDER BY si.id''',
            (shipment_id,),
        ).fetchall()
        diagrams = self.list_diagrams(shipment_id)
        load_instructions = self._load_instructions(shipment_id)
        enriched_items = enrich_load_items(
            [dict(item) for item in items],
            shipment['notes'],
            load_instructions,
        )
        return {
            'shipment': shipment,
            'items': enriched_items,
            'existing_diagrams': diagrams,
            'reference_match': None,
            'load_instructions': load_instructions or [],
        }

    def save_diagram(self, shipment_id, form):
        shipment = self.db.execute(
            'SELECT * FROM shipments WHERE id = ?', (shipment_id,)
        ).fetchone()
        if not shipment:
            return None

        name = (
            form.get('diagram_name', '').strip()
            or f"Load Diagram - {shipment['route_code']}"
        )
        positions = []
        positions_json = form.get('positions_data')
        if positions_json:
            try:
                positions = json.loads(positions_json)
            except (TypeError, ValueError):
                pass

        shipment_items = self.db.execute(
            '''SELECT si.*, i.name AS master_name
               FROM shipment_items si
               LEFT JOIN inventory i ON si.sku = i.sku
               WHERE si.shipment_id = ? AND si.quantity > 0
               ORDER BY si.id''',
            (shipment_id,),
        ).fetchall()
        load_instructions = self._load_instructions(shipment_id)
        enriched_items = enrich_load_items(
            [dict(item) for item in shipment_items],
            shipment['notes'],
            load_instructions,
        )
        validation = evaluate_diagram_validation(
            shipment,
            enriched_items,
            positions,
            load_instructions,
        )
        if validation['hard_errors']:
            raise DiagramValidationError(validation['hard_errors'])
        confidence_status = validation['confidence_status']
        reference_match = validation['reference_match']

        diagram_data = json.dumps({
            'items': positions,
            'trailer_length': form.get('trailer_length', 53),
            'trailer_width': form.get('trailer_width', 8.5),
            'confidence_status': confidence_status,
            'reference_match': reference_match,
            'packing_rule_version': PACKING_RULE_VERSION,
            'profile_revision': PROFILE_REVISION,
            'load_instructions': load_instructions or [],
            'regenerated_from_diagram_id': self._regeneration_source_id(
                shipment_id,
                form.get('regenerated_from_diagram_id'),
            ),
        })
        try:
            cursor = self.db.execute(
                '''INSERT INTO load_diagrams
                   (shipment_id, name, description, diagram_data)
                   VALUES (?, ?, ?, ?)''',
                (shipment_id, name, '', diagram_data),
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return cursor.lastrowid

    def _regeneration_source_id(self, shipment_id, value):
        try:
            diagram_id = int(value)
        except (TypeError, ValueError):
            return None
        row = self.db.execute(
            '''SELECT id FROM load_diagrams
               WHERE id = ? AND shipment_id = ?''',
            (diagram_id, shipment_id),
        ).fetchone()
        return row['id'] if row else None

    def list_diagrams(self, shipment_id):
        rows = self.db.execute(
            '''SELECT * FROM load_diagrams
               WHERE shipment_id = ?
               ORDER BY id DESC''',
            (shipment_id,),
        ).fetchall()
        diagrams = []
        for row in rows:
            diagram = dict(row)
            data = _decode_diagram_data(diagram.get('diagram_data'))
            diagram['version_status'] = get_diagram_version_status(data)
            diagram['packing_rule_version'] = data.get('packing_rule_version')
            diagram['profile_revision'] = data.get('profile_revision')
            diagrams.append(diagram)
        return diagrams

    def get_diagram(self, diagram_id):
        diagram = self.db.execute(
            '''SELECT ld.*, s.route_code, s.bol_number,
                      s.total_weight_lbs AS shipment_total_weight_lbs,
                      s.notes AS shipment_notes
               FROM load_diagrams ld
               JOIN shipments s ON ld.shipment_id = s.id
               WHERE ld.id = ?''',
            (diagram_id,),
        ).fetchone()
        if not diagram:
            return None
        data = _decode_diagram_data(diagram['diagram_data'])
        version_status = get_diagram_version_status(data)
        view_data = dict(data)
        if 'load_instructions' not in view_data:
            view_data['load_instructions'] = (
                self._load_instructions(diagram['shipment_id']) or []
            )
        return {
            'diagram': diagram,
            'data': view_data,
            'version_status': version_status,
            'loader_print_summary': build_loader_print_summary(
                diagram,
                view_data,
                version_status,
            ),
        }

    def delete_diagram(self, diagram_id):
        diagram = self.db.execute(
            'SELECT shipment_id FROM load_diagrams WHERE id = ?', (diagram_id,)
        ).fetchone()
        if not diagram:
            return None

        try:
            self.db.execute('DELETE FROM load_diagrams WHERE id = ?', (diagram_id,))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return diagram['shipment_id']
