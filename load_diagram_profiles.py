"""Central material transport profiles and structured load instructions."""

from copy import deepcopy
import hashlib
import json
import re


PX_PER_INCH = 3
PACKING_RULE_VERSION = "ld-pack-1.1.0"


def _profile(
    item_type,
    css_class,
    width_in,
    length_in,
    *,
    max_across=1,
    stack_limit=1,
    reference,
    **extra,
):
    profile = {
        "type": item_type,
        "css_class": css_class,
        "width_in": width_in,
        "length_in": length_in,
        "width_px": round(width_in * PX_PER_INCH),
        "length_px": round(length_in * PX_PER_INCH),
        "max_across": max_across,
        "stack_limit": stack_limit,
        "status": "verified_reference",
        "reference": reference,
    }
    profile.update(extra)
    return profile


TRANSPORT_PROFILES = {
    "DEMO-PALLET": _profile("pallet", "item-generic", 40, 48, reference="Fictional demo dimensions"),
    "DEMO-CRATE": _profile("crate", "item-generic", 36, 48, reference="Fictional demo dimensions"),
    "LOAD-DOLLY-STACK": _profile("accessory", "item-generic", 24, 30, reference="Example accessory dimensions"),
    "LOAD-LADDER": _profile("accessory", "item-generic", 20, 72, reference="Example accessory dimensions"),
}


def _build_profile_revision():
    """Return a stable revision that changes with verified profile data."""
    payload = {
        "profiles": TRANSPORT_PROFILES,
    }
    serialized = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"ld-profiles-{hashlib.sha256(serialized).hexdigest()[:12]}"


PROFILE_REVISION = _build_profile_revision()


def get_transport_profile(item):
    """Return dimensions configured for this SKU."""
    sku = str(item.get("sku") or "").strip().upper()
    return deepcopy(TRANSPORT_PROFILES.get(sku))


def parse_structured_load_instructions(notes):
    """Convert known BOL prose into durable operational instruction records."""
    instructions = []
    source = str(notes or "")
    dolly_counts = {}
    dolly_pattern = re.compile(
        r"DOLL(?:Y|IE(?:S)?)\s*(?:STACK\s*)?\((\d+)\)(?:\s*[X×]\s*(\d+))?",
        re.IGNORECASE,
    )
    for match in dolly_pattern.finditer(source):
        stack_size = max(1, int(match.group(1)))
        stack_count = max(1, int(match.group(2) or 1))
        dolly_counts[stack_size] = dolly_counts.get(stack_size, 0) + stack_count
    for stack_size, stack_count in sorted(dolly_counts.items()):
        instructions.append({
            "instruction_type": "accessory",
            "sku": "LOAD-DOLLY-STACK",
            "item_name": f"Dolly Stack ({stack_size})",
            "quantity": stack_count,
            "unit_weight_lbs": 0,
            "placement_rule": None,
            "render_on_diagram": True,
            "source_text": f"DOLLY STACK ({stack_size}) × {stack_count}",
            "source_key": f"accessory:dolly-stack:{stack_size}",
        })

    ladder_count = sum(
        max(1, int(match.group(1)))
        for match in re.finditer(r"LADDER\s*\((\d+)\)", source, re.IGNORECASE)
    )
    if ladder_count:
        instructions.append({
            "instruction_type": "accessory",
            "sku": "LOAD-LADDER",
            "item_name": "Ladder",
            "quantity": ladder_count,
            "unit_weight_lbs": 0,
            "placement_rule": None,
            "render_on_diagram": True,
            "source_text": f"LADDER × {ladder_count}",
            "source_key": "accessory:ladder",
        })

    if re.search(r"SECURE\s+LOAD\s+WITH\s+A\s+STRAP", source, re.IGNORECASE):
        instructions.append({
            "instruction_type": "restraint",
            "sku": "LOAD-STRAP",
            "item_name": "Load Strap",
            "placement_rule": "across_load",
            "source_text": "SECURE LOAD WITH A STRAP",
            "source_key": "restraint:load-strap",
            "quantity": 1,
            "unit_weight_lbs": 0,
            "render_on_diagram": False,
        })
    return instructions


def parse_structured_load_accessories(notes):
    """Compatibility view of structured items that consume trailer space."""
    accessories = []
    for instruction in parse_structured_load_instructions(notes):
        if not instruction.get("render_on_diagram"):
            continue
        accessories.append({
            "sku": instruction["sku"],
            "item_name": instruction["item_name"],
            "master_name": instruction["item_name"],
            "quantity": instruction["quantity"],
            "unit_weight_lbs": instruction["unit_weight_lbs"],
            "crate_color": None,
            "diagram_instruction": True,
            "instruction_source": "shipment_notes",
            "placement_rule": instruction["placement_rule"],
        })
    return accessories


def enrich_load_items(items, notes="", structured_instructions=None):
    """Attach profiles and persisted or compatibility load accessories."""
    if structured_instructions is None:
        accessories = parse_structured_load_accessories(notes)
    else:
        accessories = []
        for source in structured_instructions:
            instruction = dict(source)
            if not instruction.get("render_on_diagram"):
                continue
            accessories.append({
                "sku": instruction.get("sku"),
                "item_name": instruction.get("item_name"),
                "master_name": instruction.get("item_name"),
                "quantity": instruction.get("quantity", 1),
                "unit_weight_lbs": instruction.get("unit_weight_lbs", 0),
                "crate_color": None,
                "diagram_instruction": True,
                "instruction_source": instruction.get(
                    "source_kind", "structured_record"
                ),
                "placement_rule": instruction.get("placement_rule"),
            })
    enriched = []
    for source_item in [*items, *accessories]:
        item = dict(source_item)
        item["transport_profile"] = get_transport_profile(item)
        enriched.append(item)
    return enriched
