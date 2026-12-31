"""Headless structural validation for FE8U ROMs.

This checks ROM layout and pointers used by the randomizer. It cannot prove
gameplay correctness; an emulator playthrough is still needed for that.
"""

import argparse
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .fe8rom import (
    CHARACTER_TABLE_ADDR,
    CHAPTER_ASSET_TABLE,
    CHAPTER_DATA_TABLE,
    CHAPTER_INFO_SIZE,
    CLASS_COUNT,
    CLASS_TABLE_ADDR,
    ITEM_DATA_SIZE,
    ITEM_TABLE_ADDR,
    JINFO_SIZE,
    MAX_ROM_SIZE,
    MIN_ROM_SIZE,
    PINFO_SIZE,
    ROM_BASE,
    _U32,
    gba_pointer_offset,
)


@dataclass
class ValidationReport:
    errors: List[str] = field(default_factory=list)
    checks: Dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def validate_rom_data(data: bytearray) -> ValidationReport:
    """Validate ROM layout and event-related structures without writing."""
    report = ValidationReport()

    if len(data) < MIN_ROM_SIZE:
        report.errors.append(
            f"ROM is too small ({len(data):,} bytes; minimum {MIN_ROM_SIZE:,})")
        return report
    if len(data) > MAX_ROM_SIZE:
        report.errors.append(
            f"ROM is too large ({len(data):,} bytes; maximum {MAX_ROM_SIZE:,})")
        return report

    game_code = data[0xAC:0xB0].decode("ascii", errors="replace")
    if game_code != "BE8E":
        report.errors.append(f"Expected FE8U game code BE8E, found {game_code!r}")
        return report

    fixed_spans = (
        ("character table", CHARACTER_TABLE_ADDR, 255 * PINFO_SIZE),
        ("class table", CLASS_TABLE_ADDR, (CLASS_COUNT - 1) * JINFO_SIZE),
        ("item table", ITEM_TABLE_ADDR, 0xC0 * ITEM_DATA_SIZE),
        ("chapter data table", CHAPTER_DATA_TABLE, 35 * CHAPTER_INFO_SIZE),
        ("chapter asset pointer table", CHAPTER_ASSET_TABLE, 0x100 * 4),
    )
    for label, address, size in fixed_spans:
        offset = address - ROM_BASE
        if offset < 0 or offset + size > len(data):
            report.errors.append(
                f"{label} is outside the ROM (GBA address 0x{address:08X})")
    if report.errors:
        return report

    if len(data) > 0xBD:
        expected = (0xE7 - (sum(data[0xA0:0xBD]) & 0xFF)) & 0xFF
        if data[0xBD] != expected:
            report.errors.append(
                f"GBA header checksum mismatch (stored 0x{data[0xBD]:02X}, "
                f"expected 0x{expected:02X})")

    asset_offset = CHAPTER_ASSET_TABLE - ROM_BASE
    chapter_offset = CHAPTER_DATA_TABLE - ROM_BASE
    checked_assets = 0
    for chapter in range(35):
        record = chapter_offset + chapter * CHAPTER_INFO_SIZE
        for id_offset, label in ((0x74, "event"), (0x75, "world-map event")):
            asset_id = data[record + id_offset]
            pointer = _U32.unpack_from(data, asset_offset + asset_id * 4)[0]
            checked_assets += 1
            if pointer == 0:
                continue
            pointer_offset = gba_pointer_offset(
                data, pointer, 12 if label == "event" else 4)
            if pointer_offset is None:
                report.errors.append(
                    f"chapter {chapter} {label} pointer 0x{pointer:08X} "
                    "is unaligned or outside the ROM")
                continue
            if label == "event":
                section_pointer = _U32.unpack_from(data, pointer_offset + 8)[0]
                if section_pointer and gba_pointer_offset(data, section_pointer, 12) is None:
                    report.errors.append(
                        f"chapter {chapter} location-event pointer "
                        f"0x{section_pointer:08X} is unaligned or outside the ROM")

    report.checks["chapter_asset_references"] = checked_assets

    # Reuse the production scanners, so the exact GiveItem/chest structures
    # being randomized are also checked by this headless command.
    from .randomizer import _scan_chest_items, _scan_giveitem_events

    giveitem_events = _scan_giveitem_events(data, len(data))
    for write_offset, item_id, pack_format in giveitem_events:
        field_size = 4 if pack_format == "<I" else 2
        if write_offset < 0 or write_offset + field_size > len(data):
            report.errors.append(
                f"GiveItem field at file offset 0x{write_offset:X} is outside the ROM")
        if not (0 < item_id < 0xC0):
            report.errors.append(
                f"GiveItem at file offset 0x{write_offset:X} has invalid item ID 0x{item_id:X}")

    rom_view = type("_ROMView", (), {})()
    rom_view.data = data
    chest_items = _scan_chest_items(rom_view)
    for write_offset, item_id, pack_format in chest_items:
        field_size = 2 if pack_format == "<H" else 4
        if write_offset < 0 or write_offset + field_size > len(data):
            report.errors.append(
                f"chest item field at file offset 0x{write_offset:X} is outside the ROM")
        if not (0 < item_id < 0xC0):
            report.errors.append(
                f"chest at file offset 0x{write_offset:X} has invalid item ID 0x{item_id:X}")

    report.checks["giveitem_events"] = len(giveitem_events)
    report.checks["chest_items"] = len(chest_items)
    return report


