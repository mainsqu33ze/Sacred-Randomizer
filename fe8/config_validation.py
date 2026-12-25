"""Validation for user-supplied randomizer configuration."""

from numbers import Real
import math

from .fe8rom import JID, PID


def _is_number(value):
    if not isinstance(value, Real) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except (OverflowError, TypeError):
        return False


def validate_config(config: dict) -> None:
    """Raise ValueError with all invalid config fields before ROM processing."""
    if not isinstance(config, dict):
        raise ValueError("Configuration must be a YAML mapping.")

    errors = []

    def section(name):
        value = config.get(name, {})
        if not isinstance(value, dict):
            errors.append(f"{name} must be a mapping")
            return {}
        return value

    def boolean(rules, key, path):
        if key in rules and not isinstance(rules[key], bool):
            errors.append(f"{path} must be true or false")

    def number(rules, key, path, minimum=None, maximum=None, integer=False):
        if key not in rules or rules[key] is None:
            return
        value = rules[key]
        if not _is_number(value) or (integer and not isinstance(value, int)):
            expected = "an integer" if integer else "a number"
            errors.append(f"{path} must be {expected}")
            return
        if minimum is not None and value < minimum:
            errors.append(f"{path} must be at least {minimum}")
        if maximum is not None and value > maximum:
            errors.append(f"{path} must be at most {maximum}")

    def mode(rules, key, path, strings, numeric=False, allow_false=True):
        if key not in rules:
            return
        value = rules[key]
        valid = (
            (allow_false and value is False)
            or (isinstance(value, str) and value in strings)
        )
        if numeric and _is_number(value):
            valid = True
            if value < 0:
                errors.append(f"{path} numeric multiplier must not be negative")
        if not valid:
            choices = ", ".join(sorted(strings))
            if numeric:
                choices += ", or a numeric multiplier"
            prefix = "false, " if allow_false else ""
            errors.append(f"{path} must be {prefix}{choices}")

    def class_names(rules, key, path):
        if key not in rules:
            return
        names = rules[key]
        if not isinstance(names, list):
            errors.append(f"{path} must be a list of class names")
            return
        for index, name in enumerate(names):
            if not isinstance(name, str) or name.strip().upper() not in JID.__members__:
                errors.append(f"{path}[{index}] is not a known class name")

    if "seed" in config and config["seed"] is not None:
        seed = config["seed"]
        if not isinstance(seed, int) or isinstance(seed, bool):
            errors.append("seed must be an integer or null")

    classes = section("class_randomization")
    mode(classes, "mode", "class_randomization.mode",
         {"shuffle", "random", "none"})
    number(classes, "manakete_count", "class_randomization.manakete_count", 0, 34, True)
    for key in ("gender_lock", "include_soldier", "include_trainees",
                "palette_mapping", "portrait_palettes", "shuffle"):
        boolean(classes, key, f"class_randomization.{key}")
    class_names(classes, "omit_classes", "class_randomization.omit_classes")

    growth = section("growth_randomization")
    growth_modes = {"shuffle", "random", "random_buff", "pool"}
    mode(growth, "character", "growth_randomization.character", growth_modes, True)
    mode(growth, "class", "growth_randomization.class", growth_modes, True)
    number(growth, "min", "growth_randomization.min", 0, 255, True)
    number(growth, "max", "growth_randomization.max", 0, 255, True)
    number(growth, "stddev", "growth_randomization.stddev", 0)
    number(growth, "pool_total", "growth_randomization.pool_total", 0)
    number(growth, "class_buff_range", "growth_randomization.class_buff_range", 0)
    if (isinstance(growth.get("min"), Real) and not isinstance(growth.get("min"), bool)
            and isinstance(growth.get("max"), Real) and not isinstance(growth.get("max"), bool)
            and growth["min"] > growth["max"]):
        errors.append("growth_randomization.min must not exceed max")
    if growth.get("mean") is not None and not _is_number(growth["mean"]):
        errors.append("growth_randomization.mean must be a number or null")

    base = section("base_stat_randomization")
    base_modes = {"shuffle", "random"}
    mode(base, "character", "base_stat_randomization.character", base_modes, True)
    mode(base, "class", "base_stat_randomization.class", base_modes, True)
    for key in ("preserve_base", "shuffle_con_mov", "cross_tier_scramble"):
        boolean(base, key, f"base_stat_randomization.{key}")
    number(base, "stddev", "base_stat_randomization.stddev", 0)
    if base.get("mean") is not None and not _is_number(base["mean"]):
        errors.append("base_stat_randomization.mean must be a number or null")
    con = base.get("con", {})
    if con is False:
        pass
    elif not isinstance(con, dict):
        errors.append("base_stat_randomization.con must be a mapping")
    else:
        boolean(con, "enabled", "base_stat_randomization.con.enabled")
        for key in ("min", "player_min"):
            number(con, key, f"base_stat_randomization.con.{key}", 0, 25, True)
        number(con, "stddev", "base_stat_randomization.con.stddev", 0)

    items = section("item_randomization")
    for key in ("enabled", "randomize_events", "include_ballista_items"):
        boolean(items, key, f"item_randomization.{key}")
    mode(items, "mode", "item_randomization.mode",
         {"random", "shuffle"}, allow_false=False)

    weapons = section("weapon_randomization")
    boolean(weapons, "enabled", "weapon_randomization.enabled")
    for key in ("might", "hit", "weight", "crit"):
        value = weapons.get(key)
        if key in weapons and not isinstance(value, bool) and not _is_number(value):
            errors.append(f"weapon_randomization.{key} must be true, false, or a multiplier")
        elif _is_number(value) and value < 0:
            errors.append(f"weapon_randomization.{key} multiplier must not be negative")
        number(weapons, f"{key}_stddev", f"weapon_randomization.{key}_stddev", 0)
        low_key, high_key = f"min_{key}", f"max_{key}"
        number(weapons, low_key, f"weapon_randomization.{low_key}", 0, 255, True)
        number(weapons, high_key, f"weapon_randomization.{high_key}", 0, 255, True)
        if (low_key in weapons and high_key in weapons
                and _is_number(weapons[low_key]) and _is_number(weapons[high_key])
                and weapons[low_key] > weapons[high_key]):
            errors.append(f"weapon_randomization.{low_key} must not exceed {high_key}")
    number(weapons, "stddev", "weapon_randomization.stddev", 0)
    if weapons.get("mean") is not None and not _is_number(weapons["mean"]):
        errors.append("weapon_randomization.mean must be a number or null")

    effects = section("weapon_effects")
    chance = effects.get("enabled")
    if "enabled" in effects:
        if isinstance(chance, bool):
            if chance:
                errors.append("weapon_effects.enabled must be false or a percent from 0 to 100 (not true)")
        elif not _is_number(chance) or not 0 <= chance <= 100:
            errors.append("weapon_effects.enabled must be false or a percent from 0 to 100")
    for key in ("brave", "reaver"):
        if key in effects and isinstance(effects[key], bool):
            continue
        number(effects, key, f"weapon_effects.{key}", 0, 100)
    for key in ("poison", "nosferatu", "eclipse", "devil", "stone"):
        if key in effects and isinstance(effects[key], bool):
            continue
        number(effects, key, f"weapon_effects.{key}", 0)

    affinity = section("affinity_randomization")
    boolean(affinity, "enabled", "affinity_randomization.enabled")

    promotion = section("promotion_items")
    for key in ("enabled", "master_seal_universal", "replace_distribution"):
        boolean(promotion, key, f"promotion_items.{key}")

    loot = section("loot_randomization")
    boolean(loot, "enabled", "loot_randomization.enabled")
    mode(loot, "mode", "loot_randomization.mode",
         {"random", "shuffle"}, allow_false=False)

    recruitment = section("recruitment_randomization")
    boolean(recruitment, "enabled", "recruitment_randomization.enabled")
    boolean(recruitment, "preserve_tier", "recruitment_randomization.preserve_tier")
    boolean(recruitment, "keep_slot_bases", "recruitment_randomization.keep_slot_bases")
    mode(recruitment, "mode", "recruitment_randomization.mode",
         {"pre", "post"}, allow_false=False)

    enemies = section("enemy_randomization")
    for key in ("enabled", "randomize_classes", "randomize_items",
                "randomize_monster_classes", "include_monsters", "include_bosses",
                "gender_lock"):
        boolean(enemies, key, f"enemy_randomization.{key}")
    class_names(enemies, "omit_classes", "enemy_randomization.omit_classes")
    number(enemies, "weapon_upgrade_chance",
           "enemy_randomization.weapon_upgrade_chance", 0, 100)
    boss_buffs = enemies.get("boss_buffs", {})
    if not isinstance(boss_buffs, dict):
        errors.append("enemy_randomization.boss_buffs must be a mapping")
    else:
        for subsection in ("growths", "base_stats"):
            buff = boss_buffs.get(subsection, {})
            path = f"enemy_randomization.boss_buffs.{subsection}"
            if not isinstance(buff, dict):
                errors.append(f"{path} must be a mapping")
                continue
            mode(buff, "mode", f"{path}.mode",
                 {"random_buff", "random"}, numeric=True)
            number(buff, "buff_range", f"{path}.buff_range", 0)
            number(buff, "stddev", f"{path}.stddev", 0)
            if buff.get("mean") is not None and not _is_number(buff["mean"]):
                errors.append(f"{path}.mean must be a number or null")
        boolean(boss_buffs, "max_weapon_ranks",
                "enemy_randomization.boss_buffs.max_weapon_ranks")

    override = section("player_units_override")
    boolean(override, "enabled", "player_units_override.enabled")
    boolean(override, "include_overridden_in_recruitment",
            "player_units_override.include_overridden_in_recruitment")
    replacements = override.get("replacements", [])
    if replacements is None:
        replacements = []
    if not isinstance(replacements, list):
        errors.append("player_units_override.replacements must be a list")
    else:
        trainee_override_count = 0
        for index, entry in enumerate(replacements):
            if not isinstance(entry, dict):
                errors.append(f"player_units_override.replacements[{index}] must be a mapping")
                continue
            for key, enum_type in (("original", PID), ("replacement", PID), ("class", JID)):
                value = entry.get(key, "")
                field_path = f"player_units_override.replacements[{index}].{key}"
                if not isinstance(value, str):
                    errors.append(f"{field_path} must be a name string")
                elif value and value.strip().upper() not in enum_type.__members__:
                    errors.append(f"{field_path} is not a known {enum_type.__name__} name")
                elif (key == "class" and value
                      and JID[value.strip().upper()] in {
                          JID.JOURNEYMAN, JID.PUPIL, JID.RECRUIT,
                      }):
                    trainee_override_count += 1
        if trainee_override_count > 3:
            errors.append(
                "player_units_override.replacements may assign trainee classes "
                "to at most 3 playable units"
            )
    if "trainee_units" in override and override["trainee_units"] not in (None, []):
        errors.append(
            "player_units_override.trainee_units is unsupported; "
            "specify trainee classes in replacements instead"
        )

    if errors:
        raise ValueError("Invalid configuration:\n - " + "\n - ".join(errors))
