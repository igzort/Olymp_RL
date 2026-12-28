from ai.common import choose_default_combat

def choose_bard_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret):
    if u.name == "Spectral Dancer":
        if getattr(e, "target", None) in ("SELF", "PET") and getattr(e, "cast", None) is not None and getattr(e, "taunt", 0.0) <= 0 and d <= 600.0 and u.los(e):
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) == "Aggression":
                    return ret(10 + i)
    return choose_default_combat(u, e, mask, d, dx, dy, enemy_ctrl, move_dir, ret)
