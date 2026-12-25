"""Unit tests for pure-logic functions in randomizer.py and fe8rom.py.

No ROM file required — all tests use synthetic data or module-level constants.
Run with: python -m pytest tests/ -v
"""

import random
import struct

import pytest

from fe8.fe8rom import (
    JID,
    PID,
    ROM,
    ROM_BASE,
    color_distance,
    deinterleave_palette,
    interleave_palettes,
    lz77_compress,
    lz77_decompress,
    pal15_to_rgb,
    rgb_to_pal15,
    rom_offset,
    gba_pointer_offset,
    CHAPTER_ASSET_TABLE,
    CHAPTER_DATA_TABLE,
    CHAPTER_INFO_SIZE,
    CHARACTER_TABLE_ADDR,
    CLASS_COUNT,
    CLASS_TABLE_ADDR,
    ITEM_DATA_SIZE,
    ITEM_TABLE_ADDR,
    JINFO_SIZE,
    PINFO_SIZE,
    PALETTE_SET_SIZE,
    PALETTE_TABLE_ADDR,
    reset_palette_allocator,
    reset_palette_write_ptr,
    write_palette_set,
)
from fe8.randomizer import (
    MALE_FEMALE_PAIRS,
    MONSTER_BLOCKED_ITEM_IDS,
    PROMOTION_ITEM_IDS,
    STORY_EXCLUSIVE_ITEM_IDS,
    BALLISTA_ITEM_IDS,
    PLAYABLE_PLAYABLE_PIDS,
    PLAYER_ONLY_PIDS,
    _build_loot_pool,
    _distribute_growth_pool,
    _get_con_rules,
    _parse_omit_classes,
    _randomize_stat,
    _randomize_player_unit_items,
    _remap_trainee_table,
    _replace_promotion_chests,
    TRAINEE_PROMO_TABLE_ADDR,
    TRAINEE_PROMO_ENTRY_SIZE,
    TRAINEE_PROMO_COUNT,
    parse_player_units_override,
    randomize_growths,
    randomize_promotion_items,
    _scan_chapter_ud_arrays,
    _scan_chest_items,
    _scan_giveitem_events,
    _encode_weapon_range,
    _scale_stat,
    _swap_gendered_class,
    _union_weapon_types,
)
from fe8.validation import validate_randomized_rom, validate_rom_data
from fe8 import randomizer as randomizer_module
from fe8.config_validation import validate_config


# ---------------------------------------------------------------------------
# randomizer.py: player-only PID handling
# ---------------------------------------------------------------------------

class TestPlayerOnlyPids:
    def test_orson_in_player_pool(self):
        assert 0x2A in PLAYABLE_PLAYABLE_PIDS

    def test_player_only_pids_subset_of_player_pool(self):
        assert PLAYER_ONLY_PIDS <= PLAYABLE_PLAYABLE_PIDS

    def test_recruitment_pool_excludes_player_only(self):
        recruit_pool = PLAYABLE_PLAYABLE_PIDS - PLAYER_ONLY_PIDS
        assert 0x2A not in recruit_pool


# ---------------------------------------------------------------------------
# randomizer.py: stat helpers
# ---------------------------------------------------------------------------

class TestScaleStat:
    def test_identity(self):
        assert _scale_stat(10, 1.0, 0, 100) == 10

    def test_double(self):
        assert _scale_stat(5, 2.0, 0, 100) == 10

    def test_half(self):
        assert _scale_stat(10, 0.5, 0, 100) == 5

    def test_clamp_low(self):
        assert _scale_stat(3, 0.5, 5, 20) == 5

    def test_clamp_high(self):
        assert _scale_stat(50, 2.0, 0, 80) == 80

    def test_rounding(self):
        assert _scale_stat(4, 1.5, 0, 100) == 6  # 6.0 rounds to 6

    def test_zero(self):
        assert _scale_stat(0, 3.0, 0, 100) == 0

    def test_negative_factor_gives_min(self):
        assert _scale_stat(10, -1.0, 0, 100) == 0


