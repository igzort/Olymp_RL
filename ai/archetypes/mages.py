import math
from arena_env import TARGET_ACTION_OFFSET

NECRO_USE_BANES = True
NECRO_USE_ARCANE_POWER = True
NECRO_USE_DARK_VORTEX = True  # ???????? ????????? ??? ?????? RL-???????? (??????? True)
from ai.common import (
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


def choose_mage_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret):
    if getattr(u, "cast", None) is not None:
        return ret(0)
    ename = getattr(e, "name", "")
    is_magic_opp = (
        ename in MAGE_CLASSES
        or ename in SUMMON_CLASSES
        or ename in HEAL_CLASSES
        or ename in HYBRID_ORC_CLASSES
    )
    edebs = getattr(e, "active_debuffs", {}) or {}
    ebuffs = getattr(e, "active_buffs", {}) or {}
    togs = getattr(u, "active_toggles", set()) or set()

    # 1. Start of fight: turn on toggles (Arcane Power uses HP; Transfer Pain for Necro)
    if "Arcane Power" in togs and u.hp < u.max_hp * 0.12:
        act = _cast_by_name(u, mask, ("Arcane Power",), ret)
        if act is not None:
            return act
    elif (u.name != "Soultaker" or NECRO_USE_ARCANE_POWER) and "Arcane Power" not in togs and u.hp > u.max_hp * 0.20:
        act = _cast_by_name(u, mask, ("Arcane Power",), ret)
        if act is not None:
            return act

    if u.name == "Soultaker" and getattr(u, "pet_hp", 0.0) > 0.0 and "Transfer Pain" not in togs:
        act = _cast_by_name(u, mask, ("Transfer Pain",), ret)
        if act is not None:
            return act

    # 2. Target ENEMY immediately
    if u.target != "ENEMY" and mask[TARGET_ACTION_OFFSET + 2]:
        return ret(TARGET_ACTION_OFFSET + 2)

    # 3. Keep within Transfer Pain range (<=850 of 1000) to own summon on Soultaker, and move only if no LoS or out of range (>850)
    if u.name == "Soultaker" and getattr(u, "pet_hp", 0.0) > 0.0 and u.root <= 0:
        px, py = getattr(u, "pet_x", u.x), getattr(u, "pet_y", u.y)
        pdist = math.hypot(px - u.x, py - u.y)
        if pdist >= 980.0:
            return ret(move_dir((px - u.x) / pdist, (py - u.y) / pdist))
    if not u.los(e):
        if u.root <= 0:
            return ret(move_dir(dx / max(d, 1.0), dy / max(d, 1.0)))
        return ret(0)
    if d > 850.0 and u.root <= 0:
        return ret(move_dir(dx / max(d, 1.0), dy / max(d, 1.0)))

    # 3b. Kite enemy when d <= 600.0: burst-run along perimeter/open space with periodic stops to cast
    if d <= 600.0 and u.root <= 0:
        kite_run_until = getattr(u, "_kite_run_until", 0.0)
        kite_stop_until = getattr(u, "_kite_stop_until", 0.0)
        if now >= kite_stop_until and now >= kite_run_until:
            u._kite_run_until = now + 600.0
            u._kite_stop_until = now + 850.0
            kite_run_until = u._kite_run_until
        if now < kite_run_until:
            best_act = None
            best_score = -1e18
            step_probe = 65.0
            for vx, vy in ((0.0, 1.0), (0.707, 0.707), (1.0, 0.0), (0.707, -0.707), (0.0, -1.0), (-0.707, -0.707), (-1.0, 0.0), (-0.707, 0.707)):
                nx = max(-585.0, min(585.0, u.x + vx * step_probe))
                ny = max(-445.0, min(445.0, u.y + vy * step_probe))
                wall_pen = 0.0
                if abs(u.x + vx * step_probe) > 585.0:
                    wall_pen += 220.0
                if abs(u.y + vy * step_probe) > 445.0:
                    wall_pen += 220.0
                if math.hypot(nx, ny) < 118.0:
                    wall_pen += 500.0
                nd = math.hypot(e.x - nx, e.y - ny)
                # Prefer keeping LoS with enemy so we don't break casts behind center pillar
                los_bonus = 40.0 if not (math.hypot(nx, ny) < 150.0 and (nx * e.x + ny * e.y) < 0) else 0.0
                sc = nd + los_bonus - wall_pen
                if sc > best_score:
                    best_score = sc
                    best_act = move_dir(vx, vy)
            if best_act is not None:
                return ret(best_act)

    # 4. Highest priority vs magical classes on Soultaker & Storm Screamer: Silence / Arcane Chaos / Curse of Doom
    if is_magic_opp and u.name in ("Soultaker", "Storm Screamer") and d <= 600.0:
        for prio_cc in ("Silence", "Arcane Chaos", "Curse of Doom"):
            if prio_cc not in edebs:
                act = _cast_by_name(u, mask, (prio_cc,), ret)
                if act is not None:
                    return act

    # 5. Cancellation (once every 10 seconds when enemy has buffs and is in range)
    total_ebuffs = len(ebuffs) + len(getattr(e, "drafted_buffs", []) or [])
    if u.name in ("Archmage", "Mystic Muse") and total_ebuffs >= 1 and d <= 600.0 and (now - getattr(u, "_last_cancel_t", -99999.0)) >= 10000.0:
        act = _cast_by_name(u, mask, ("Cancellation",), ret)
        if act is not None:
            u._last_cancel_t = now
            return act

    # 6. Soultaker: Mass Mage Bane & Mass Warrior Bane once each when enemy is in range (<= 200)
    if NECRO_USE_BANES and u.name == "Soultaker" and d <= 200.0:
        if not getattr(u, "_used_mage_bane", False):
            act = _cast_by_name(u, mask, ("Mass Mage Bane",), ret)
            if act is not None:
                u._used_mage_bane = True
                return act
        if not getattr(u, "_used_warrior_bane", False):
            act = _cast_by_name(u, mask, ("Mass Warrior Bane",), ret)
            if act is not None:
                u._used_warrior_bane = True
                return act

    # 7. Surrenders / Curse Gloom (initial cast + retry every 10s)
    if u.name == "Archmage":
        surr_list = ("Surrender To Fire",)
    elif u.name == "Mystic Muse":
        surr_list = ("Surrender To Water",)
    elif u.name == "Storm Screamer":
        surr_list = ("Surrender To Wind",)
    else:
        surr_list = ("Curse Gloom",)

    if (now - getattr(u, "_last_surrender_t", -99999.0)) >= 10000.0:
        for sr in surr_list:
            if sr not in edebs:
                act = _cast_by_name(u, mask, (sr,), ret)
                if act is not None:
                    u._last_surrender_t = now
                    return act

    # 8. Class-specific Vortex immediately after Surrender / Curse Gloom
    if u.name == "Archmage":
        vortices = ("Fire Vortex",)
    elif u.name == "Mystic Muse":
        vortices = ("Ice Vortex", "Light Vortex")
    elif u.name == "Storm Screamer":
        vortices = ("Wind Vortex",)
    else:
        vortices = ("Dark Vortex",)
    if (u.name != "Soultaker" or NECRO_USE_DARK_VORTEX) and not any(vx in edebs for vx in vortices):
        act = _cast_by_name(u, mask, vortices, ret)
        if act is not None:
            return act

    # 9. Heavy long-CD nukes right after Vortex
    heavy_nukes = (
        "Inferno",
        "Elemental Symphony",
        "Elemental Assault",
        "Aura Symphony",
        "Blizzard",
        "Demon Wind",
    )
    act = _cast_by_name(u, mask, heavy_nukes, ret)
    if act is not None:
        return act

    # 10. Body To Mind when MP < 50 (Battle Heal disabled for test)
    if u.mp < 50.0 and u.hp > 750.0:
        act = _cast_by_name(u, mask, ("Body To Mind",), ret)
        if act is not None:
            return act

    # 11. Close-range (<200): Aura Flash on CD has max priority among spam skills
    if d < 200.0:
        act = _cast_by_name(u, mask, ("Aura Flash",), ret)
        if act is not None:
            return act

    # 12. Spam nukes (Soultaker & Storm Screamer: Vampiric Claw only when HP < 85%; switch to Curse Death Link when HP < 48%)
    if u.name == "Soultaker":
        if u.hp < u.max_hp * 0.48:
            spam_nukes = ("Curse Death Link", "Vampiric Claw")
        elif u.hp < u.max_hp * 0.85:
            spam_nukes = ("Death Spike", "Vampiric Claw")
        else:
            spam_nukes = ("Death Spike",)
    elif u.name == "Storm Screamer":
        if u.hp < u.max_hp * 0.48:
            spam_nukes = ("Curse Death Link", "Vampiric Claw", "Shadow Flare")
        elif u.hp < u.max_hp * 0.85:
            spam_nukes = ("Hurricane", "Vampiric Claw", "Shadow Flare", "Death Spike")
        else:
            spam_nukes = ("Hurricane", "Shadow Flare", "Death Spike")
    else:
        spam_nukes = (
            "Prominence",
            "Hydro Blast",
            "Solar Flare",
            "Aura Flare",
        )

    act = _cast_by_name(u, mask, spam_nukes, ret)
    if act is not None:
        return act

    return ret(0)
