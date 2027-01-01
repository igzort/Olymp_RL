from arena_env import MAX_SK, PREP_MS, TARGET_ACTION_OFFSET

from .common import (
    ARCHER_CLASSES,
    BARD_CLASSES,
    DAGGER_CLASSES,
    DARK_ELF_AND_NECRO,
    HEAL_CLASSES,
    HYBRID_ORC_CLASSES,
    LIMIT_NAMES,
    MAGE_CLASSES,
    SAVE_NAMES,
    STUN_PARALYZE_CLASSES,
    SUMMON_CLASSES,
    TANK_CLASSES,
    BD_BASE_DANCES,
    SWS_BASE_SONGS,
    ORC_AND_SORC,
    _summons,
    can_toggle,
    is_heal,
)


def _bard_prep_allowed(u, e, name):
    ename = getattr(e, "name", "")
    is_arch = ename in ARCHER_CLASSES
    is_caster = ename in MAGE_CLASSES or ename in HEAL_CLASSES or ename in SUMMON_CLASSES or ename in HYBRID_ORC_CLASSES
    if name == "Deflect Arrow" and not is_arch:
        return False
    if u.name == "Spectral Dancer" and ("Dance of " in name or name == "Siren's Dance"):
        allowed = set(BD_BASE_DANCES)
        if is_arch or ename in DAGGER_CLASSES:
            allowed.add("Dance of Inspiration")
        if ename in ("Mystic Muse", "Eva's Saint"):
            allowed.add("Dance of Aqua Guard")
        return name in allowed
    if u.name == "Sword Muse" and "Song of " in name:
        if name == "Song of Silence":
            return False
        allowed = set(SWS_BASE_SONGS)
        if is_arch:
            allowed.add("Song of Water")
        elif not is_caster:
            allowed.add("Song of Vengeance")
        if ename in DARK_ELF_AND_NECRO:
            allowed.add("Song of Invocation")
        if ename in ORC_AND_SORC:
            allowed.add("Song of Flame Guard")
        return name in allowed
    return True


def _dagger_prep_allowed(u, e, name):
    if name in ("Vicious Stance", "Focus Skill Mastery"):
        return True
    if name in ("Accuracy", "Silent Move", "Chameleon Rest", "Relax", "Stealth", "Unlock", "Veil", "Rapid Shot", "Dash", "Mirage", "Dodge", "Counterattack", "Ultimate Evasion"):
        return False
    if u.name == "Wind Rider":
        if name == "Focus Chance":
            return True
        if name in ("Focus Death", "Focus Power"):
            return False
    elif u.name in ("Adventurer", "Ghost Hunter"):
        if name == "Focus Power":
            return True
        if name in ("Focus Chance", "Focus Death"):
            return False
    return True

def _heal_prep_allowed(u, e, name):
    ename = getattr(e, "name", "")
    is_caster = ename in MAGE_CLASSES or ename in HEAL_CLASSES or ename in SUMMON_CLASSES or ename in HYBRID_ORC_CLASSES
    is_phys = not is_caster
    if name == "Arcane Wisdom":
        return True
    bad = {
        "Berserker Spirit", "Kiss of Eva", "Repose", "Hold Undead", "Holy Weapon",
        "Invocation", "Erase", "Recharge", "Cleanse", "Purify", "Cure Poison",
        "Mystic Immunity", "Celestial Shield", "Balance Life", "Benediction", "Restore Life",
        "Might", "Greater Might", "Guidance", "Death Whisper", "Focus", "Vampiric Rage",
        "Spell Turning", "Mass Block Shield", "Mass Block Wind Walk", "Block Shield", "Block Wind Walk",
    }
    if name in bad:
        return False
    if name == "Shield" and u.name == "Cardinal" and is_phys:
        return False
    if name == "Greater Shield" and is_caster:
        return False
    if name in ("Divine Protection", "Holy Resistance"):
        return ename in DARK_ELF_AND_NECRO or ename in ("Phoenix Knight", "Cardinal", "Eva's Saint", "Hierophant", "Archmage", "Elemental Master")
    if name == "Unholy Resistance":
        return ename in DARK_ELF_AND_NECRO or ename in ("Spectral Master", "Soultaker", "Hell Knight", "Shilien Templar")
    if name == "Resist Fire":
        return ename in ("Archmage", "Dominator", "Doomcryer", "Titan", "Grand Khavatari", "Arcana Lord")
    if name == "Resist Aqua":
        return ename in ("Mystic Muse", "Eva's Saint", "Elemental Master")
    if name == "Resist Wind":
        return ename in ("Storm Screamer", "Spectral Master")
    if name == "Resist Shock":
        return ename in STUN_PARALYZE_CLASSES
    if name in ("Resist Poison", "Invigor"):
        return ename in DAGGER_CLASSES or ename in ("Spectral Dancer", "Soultaker", "Duelist")
    if name == "Arcane Protection":
        return is_caster
    return True