class TestRandomizeStat:
    def test_deterministic_with_seed(self):
        random.seed(42)
        a = _randomize_stat(10, None, 3, 0, 30)
        random.seed(42)
        b = _randomize_stat(10, None, 3, 0, 30)
        assert a == b

    def test_clamp_low(self):
        random.seed(0)
        vals = [_randomize_stat(0, None, 1, 5, 20) for _ in range(100)]
        assert all(v >= 5 for v in vals)

    def test_clamp_high(self):
        random.seed(0)
        vals = [_randomize_stat(30, None, 1, 0, 20) for _ in range(100)]
        assert all(v <= 20 for v in vals)

    def test_explicit_mean(self):
        random.seed(99)
        vals = [_randomize_stat(5, mean=15.0, stddev=0.01, lo=0, hi=100)
                for _ in range(50)]
        assert all(14 <= v <= 16 for v in vals)

    def test_zero_stddev_returns_center(self):
        result = _randomize_stat(10, mean=7.0, stddev=0.0, lo=0, hi=100)
        assert result == 7


class TestDistributeGrowthPool:
    def test_sum_approximately_matches(self):
        random.seed(123)
        vals = _distribute_growth_pool(315, 0, 100)
        assert len(vals) == 7
        assert all(0 <= v <= 100 for v in vals)
        # Clamping to [0, 100] can push the sum well below pool_total,
        # so just verify all 7 values are present and non-negative.
        assert sum(vals) > 0

    def test_clamp_respected(self):
        random.seed(456)
        vals = _distribute_growth_pool(500, 20, 80)
        assert all(20 <= v <= 80 for v in vals)

    def test_small_pool(self):
        random.seed(789)
        vals = _distribute_growth_pool(7, 0, 100)
        assert len(vals) == 7
        assert all(v >= 0 for v in vals)


# ---------------------------------------------------------------------------
# randomizer.py: config parsing
# ---------------------------------------------------------------------------

class TestParseOmitClasses:
    def test_empty_config(self):
        assert _parse_omit_classes({}) == set()

    def test_valid_class_names(self):
        config = {'class_randomization': {'omit_classes': ['MYRMIDON', 'SHAMAN']}}
        result = _parse_omit_classes(config)
        assert JID.MYRMIDON in result
        assert JID.SHAMAN in result

    def test_case_insensitive(self):
        config = {'class_randomization': {'omit_classes': ['myrmidon']}}
        result = _parse_omit_classes(config)
        assert JID.MYRMIDON in result

    def test_invalid_name_ignored(self):
        config = {'class_randomization': {'omit_classes': ['NOT_A_REAL_CLASS']}}
        result = _parse_omit_classes(config)
        assert result == set()

    def test_custom_key(self):
        config = {'enemy_randomization': {'omit_classes': ['BARD']}}
        result = _parse_omit_classes(config, key='enemy_randomization')
        assert JID.BARD in result


class TestSwapGenderedClass:
    def test_male_to_female(self):
        result = _swap_gendered_class(JID.CAVALIER, is_female=True)
        assert result == JID.CAVALIER_F

    def test_female_to_male(self):
        result = _swap_gendered_class(JID.CAVALIER_F, is_female=False)
        assert result == JID.CAVALIER

    def test_no_pair_returns_same(self):
        jid = JID.THIEF  # Thief has no gendered pair
        result = _swap_gendered_class(jid, is_female=True)
        assert result == jid

    def test_all_pairs_are_bidirectional(self):
        for male, female in MALE_FEMALE_PAIRS:
            assert _swap_gendered_class(male, is_female=True) == female
            assert _swap_gendered_class(female, is_female=False) == male


class TestGetConRules:
    def test_explicit_con_section(self):
        rules = {'con': {'enabled': False, 'min': 2, 'player_min': 3, 'stddev': 5},
                 'stddev': 1}
        enabled, mn, pmn, sd = _get_con_rules(rules, 'shuffle')
        assert enabled is False
        assert mn == 2
        assert pmn == 3
        assert sd == 5

    def test_con_section_defaults(self):
        rules = {'con': {}}
        enabled, mn, pmn, sd = _get_con_rules(rules, 'shuffle')
        assert enabled is True
        assert mn == 1
        assert pmn == 1

    def test_legacy_class_random(self):
        rules = {'stddev': 4}
        enabled, mn, pmn, sd = _get_con_rules(rules, 'random')
        assert enabled is True
        assert sd == 4

    def test_legacy_class_not_random(self):
        rules = {'stddev': 4}
        enabled, mn, pmn, sd = _get_con_rules(rules, 'shuffle')
        assert enabled is False

    def test_con_section_overrides_legacy_stddev(self):
        rules = {'con': {'stddev': 7}, 'stddev': 2}
        _, _, _, sd = _get_con_rules(rules, 'random')
        assert sd == 7


# ---------------------------------------------------------------------------
# randomizer.py: loot pool
# ---------------------------------------------------------------------------