def validate_randomized_rom(reference_data: bytearray,
                            randomized_data: bytearray) -> ValidationReport:
    """Validate an output and ensure randomized event structure stayed intact."""
    report = validate_rom_data(randomized_data)
    if not (MIN_ROM_SIZE <= len(reference_data) <= MAX_ROM_SIZE):
        report.errors.append(
            f"Reference ROM size is unsupported ({len(reference_data):,} bytes)")
        return report
    if len(reference_data) != len(randomized_data):
        report.errors.append(
            f"ROM size changed during randomization "
            f"({len(reference_data):,} -> {len(randomized_data):,} bytes)")
        return report

    from .randomizer import _scan_chest_items, _scan_giveitem_events

    original_events = _scan_giveitem_events(reference_data, len(reference_data))
    output_events = _scan_giveitem_events(randomized_data, len(randomized_data))
    original_event_fields = {offset for offset, _, _ in original_events}
    output_event_fields = {offset for offset, _, _ in output_events}
    if original_event_fields != output_event_fields:
        report.errors.append(
            "GiveItem event locations changed during randomization")
    for offset in original_event_fields & output_event_fields:
        start = offset - 12
        if (reference_data[start:offset] != randomized_data[start:offset] or
                reference_data[offset + 4:start + 20] !=
                randomized_data[offset + 4:start + 20]):
            report.errors.append(
                f"GiveItem command structure changed at file offset 0x{start:X}")

    def rom_view(data):
        view = type("_ROMView", (), {})()
        view.data = data
        return view

    original_chests = _scan_chest_items(rom_view(reference_data))
    output_chests = _scan_chest_items(rom_view(randomized_data))
    original_chest_fields = {offset for offset, _, _ in original_chests}
    output_chest_fields = {offset for offset, _, _ in output_chests}
    if original_chest_fields != output_chest_fields:
        report.errors.append(
            "Chest event locations changed during randomization")
    for offset in original_chest_fields & output_chest_fields:
        start = offset - 4
        if (reference_data[start:offset] != randomized_data[start:offset] or
                reference_data[offset + 2:start + 12] !=
                randomized_data[offset + 2:start + 12]):
            report.errors.append(
                f"Chest event structure changed at file offset 0x{start:X}")

    chapter_table_off = CHAPTER_DATA_TABLE - ROM_BASE
    asset_table_off = CHAPTER_ASSET_TABLE - ROM_BASE
    preserved_assets = 0
    for chapter in range(35):
        record = chapter_table_off + chapter * CHAPTER_INFO_SIZE
        for id_offset, label in ((0x74, "event"), (0x75, "world-map event")):
            original_id = reference_data[record + id_offset]
            output_id = randomized_data[record + id_offset]
            if original_id != output_id:
                report.errors.append(
                    f"chapter {chapter} {label} asset ID changed during randomization")
                continue
            pointer_offset = asset_table_off + original_id * 4
            original_pointer = _U32.unpack_from(reference_data, pointer_offset)[0]
            output_pointer = _U32.unpack_from(randomized_data, pointer_offset)[0]
            preserved_assets += 1
            if original_pointer != output_pointer:
                report.errors.append(
                    f"chapter {chapter} {label} asset pointer changed during randomization")
                continue
            if label == "event":
                event_offset = gba_pointer_offset(reference_data, original_pointer, 12)
                if event_offset is not None and (
                        reference_data[event_offset:event_offset + 12] !=
                        randomized_data[event_offset:event_offset + 12]):
                    report.errors.append(
                        f"chapter {chapter} event section pointers changed during randomization")

    report.checks["preserved_giveitem_locations"] = len(original_event_fields)
    report.checks["preserved_chest_locations"] = len(original_chest_fields)
    report.checks["preserved_chapter_asset_references"] = preserved_assets
    return report


def validate_rom_file(path: str) -> ValidationReport:
    """Read and validate a ROM file without modifying it."""
    try:
        with open(path, "rb") as stream:
            data = bytearray(stream.read())
    except OSError as exc:
        return ValidationReport(errors=[f"Could not read ROM: {exc}"])
    return validate_rom_data(data)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Headlessly check FE8U ROM structure and event data.")
    parser.add_argument("rom", help="ROM file to validate; it is not modified")
    args = parser.parse_args(argv)

    report = validate_rom_file(args.rom)
    for label, count in report.checks.items():
        print(f"Checked {label}: {count}")
    if report.ok:
        print("ROM structure and event data checks passed.")
        return 0
    for error in report.errors:
        print(f"ERROR: {error}")
    print(f"Validation failed with {len(report.errors)} error(s).")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
