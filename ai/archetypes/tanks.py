def choose_tank_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret):
    edebs = getattr(e, "active_debuffs", {})
    last_d = getattr(u, "_last_d", d)
    is_fleeing = (d > last_d + 2.5)
    # 0. Limit / Emergency self-buffs: Touch of Life at HP <= 45%, Angelic Icon at HP <= 30%
    if getattr(u, "target", None) != "ENEMY":
        u.target = "ENEMY"
    if u.hp <= u.max_hp * 0.45 and "Touch of Life" not in getattr(u, "active_buffs", {}) and getattr(u, "silence", 0.0) <= 0:
        for i, s in enumerate(u.skills):
            if str(s.get("name", "")) == "Touch of Life" and u.cd[i] <= 0 and u.hp > float(s.get("hpConsume") or 0.0) + 100.0:
                u.target = "SELF"
                return ret(10 + i)
    if u.hp <= u.max_hp * 1.00:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) == "Angelic Icon":
                return ret(10 + i)
    # 1. Aggression only: interrupt enemy self/pet cast without wasting MP on Aura of Hate
    if getattr(e, "target", None) in ("SELF", "PET") and getattr(e, "cast", None) is not None and getattr(e, "taunt", 0.0) <= 0 and d <= 600.0 and u.los(e):
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) == "Aggression":
                return ret(10 + i)
    # 2. Arrest / Shackle / Entangle / Hamstring: stop a fleeing target not under CC, in range, with LOS
    if is_fleeing and not enemy_ctrl and 120.0 < d <= 600.0 and u.los(e):
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) in ("Arrest", "Shackle", "Entangle", "Hamstring"):
                return ret(10 + i)
    reach = 200.0 if getattr(u, "ud", 0) > 0 else 36.0
    if d > reach:
        # close the distance: walk if free, otherwise auto-attack or use a ranged skill
        if u.root <= 0 and getattr(u, "ud", 0) <= 0:
            return ret(move_dir(dx / d, dy / d))
        if mask[9] and getattr(u, "auto_cd", 0.0) <= 0:
            return ret(9)
        for rng_nm in ("Lightning Strike", "Drain Health", "Freezing Strike", "Holy Strike"):
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) == rng_nm:
                    return ret(10 + i)
        return ret(0)
    # 3. In melee range: basic attack when ready
    if mask[9] and getattr(u, "auto_cd", 0.0) <= 0:
        return ret(9)
    # 4. Enemy stunned: heavy melee skills
    if getattr(e, "stun", 0.0) > 0:
        for atk_nm in ("Judgment", "Tribunal", "Power Strike", "Mortal Blow"):
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) == atk_nm:
                    return ret(10 + i)
        if mask[9]:
            return ret(9)
        return ret(0)
    # 5. CC attempts: Shield Slam -> Shield Stun / Shield Bash / Horror
    if not enemy_ctrl:
        for c_nm in ("Shield Slam", "Shield Stun", "Shield Bash", "Horror"):
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) == c_nm:
                    return ret(10 + i)
    # 6. Hex (or Cubic Hex) every 4s if missing; Touch of Death below 75% HP
    has_hex = ("Hex" in edebs or "Cubic Hex" in edebs)
    if not has_hex and (now - getattr(u, "_last_hex_t", -9999.0)) >= 4000.0:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) == "Hex":
                u._last_hex_t = now
                return ret(10 + i)
    if u.hp <= u.max_hp * 0.75:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) == "Touch of Death":
                return ret(10 + i)
    # 7. Finisher melee skills
    for atk_nm in ("Judgment", "Tribunal", "Power Strike"):
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) == atk_nm:
                return ret(10 + i)
    if mask[9]:
        return ret(9)
    return ret(0)