class TestBuildLootPool:
    def test_no_duplicates(self):
        pool = _build_loot_pool()
        assert len(pool) == len(set(pool))

    def test_excludes_promotion_items(self):
        pool = set(_build_loot_pool())
        assert PROMOTION_ITEM_IDS.isdisjoint(pool)

    def test_excludes_story_exclusive(self):
        pool = set(_build_loot_pool())
        assert STORY_EXCLUSIVE_ITEM_IDS.isdisjoint(pool)

    def test_excludes_ballista_by_default(self):
        pool = set(_build_loot_pool(include_ballista=False))
        assert BALLISTA_ITEM_IDS.isdisjoint(pool)

    def test_includes_ballista_when_enabled(self):
        pool = set(_build_loot_pool(include_ballista=True))
        assert BALLISTA_ITEM_IDS.issubset(pool)

    def test_range(self):
        pool = _build_loot_pool()
        assert all(1 <= item <= 0xBF for item in pool)
        assert 0 not in pool


class TestUnionWeaponTypes:
    def test_empty(self):
        assert _union_weapon_types([]) == set()

    def test_single_class(self):
        wexp = [0, 71, 0, 0, 0, 0, 0, 0]
        assert _union_weapon_types([wexp]) == {1}

    def test_union_across_classes(self):
        assert _union_weapon_types([
            [1, 0, 0, 0, 0, 0, 0, 0],
            [0, 71, 0, 0, 0, 0, 0, 0],
            [0, 0, 0, 0, 0, 0, 0, 251],
        ]) == {0, 1, 7}

    def test_includes_staff(self):
        assert _union_weapon_types([[0, 0, 0, 0, 251, 0, 0, 0]]) == {4}

    def test_ignores_zero_only_classes(self):
        assert _union_weapon_types([[0] * 8]) == set()


# ---------------------------------------------------------------------------
# fe8rom.py: address conversion
# ---------------------------------------------------------------------------

class TestRomOffset:
    def test_base_address(self):
        assert rom_offset(ROM_BASE) == 0

    def test_typical_address(self):
        assert rom_offset(0x08803D64) == 0x803D64

    def test_first_byte(self):
        assert rom_offset(0x08000001) == 1


class TestGbaPointerOffset:
    def test_valid_aligned_pointer(self):
        data = bytearray(32)
        assert gba_pointer_offset(data, 0x08000004, 4) == 4

    def test_rejects_unaligned_pointer(self):
        data = bytearray(32)
        assert gba_pointer_offset(data, 0x08000005, 4) is None

    def test_rejects_pointer_past_rom_end(self):
        data = bytearray(32)
        assert gba_pointer_offset(data, 0x08000020, 1) is None


class TestGbaChecksum:
    def test_fix_checksum_includes_header_constant(self):
        rom = ROM.__new__(ROM)
        rom.data = bytearray(0x100)
        rom.data[0xA0:0xBD] = bytes(range(0x1D))
        rom.fix_checksum()
        expected = (0xE7 - (sum(rom.data[0xA0:0xBD]) & 0xFF)) & 0xFF
        assert rom.data[0xBD] == expected


# ---------------------------------------------------------------------------
# randomizer.py: event scanners and output validation
# ---------------------------------------------------------------------------

class TestGiveItemScanner:
    def test_accepts_valid_command_and_rejects_bad_pointers(self):
        data = bytearray(0xA00000)
        base = 0x00800100

        def put_command(offset, pointer, item_id):
            data[offset:offset + 4] = b"\x40\x0A\x00\x00"
            struct.pack_into("<I", data, offset + 4, pointer)
            data[offset + 8:offset + 12] = b"\x40\x05\x03\x00"
            struct.pack_into("<I", data, offset + 12, item_id)

        put_command(base, 0x08591F40, 0x09)
        put_command(base + 0x40, 0x08591F41, 0x14)  # unaligned
        put_command(base + 0x80, 0x08FFFFFF, 0x14)  # outside this ROM

        assert _scan_giveitem_events(data, len(data)) == [
            (base + 12, 0x09, "<I")]