def _tank_prep_allowed(u, e, name):
    ename = getattr(e, "name", "")
    is_arch = ename in ARCHER_CLASSES
    is_dagger = ename in DAGGER_CLASSES
    is_caster = ename in MAGE_CLASSES or ename in HEAL_CLASSES or ename in SUMMON_CLASSES or ename in HYBRID_ORC_CLASSES
    is_phys = not is_caster
    if name in ("Ultimate Defense", "Vengeance", "Touch of Life", "Aura of Hate", "Aggression", "Sacrifice", "Relax"):
        return False
    if name == "Angelic Icon":
        return False  # PK_PREP_ICON: ???????? ????????? ??? RL-???????? (??????? u.name == "Phoenix Knight")
    if name == "Deflect Arrow":
        return is_arch
    if name == "Shield of Revenge":
        return is_phys
    if name == "Physical Mirror":
        return is_phys
    if name == "Magical Mirror":
        return is_caster
    if name == "Aegis Stance":
        return is_dagger
    if name == "Holy Armor":
        return ename in DARK_ELF_AND_NECRO
    if name == "Fortitude":
        return ename in STUN_PARALYZE_CLASSES
    if name in ("Shield Fortress", "Guard Stance"):
        return is_phys
    return True


def _mage_prep_allowed(u, e, name):
    ename = getattr(e, "name", "")
    is_caster = ename in MAGE_CLASSES or ename in HEAL_CLASSES or ename in SUMMON_CLASSES or ename in HYBRID_ORC_CLASSES
    is_phys = not is_caster
    if name in ("Seed of Fire", "Seed of Water", "Seed of Wind", "Concentration"):
        return True
    if name in ("Blazing Skin", "Freezing Skin"):
        return is_phys
    if name == "Resist Aqua":
        return ename in ("Mystic Muse", "Eva's Saint", "Elemental Master")
    if name == "Mana Regeneration":
        return u.name == "Mystic Muse"
    if name == "Might":
        return True
    return False


def choose_prep_action(u, e, mask, now, ret):
    # preparation phase: runs only before PREP_MS
    if now >= PREP_MS:
        return None
    if u.name not in ("Archmage", "Mystic Muse", "Storm Screamer"):
        for i, s in _summons(u, mask):
            if u.name == "Soultaker" and str(s.get("name", "")) not in ("Summon Corrupted Man", "Summon Reanimated Man"):
                continue
            return ret(10 + i)
    if u.name == "Soultaker" and getattr(u, "pet_hp", 0.0) > 0.0:
        for i, s in enumerate(u.skills[:MAX_SK]):
            if i in getattr(u, "_prep_used", set()):
                continue
            if str(s.get("name", "")) == "Servitor Wind Walk" and 10 + i < len(mask) and mask[10 + i]:
                if u.target != "PET" and mask[TARGET_ACTION_OFFSET + 1]:
                    return ret(TARGET_ACTION_OFFSET + 1)
                return ret(10 + i)
    if u.target != "SELF" and mask[TARGET_ACTION_OFFSET + 0]:
        for i, s in enumerate(u.skills[:MAX_SK]):
            if i in getattr(u, "_prep_used", set()):
                continue
            if s.get("targetType") in ("ONE", "PARTY_MEMBER") and not is_heal(s) and can_toggle(s, u):
                return ret(TARGET_ACTION_OFFSET + 0)
    for sa_nm in ("SA: Bless the Body", "SA: Mental Shield", "SA: Focus"):
        if sa_nm in getattr(u, "active_buffs", {}):
            continue
        for i, s in enumerate(u.skills[:MAX_SK]):
            if 10 + i < len(mask) and mask[10 + i] and str(s.get("name", "")) == sa_nm:
                return ret(10 + i)
    for i, s in enumerate(u.skills):
        if 10 + i < len(mask) and mask[10 + i] and str(s.get("name", "")) == "Clarity":
            return ret(10 + i)
    for i, s in enumerate(u.skills):
        if 10 + i < len(mask) and mask[10 + i] and str(s.get("name", "")) in ("Prophecy of Water", "Prophecy of Wind", "Prophecy of Fire", "Chant of Victory"):
            return ret(10 + i)
    if u.name in DAGGER_CLASSES:
        for t_nm in ("Vicious Stance", "Focus Skill Mastery"):
            for i, s in enumerate(u.skills):
                if 10 + i < len(mask) and mask[10 + i] and str(s.get("name", "")) == t_nm and t_nm not in getattr(u, "active_toggles", set()):
                    return ret(10 + i)
    for i, s in enumerate(u.skills[:MAX_SK]):
        if i in getattr(u, "_prep_used", set()):
            continue
        if (
            mask[10 + i]
            and not is_heal(s)
            and can_toggle(s, u)
            and (u.name not in TANK_CLASSES or _tank_prep_allowed(u, e, str(s.get("name", ""))))
            and (u.name not in BARD_CLASSES or _bard_prep_allowed(u, e, str(s.get("name", ""))))
            and (u.name not in HEAL_CLASSES or _heal_prep_allowed(u, e, str(s.get("name", ""))))
            and (u.name not in DAGGER_CLASSES or _dagger_prep_allowed(u, e, str(s.get("name", ""))))
            and (u.name not in MAGE_CLASSES or (s.get("operateType") != "T" and str(s.get("name", "")) != "Might" and _mage_prep_allowed(u, e, str(s.get("name", "")))))
            and str(s.get("name", "")) not in SAVE_NAMES
            and (str(s.get("name", "")) not in LIMIT_NAMES or now >= PREP_MS - 3000.0)
        ):
            return ret(10 + i)
    if u.name in MAGE_CLASSES:
        for i, s in enumerate(u.skills[:MAX_SK]):
            if i not in getattr(u, "_prep_used", set()) and 10 + i < len(mask) and mask[10 + i] and str(s.get("name", "")) == "Might":
                return ret(10 + i)
    return ret(0)
