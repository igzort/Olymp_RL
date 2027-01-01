from arena_env import ARENA_W, ARENA_H
import math

from ai.common import (
    HYBRID_ORC_CLASSES,
    HEAL_CLASSES,
    MAGE_CLASSES,
    SUMMON_CLASSES,
)


def choose_dagger_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret):
    ename = getattr(e, "name", "")
    is_phys_opp = ename not in MAGE_CLASSES and ename not in HEAL_CLASSES and ename not in SUMMON_CLASSES and ename not in HYBRID_ORC_CLASSES
    edebs = getattr(e, "active_debuffs", {})

    _big_hit_recent = (now - getattr(u, '_last_big_hit_t', -99999.0)) <= 4000.0
    _sv_list = ('Mirage', 'Dodge', 'Counterattack') if is_phys_opp else ('Mirage',)
    _has_ready_sv = False
    for sv_nm in _sv_list:
        for i, s in enumerate(u.skills):
            if 10 + i < len(mask) and str(s.get('name', '')) == sv_nm:
                if mask[10 + i]:
                    _has_ready_sv = True
                    if u.hp < u.max_hp * 0.85 or _big_hit_recent:
                        return ret(10 + i)
    if d <= 900.0:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) == "Ultimate Evasion":
                return ret(10 + i)

    if not u.los(e):
        if u.root <= 0:
            sd = 1 if (u.x * dy - u.y * dx) >= 0 else -1
            return ret(move_dir(-sd * dy / d + 0.35 * dx / d, sd * dx / d + 0.35 * dy / d))
        return ret(0)

    in_stealth = "Stealth" in getattr(u, "active_buffs", {})
    if d > 140.0:
        if getattr(u, "_chase_start_t", None) is None:
            u._chase_start_t = now
        elif not in_stealth and (now - u._chase_start_t) >= 3000.0:
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) == "Dash":
                    u._chase_start_t = now
                    return ret(10 + i)
    else:
        u._chase_start_t = None

    if not in_stealth and 140.0 < d <= 750.0:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) == "Stealth":
                return ret(10 + i)

    bx = e.x - 22.0 * math.cos(getattr(e, "facing", 0.0))
    by = e.y - 22.0 * math.sin(getattr(e, "facing", 0.0))
    wall_blocked = (abs(bx) > ARENA_W - 22.0 or abs(by) > ARENA_H - 22.0)
    if wall_blocked:
        bx, by = e.x, e.y
    bdx, bdy = bx - u.x, by - u.y
    bd = math.hypot(bdx, bdy) or 1.0

    if d > 36.0:
        if not in_stealth and 80.0 < d <= 600.0 and getattr(e, "cast", None) is not None:
            for turn_nm in ("Switch", "Trick"):
                if turn_nm == "Trick" and d > 400.0:
                    continue
                for i, s in enumerate(u.skills):
                    if mask[10 + i] and str(s.get("name", "")) == turn_nm:
                        return ret(10 + i)
        if u.root <= 0:
            return ret(move_dir(bdx / bd, bdy / bd))
        if mask[9]:
            return ret(9)
        return ret(0)

    ang = abs((math.atan2(u.y - e.y, u.x - e.x) - getattr(e, "facing", 0.0) + math.pi) % (2.0 * math.pi) - math.pi)
    is_behind = (ang > 2.0 * math.pi / 3.0)

    if in_stealth:
        if is_behind:
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) == "Backstab":
                    return ret(10 + i)
        if u.root <= 0 and bd > 6.0:
            return ret(move_dir(bdx / bd, bdy / bd))
        return ret(0)

    if is_behind:
        for blow_nm in ("Backstab", "Lethal Blow", "Deadly Blow", "Blinding Blow", "Critical Blow", "Mortal Blow"):
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) == blow_nm:
                    return ret(10 + i)
    elif enemy_ctrl:
        for blow_nm in ("Lethal Blow", "Deadly Blow", "Blinding Blow", "Critical Blow", "Mortal Blow"):
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) == blow_nm:
                    return ret(10 + i)
    else:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) == "Bluff":
                return ret(10 + i)
        if getattr(e, "cast", None) is not None:
            for turn_nm in ("Switch", "Trick"):
                for i, s in enumerate(u.skills):
                    if mask[10 + i] and str(s.get("name", "")) == turn_nm:
                        return ret(10 + i)
        for blow_nm in ("Blinding Blow", "Lethal Blow", "Deadly Blow", "Critical Blow"):
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) == blow_nm:
                    return ret(10 + i)
        if mask[9]:
            return ret(9)
        if not wall_blocked and u.root <= 0 and bd > 14.0:
            return ret(move_dir(bdx / bd, bdy / bd))

    if mask[9]:
        return ret(9)

    if "Hex" not in edebs and (now - getattr(u, "_last_hex_t", -99999.0)) >= 6000.0:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) == "Hex":
                u._last_hex_t = now
                return ret(10 + i)
    if is_phys_opp and "Sand Bomb" not in edebs and (now - getattr(u, "_last_sb_t", -99999.0)) >= 15000.0:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) == "Sand Bomb":
                u._last_sb_t = now
                return ret(10 + i)
    if is_phys_opp and "Power Break" not in edebs and (now - getattr(u, "_last_pb_t", -99999.0)) >= 15000.0:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) == "Power Break":
                u._last_pb_t = now
                return ret(10 + i)
    return ret(0)