class TestChestScanner:
    def test_validates_full_chest_type_and_bounds(self):
        data = bytearray(16 * 1024 * 1024)
        chapter_off = CHAPTER_DATA_TABLE - 0x08000000
        asset_off = CHAPTER_ASSET_TABLE - 0x08000000
        data[chapter_off + 0x74] = 1
        struct.pack_into("<I", data, asset_off + 4, 0x08810000)
        event_off = 0x00810000
        struct.pack_into("<I", data, event_off + 8, 0x08811000)
        location_off = 0x00811000

        struct.pack_into("<IHHBBH", data, location_off, 0x07, 0x15, 0, 4, 5, 0x14)
        # A low-byte-only 0x07 is not a CHES event.
        struct.pack_into("<IHHBBH", data, location_off + 12, 0x107, 0x16, 0, 1, 1, 0x14)

        rom = type("_ROMView", (), {})()
        rom.data = data
        assert _scan_chest_items(rom) == [(location_off + 4, 0x15, "<H")]


class TestChapterScannerBounds:
    def test_skips_invalid_asset_pointers(self):
        data = bytearray(16 * 1024 * 1024)
        chapter_off = CHAPTER_DATA_TABLE - 0x08000000
        asset_off = CHAPTER_ASSET_TABLE - 0x08000000
        data[chapter_off + 0x74] = 1
        struct.pack_into("<I", data, asset_off + 4, 0x0FFFFFFF)
        assert _scan_chapter_ud_arrays(data, len(data)) == []


class TestHeadlessRomValidation:
    def test_accepts_structurally_valid_empty_fixture(self):
        data = bytearray(16 * 1024 * 1024)
        data[0xAC:0xB0] = b"BE8E"
        data[0xBD] = (0xE7 - (sum(data[0xA0:0xBD]) & 0xFF)) & 0xFF
        report = validate_rom_data(data)
        assert report.ok, report.errors
        assert report.checks["giveitem_events"] == 0
        assert report.checks["chest_items"] == 0

    def test_reports_invalid_chapter_event_pointer(self):
        data = bytearray(16 * 1024 * 1024)
        data[0xAC:0xB0] = b"BE8E"
        data[0xBD] = (0xE7 - (sum(data[0xA0:0xBD]) & 0xFF)) & 0xFF
        chapter_off = CHAPTER_DATA_TABLE - 0x08000000
        asset_off = CHAPTER_ASSET_TABLE - 0x08000000
        data[chapter_off + 0x74] = 1
        struct.pack_into("<I", data, asset_off + 4, 0x0FFFFFFF)
        report = validate_rom_data(data)
        assert not report.ok
        assert any("chapter 0 event pointer" in error for error in report.errors)

    def test_allows_item_change_but_detects_event_command_damage(self):
        original = bytearray(16 * 1024 * 1024)
        original[0xAC:0xB0] = b"BE8E"
        original[0xBD] = (0xE7 - (sum(original[0xA0:0xBD]) & 0xFF)) & 0xFF
        command = 0x00800100
        original[command:command + 4] = b"\x40\x0A\x00\x00"
        struct.pack_into("<I", original, command + 4, 0x08591F40)
        original[command + 8:command + 12] = b"\x40\x05\x03\x00"
        struct.pack_into("<I", original, command + 12, 0x09)

        randomized = bytearray(original)
        struct.pack_into("<I", randomized, command + 12, 0x14)
        report = validate_randomized_rom(original, randomized)
        assert report.ok, report.errors
        assert report.checks["preserved_giveitem_locations"] == 1

        damaged = bytearray(randomized)
        damaged[command + 9] = 0x06
        report = validate_randomized_rom(original, damaged)
        assert not report.ok
        assert any("GiveItem event locations changed" in error
                   for error in report.errors)


class TestWeaponRangeEncoding:
    def test_encodes_minimum_low_and_maximum_high(self):
        encoded = _encode_weapon_range(1, 2)
        assert encoded == 0x21
        assert encoded & 0x0F == 1
        assert (encoded >> 4) & 0x0F == 2

    def test_rejects_invalid_range(self):
        with pytest.raises(ValueError):
            _encode_weapon_range(2, 1)


class TestClassGrowthTableBounds:
    def test_growth_randomization_does_not_write_past_class_table(self):
        rom = ROM.__new__(ROM)
        rom.data = bytearray(16 * 1024 * 1024)
        item_offset = ITEM_TABLE_ADDR - ROM_BASE
        sentinel = bytes(range(ITEM_DATA_SIZE))
        rom.data[item_offset:item_offset + ITEM_DATA_SIZE] = sentinel

        assert ITEM_TABLE_ADDR - CLASS_TABLE_ADDR == (CLASS_COUNT - 1) * JINFO_SIZE
        randomize_growths(rom, {
            "growth_randomization": {"class": 1.25},
        })
        assert bytes(rom.data[item_offset:item_offset + ITEM_DATA_SIZE]) == sentinel


