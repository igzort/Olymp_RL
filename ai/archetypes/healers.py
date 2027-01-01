from arena_env import TARGET_ACTION_OFFSET
from ai.common import (
    ARCHER_CLASSES,
    HEAL_CLASSES,
    HYBRID_ORC_CLASSES,
    MAGE_CLASSES,
    SUMMON_CLASSES,
)

def _cast_by_name(u, mask, names, ret):
    for nm in names:
        for i, s in enumerate(u.skills):
            if 10 + i < len(mask) and mask[10 + i] and str(s.get("name", "")) == nm:
                return ret(10 + i)
    return None

def choose_healer_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret):
    if getattr(u, "cast", None) is not None:
        return ret(0)

    ename = getattr(e, "name", "")
    is_mage_opp = ename in MAGE_CLASSES
    is_ranged_opp = (
        ename in MAGE_CLASSES
        or ename in ARCHER_CLASSES
        or ename in HEAL_CLASSES
        or ename in SUMMON_CLASSES
        or ename in HYBRID_ORC_CLASSES
    )
    is_phys_opp = (
        ename not in MAGE_CLASSES
        and ename not in HEAL_CLASSES
        and ename not in SUMMON_CLASSES
        and ename not in HYBRID_ORC_CLASSES
    )
    edebs = getattr(e, "active_debuffs", {}) or {}
    togs = getattr(u, "active_toggles", set()) or set()

    # 1. Arcane Wisdom first priority on all 4 healers (off only at critical <12% HP)
    if "Arcane Wisdom" in togs and u.hp < u.max_hp * 0.12:
        act = _cast_by_name(u, mask, ("Arcane Wisdom",), ret)
        if act is not None:
            return act
    elif "Arcane Wisdom" not in togs and u.hp > u.max_hp * 0.20:
        act = _cast_by_name(u, mask, ("Arcane Wisdom",), ret)
        if act is not None:
            return act

    # 2. Hierophant: Mystic Immunity in the opening seconds of combat (SELF)
    if u.name == "Hierophant" and not getattr(u, "_used_mystic_imm", False):
        for i, s in enumerate(u.skills):
            if 10 + i < len(mask) and mask[10 + i] and str(s.get("name", "")) == "Mystic Immunity":
                if u.target != "SELF" and mask[TARGET_ACTION_OFFSET + 0]:
                    return ret(TARGET_ACTION_OFFSET + 0)
                u._used_mystic_imm = True
                return ret(10 + i)

    # 3. Critical saves on Cardinal (<25% HP)
    if u.name == "Cardinal" and u.hp < u.max_hp * 0.25:
        has_save = any(
            str(s.get("name", "")) in ("Celestial Shield", "Benediction") and u.cd[i] <= 0 and u.mp >= float(s.get("mp") or 0)
            for i, s in enumerate(u.skills) if 10 + i < len(mask)
        )
        if has_save and u.target != "SELF" and mask[TARGET_ACTION_OFFSET + 0]:
            return ret(TARGET_ACTION_OFFSET + 0)
        act = _cast_by_name(u, mask, ("Celestial Shield", "Benediction"), ret)
        if act is not None:
            return act
        if getattr(e, "hp", 0.0) > getattr(e, "max_hp", 1.0) * 0.75:
            act = _cast_by_name(u, mask, ("Balance Life",), ret)
            if act is not None:
                return act

    # 4. Self-heal when HP < 90%: emergency (<45% HP) or alternating with offensive casts (45%-90% HP)
    if u.hp < u.max_hp * 0.90:
        need_heal_now = (u.hp < u.max_hp * 0.45) or (not getattr(u, "_healed_last", False))
        if need_heal_now:
            heal_names = ("Greater Battle Heal", "Major Heal", "Greater Heal", "Battle Heal")
            has_ready_heal = any(
                str(s.get("name", "")) in heal_names and u.cd[i] <= 0 and u.mp >= float(s.get("mp") or 0)
                for i, s in enumerate(u.skills) if 10 + i < len(mask)
            )
            if has_ready_heal:
                if u.target != "SELF" and mask[TARGET_ACTION_OFFSET + 0]:
                    return ret(TARGET_ACTION_OFFSET + 0)
                for i, s in enumerate(u.skills):
                    if 10 + i < len(mask) and mask[10 + i] and str(s.get("name", "")) in heal_names:
                        u._healed_last = True
                        return ret(10 + i)

    # 5. Target ENEMY for offensive spells
    if u.target != "ENEMY" and mask[TARGET_ACTION_OFFSET + 2]:
        return ret(TARGET_ACTION_OFFSET + 2)

    # 6. LoS & priority closing to Trance range (<=580) vs ranged classes on Cardinal / Eva's Saint
    if not u.los(e):
        if u.root <= 0:
            return ret(move_dir(dx / max(d, 1.0), dy / max(d, 1.0)))
        return ret(0)
    if is_ranged_opp and u.name in ("Cardinal", "Eva's Saint") and not enemy_ctrl and d > 580.0 and u.root <= 0:
        return ret(move_dir(dx / max(d, 1.0), dy / max(d, 1.0)))
    if d > 850.0 and u.root <= 0:
        return ret(move_dir(dx / max(d, 1.0), dy / max(d, 1.0)))

    # 7. Cardinal: Magical Backfire first priority! Retry every 4s vs mages, every 10s vs others until landed
    if u.name == "Cardinal" and "Magical Backfire" not in edebs and d <= 600.0:
        bf_cd = 4000.0 if is_mage_opp else 10000.0
        if (now - getattr(u, "_last_backfire_t", -99999.0)) >= bf_cd:
            act = _cast_by_name(u, mask, ("Magical Backfire",), ret)
            if act is not None:
                u._last_backfire_t = now
                u._healed_last = False
                return act

    # 8. Block Wind Walk once vs melee classes (100% land rate by PTS)
    if not is_ranged_opp and not getattr(u, "_used_block_ww", False) and d <= 600.0:
        act = _cast_by_name(u, mask, ("Mass Block Wind Walk", "Block Wind Walk"), ret)
        if act is not None:
            u._used_block_ww = True
            u._healed_last = False
            return act

    # 9. Wind Shackle vs physical classes (Eva's Saint / Shilien Saint)
    if is_phys_opp and "Wind Shackle" not in edebs and d <= 600.0:
        act = _cast_by_name(u, mask, ("Wind Shackle",), ret)
        if act is not None:
            u._healed_last = False
            return act

    # 10. Mana Burn on CD while enemy MP >= 5% (disable MB when enemy MP < 5%)
    e_mp = float(getattr(e, "mp", 0.0))
    e_max_mp = max(float(getattr(e, "max_mp", 1.0)), 1.0)
    if e_mp >= e_max_mp * 0.05 and d <= 900.0:
        act = _cast_by_name(u, mask, ("Mana Burn",), ret)
        if act is not None:
            u._healed_last = False
            return act

    # 11. Third priority: Trance (Cardinal / Eva's Saint, NO Dryad Root) or Dryad Root / Fear (PP / SE, NOT vs ranged)
    if not enemy_ctrl and d <= 600.0:
        if u.name in ("Cardinal", "Eva's Saint"):
            act = _cast_by_name(u, mask, ("Trance",), ret)
            if act is not None:
                u._healed_last = False
                return act
        else:
            if u.name == "Hierophant":
                act = _cast_by_name(u, mask, ("Word of Fear",), ret)
                if act is not None:
                    u._healed_last = False
                    return act
            if not is_ranged_opp:
                act = _cast_by_name(u, mask, ("Dryad Root",), ret)
                if act is not None:
                    u._healed_last = False
                    return act

    # 12. Kite melee if too close and not controlled
    if not is_ranged_opp and d < 360.0 and not enemy_ctrl and u.root <= 0:
        return ret(move_dir(-dx / max(d, 1.0), -dy / max(d, 1.0)))

    # 13. Offensive LS nuke while Mana Burn is on CD or enemy MP < 5%
    act = _cast_by_name(u, mask, ("Augment: Prominence", "Wind Strike", "Ice Bolt"), ret)
    if act is not None:
        u._healed_last = False
        return act

    return ret(0)