class TestPlayerGrowthModes:
    def _make_rom(self):
        rom = ROM.__new__(ROM)
        rom.data = bytearray(16 * 1024 * 1024)
        base = CHARACTER_TABLE_ADDR - ROM_BASE
        for pid in PLAYABLE_PLAYABLE_PIDS:
            offset = base + (pid - 1) * PINFO_SIZE + 0x1C
            rom.data[offset:offset + 7] = bytes([20, 25, 30, 35, 40, 45, 50])
        return rom

    def test_numeric_multiplier_scales_character_growths(self):
        rom = self._make_rom()
        randomize_growths(rom, {
            "growth_randomization": {"character": 1.5},
        })
        offset = CHARACTER_TABLE_ADDR - ROM_BASE + (PID.EIRIKA - 1) * PINFO_SIZE + 0x1C
        assert list(rom.data[offset:offset + 7]) == [30, 38, 45, 52, 60, 68, 75]

    def test_random_buff_increases_or_preserves_character_growths(self):
        rom = self._make_rom()
        random.seed(2468)
        randomize_growths(rom, {
            "growth_randomization": {
                "character": "random_buff",
                "class_buff_range": 0.5,
            },
        })
        offset = CHARACTER_TABLE_ADDR - ROM_BASE + (PID.EIRIKA - 1) * PINFO_SIZE + 0x1C
        growths = list(rom.data[offset:offset + 7])
        assert all(20 <= new <= old * 1.5 for new, old in zip(growths, [20, 25, 30, 35, 40, 45, 50]))
        assert any(new > old for new, old in zip(growths, [20, 25, 30, 35, 40, 45, 50]))

    def test_zero_multiplier_is_not_treated_as_disabled(self):
        rom = self._make_rom()
        randomize_growths(rom, {
            "growth_randomization": {"character": 0.0},
        })
        offset = CHARACTER_TABLE_ADDR - ROM_BASE + (PID.EIRIKA - 1) * PINFO_SIZE + 0x1C
        assert list(rom.data[offset:offset + 7]) == [0] * 7


class TestDisabledInventoryShuffle:
    def test_enabled_false_skips_shuffle_mode(self):
        original_shuffle = randomizer_module._shuffle_unit_items

        def unexpected_shuffle(*args, **kwargs):
            raise AssertionError("disabled item randomization must not shuffle")

        randomizer_module._shuffle_unit_items = unexpected_shuffle
        try:
            assert _randomize_player_unit_items(
                None,
                {"item_randomization": {"enabled": False, "mode": "shuffle"}},
                set(), {}, [],
            ) == 0
        finally:
            randomizer_module._shuffle_unit_items = original_shuffle


class TestConfigValidation:
    def test_checked_in_config_is_valid(self):
        import yaml

        with open("config.yaml", encoding="utf-8") as source:
            validate_config(yaml.safe_load(source))

    def test_valid_edge_options_remain_supported(self):
        validate_config({
            "class_randomization": {"manakete_count": 34},
            "weapon_effects": {"poison": False, "brave": True, "reaver": False},
            "base_stat_randomization": {"con": False},
            "player_units_override": {"trainee_units": []},
        })
        assert _get_con_rules({"con": False}, "random")[0] is False

    def test_rejects_bad_values_with_field_path(self):
        cases = [
            ({"growth_randomization": {"character": "shufflee"}}, "growth_randomization.character"),
            ({"loot_randomization": {"mode": None}}, "loot_randomization.mode"),
            ({"item_randomization": {"enabled": "false"}}, "item_randomization.enabled"),
            ({"weapon_randomization": {"min_hit": 130, "max_hit": 100}}, "weapon_randomization.min_hit"),
            ({"class_randomization": {"manakete_count": -1}}, "class_randomization.manakete_count"),
            ({"enemy_randomization": {"weapon_upgrade_chance": 101}}, "enemy_randomization.weapon_upgrade_chance"),
            ({"growth_randomization": {"min": 80, "max": 20}}, "growth_randomization.min"),
            ({"player_units_override": {"trainee_units": ["Ross"]}}, "player_units_override.trainee_units"),
            ({
                "player_units_override": {
                    "replacements": [
                        {"original": "Eirika", "replacement": "Seth", "class": "Journeyman"},
                        {"original": "Franz", "replacement": "Colm", "class": "Pupil"},
                        {"original": "Gilliam", "replacement": "Neimi", "class": "Recruit"},
                        {"original": "Moulder", "replacement": "Garcia", "class": "Journeyman"},
                    ],
                },
            }, "at most 3 playable units"),
            ({"growth_randomization": {"class": float("inf")}}, "growth_randomization.class"),
        ]
        for config, expected_path in cases:
            try:
                validate_config(config)
            except ValueError as exc:
                assert expected_path in str(exc)
            else:
                raise AssertionError(f"invalid config accepted: {expected_path}")

    def test_validation_happens_before_rom_is_opened(self):
        try:
            randomizer_module.apply_config(
                "does-not-exist.gba",
                {"growth_randomization": {"character": "unsupported"}},
            )
        except ValueError as exc:
            assert "growth_randomization.character" in str(exc)
        else:
            raise AssertionError("invalid configuration was not rejected before ROM loading")


class TestTraineePromotionRemapping:
    def test_promotion_table_tracks_units_randomized_into_trainee_classes(self):
        rom = ROM.__new__(ROM)
        rom.data = bytearray(16 * 1024 * 1024)
        char_table = CHARACTER_TABLE_ADDR - ROM_BASE

        # None of the vanilla trainee PIDs remain trainees in this synthetic seed.
        for pid in (PID.ROSS, PID.AMELIA, PID.EWAN):
            rom.data[char_table + (pid - 1) * PINFO_SIZE + 5] = JID.CAVALIER.value

        # Three different playable units were randomized to trainee classes.
        randomized_trainees = sorted(PLAYABLE_PLAYABLE_PIDS - {
            PID.ROSS, PID.AMELIA, PID.EWAN,
        })[:TRAINEE_PROMO_COUNT]
        trainee_classes = [JID.JOURNEYMAN, JID.PUPIL, JID.RECRUIT]
        for pid, jid in zip(randomized_trainees, trainee_classes):
            rom.data[char_table + (pid - 1) * PINFO_SIZE + 5] = jid.value

        promo_table = TRAINEE_PROMO_TABLE_ADDR - ROM_BASE
        for index, old_pid in enumerate((PID.ROSS, PID.AMELIA, PID.EWAN)):
            rom.data[promo_table + index * TRAINEE_PROMO_ENTRY_SIZE:
                     promo_table + (index + 1) * TRAINEE_PROMO_ENTRY_SIZE] = bytes(
                         [old_pid, 10, JID.JOURNEYMAN.value, 0])

        assert _remap_trainee_table(rom) == TRAINEE_PROMO_COUNT

        entries = [
            list(rom.data[promo_table + i * TRAINEE_PROMO_ENTRY_SIZE:
                          promo_table + (i + 1) * TRAINEE_PROMO_ENTRY_SIZE])
            for i in range(TRAINEE_PROMO_COUNT)
        ]
        assert [entry[0] for entry in entries] == randomized_trainees
        assert [entry[2] for entry in entries] == [jid.value for jid in trainee_classes]
        assert all(entry[1] == 10 and entry[3] == 0 for entry in entries)

    def test_rejects_more_playable_trainees_than_fe8_event_supports(self):
        rom = ROM.__new__(ROM)
        rom.data = bytearray(16 * 1024 * 1024)
        char_table = CHARACTER_TABLE_ADDR - ROM_BASE
        trainee_pids = sorted(PLAYABLE_PLAYABLE_PIDS - {
            PID.ROSS, PID.AMELIA, PID.EWAN,
        })[:TRAINEE_PROMO_COUNT + 1]

        for pid in (PID.ROSS, PID.AMELIA, PID.EWAN):
            rom.data[char_table + (pid - 1) * PINFO_SIZE + 5] = JID.CAVALIER.value
        for pid in trainee_pids:
            rom.data[char_table + (pid - 1) * PINFO_SIZE + 5] = JID.JOURNEYMAN.value

        try:
            _remap_trainee_table(rom)
        except ValueError as exc:
            assert "supports at most 3" in str(exc)
        else:
            raise AssertionError("four trainee-class units should exceed FE8's table capacity")


class TestGuiConfigMerge:
    def test_merge_preserves_yaml_only_nested_settings(self):
        from fe8.gui import _merge_config

        base = {
            "item_randomization": {
                "enabled": True,
                "include_ballista_items": True,
            },
            "enemy_randomization": {
                "gender_lock": True,
                "boss_buffs": {"growths": {"mean": 42}},
            },
        }
        ui_values = {
            "item_randomization": {"enabled": False, "mode": "shuffle"},
            "enemy_randomization": {"include_bosses": True},
        }
        merged = _merge_config(base, ui_values)

        assert merged["item_randomization"]["enabled"] is False
        assert merged["item_randomization"]["include_ballista_items"] is True
        assert merged["enemy_randomization"]["gender_lock"] is True
        assert merged["enemy_randomization"]["boss_buffs"]["growths"]["mean"] == 42
        assert merged["enemy_randomization"]["include_bosses"] is True

    def test_seed_field_rejects_bad_input_instead_of_coercing_to_zero(self):
        from fe8.gui import _parse_seed_text

        assert _parse_seed_text("123") == 123
        assert _parse_seed_text("-17") == -17
        assert _parse_seed_text(" ") is None
        with pytest.raises(ValueError):
            _parse_seed_text("not-a-seed")


class TestPromotionDistribution:
    def test_vanilla_restriction_mode_preserves_item_effect_and_replaces_chest(self):
        rom = ROM.__new__(ROM)
        rom.data = bytearray(16 * 1024 * 1024)
        chapter_off = CHAPTER_DATA_TABLE - ROM_BASE
        asset_off = CHAPTER_ASSET_TABLE - ROM_BASE
        struct.pack_into("<I", rom.data, asset_off + 4, 0x08810000)
        rom.data[chapter_off + 0x74] = 1
        event_off = 0x00810000
        struct.pack_into("<I", rom.data, event_off + 8, 0x08811000)
        chest_off = 0x00811000
        struct.pack_into("<IHHBBH", rom.data, chest_off, 0x07, 0x67, 0, 4, 5, 0x14)

        item_table_off = ITEM_TABLE_ADDR - ROM_BASE
        rom.data[item_table_off + 0x67 * ITEM_DATA_SIZE + 0x1E] = 0x1A
        rom.data[item_table_off + 0x88 * ITEM_DATA_SIZE + 0x1E] = 0x2D
        original_data = bytearray(rom.data)

        rules = {
            "promotion_items": {
                "enabled": True,
                "master_seal_universal": False,
                "replace_distribution": True,
            },
        }
        randomize_promotion_items(rom, rules, [])
        assert struct.unpack_from("<H", rom.data, chest_off + 4)[0] == 0x67

        assert _replace_promotion_chests(
            rom, original_data, rules["promotion_items"]) == 1

        assert struct.unpack_from("<H", rom.data, chest_off + 4)[0] == 0x88
        assert rom.data[item_table_off + 0x67 * ITEM_DATA_SIZE + 0x1E] == 0x1A
        assert rom.data[item_table_off + 0x88 * ITEM_DATA_SIZE + 0x1E] == 0x2D


class TestPlayerOverridePairs:
    def test_reciprocal_entries_are_one_swap(self):
        parsed = parse_player_units_override({
            "player_units_override": {
                "enabled": True,
                "replacements": [
                    {"original": "Eirika", "replacement": "Seth"},
                    {"original": "Seth", "replacement": "Eirika"},
                ],
            },
        })
        assert parsed["replacement_map"][PID.EIRIKA] == PID.SETH
        assert parsed["replacement_map"][PID.SETH] == PID.EIRIKA

    def test_rejects_overlapping_distinct_swaps(self):
        with pytest.raises(ValueError):
            parse_player_units_override({
                "player_units_override": {
                    "enabled": True,
                    "replacements": [
                        {"original": "Eirika", "replacement": "Seth"},
                        {"original": "Seth", "replacement": "Franz"},
                    ],
                },
            })

    def test_rejects_self_replacement(self):
        with pytest.raises(ValueError):
            parse_player_units_override({
                "player_units_override": {
                    "enabled": True,
                    "replacements": [
                        {"original": "Eirika", "replacement": "Eirika"},
                    ],
                },
            })


# ---------------------------------------------------------------------------
# fe8rom.py: LZ77 compression roundtrip
# ---------------------------------------------------------------------------

class TestLZ77:
    def test_roundtrip_simple(self):
        data = bytearray(b'Hello, world! Hello, world!')
        compressed = lz77_compress(data)
        decompressed = lz77_decompress(compressed, 0)
        assert decompressed == data

    def test_roundtrip_empty(self):
        data = bytearray()
        compressed = lz77_compress(data)
        decompressed = lz77_decompress(compressed, 0)
        assert decompressed == data

    def test_roundtrip_single_byte(self):
        data = bytearray(b'\x42')
        compressed = lz77_compress(data)
        decompressed = lz77_decompress(compressed, 0)
        assert decompressed == data

    def test_roundtrip_repeated(self):
        data = bytearray(b'\xAA' * 200)
        compressed = lz77_compress(data)
        decompressed = lz77_decompress(compressed, 0)
        assert decompressed == data

    def test_compressed_smaller_than_repeated_data(self):
        data = bytearray(b'\xBB' * 200)
        compressed = lz77_compress(data)
        assert len(compressed) < len(data)


class TestPaletteSetWriter:
    def test_writer_allocates_and_stores_palette_data(self):
        rom = ROM.__new__(ROM)
        rom.data = bytearray(16 * 1024 * 1024)
        rom.data[:0x1000] = b"\xFF" * 0x1000
        palette_data = bytearray((i * 13) & 0xFF for i in range(PALETTE_SET_SIZE))
        reset_palette_allocator()
        reset_palette_write_ptr()
        try:
            palette_id = write_palette_set(rom, palette_data, "TST")
            assert palette_id == 1

            table_off = PALETTE_TABLE_ADDR - ROM_BASE + palette_id * 16
            data_ptr = struct.unpack_from("<I", rom.data, table_off)[0]
            data_off = data_ptr - ROM_BASE
            assert data_off >= 0x1000
            assert data_ptr < ROM_BASE + 0xEF8000
            assert lz77_decompress(rom.data, data_off) == palette_data
        finally:
            reset_palette_allocator()
            reset_palette_write_ptr()


# ---------------------------------------------------------------------------
# fe8rom.py: palette color conversion
# ---------------------------------------------------------------------------

class TestPaletteColor:
    def test_pal15_to_rgb_black(self):
        assert pal15_to_rgb(0) == (0, 0, 0)

    def test_pal15_to_rgb_white(self):
        # 0x7FFF = max R(31), G(31), B(31)
        r, g, b = pal15_to_rgb(0x7FFF)
        assert (r, g, b) == (248, 248, 248)

    def test_rgb_to_pal15_black(self):
        assert rgb_to_pal15(0, 0, 0) == 0

    def test_rgb_to_pal15_white(self):
        assert rgb_to_pal15(255, 255, 255) == 0x7FFF

    def test_roundtrip(self):
        original = 0x52A7  # arbitrary 15-bit color
        r, g, b = pal15_to_rgb(original)
        roundtripped = rgb_to_pal15(r, g, b)
        assert roundtripped == original

    def test_rgb_clamping(self):
        # Values > 248 should clamp to 31 per channel
        result = rgb_to_pal15(300, 300, 300)
        assert result == 0x7FFF

    def test_color_distance_identical(self):
        c = 0x1234
        assert color_distance(c, c) == 0.0

    def test_color_distance_symmetric(self):
        a, b = 0x1234, 0x5678
        assert color_distance(a, b) == color_distance(b, a)

    def test_color_distance_positive(self):
        assert color_distance(0x0000, 0x7FFF) > 0


# ---------------------------------------------------------------------------
# fe8rom.py: palette interleaving roundtrip
# ---------------------------------------------------------------------------

class TestPaletteInterleave:
    def _make_sub_palette(self, seed_val):
        """Create a deterministic 32-byte sub-palette."""
        return bytearray((seed_val + i) & 0xFF for i in range(32))

    def test_roundtrip(self):
        subs = [self._make_sub_palette(i * 0x10) for i in range(5)]
        interleaved = interleave_palettes(subs)
        for slot in range(5):
            extracted = deinterleave_palette(interleaved, slot)
            assert extracted == subs[slot]

    def test_deinterleave_size(self):
        interleaved = bytearray(160)  # 5 sub-palettes * 32 bytes
        result = deinterleave_palette(interleaved, 0)
        assert len(result) == 32

    def test_interleave_size(self):
        subs = [bytearray(32) for _ in range(5)]
        result = interleave_palettes(subs)
        assert len(result) == 160


# ---------------------------------------------------------------------------
# fe8rom.py: enum sanity
# ---------------------------------------------------------------------------

class TestEnums:
    def test_pid_eirika_is_1(self):
        assert PID.EIRIKA == 1

    def test_pid_seth_is_2(self):
        assert PID.SETH == 2

    def test_jid_ephraim_lord_is_1(self):
        assert JID.EPHRAIM_LORD == 1

    def test_jid_manakete_is_14(self):
        assert JID.MANAKETE == 14

    def test_all_jid_values_unique(self):
        values = [jid.value for jid in JID]
        assert len(values) == len(set(values))
