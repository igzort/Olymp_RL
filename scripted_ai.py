import math
from arena_env import (
    DIRS, R_A, DT, DRAFT_MS, PREP_MS, BUFF_IDS,
    DRAFT_ACTION_OFFSET, DRAFT_TICK_INTERVAL, MAX_SK,
)

HEAL_CLASSES = ("Cardinal", "Eva's Saint", "Shillien Saint", "Hierophant")
SAVE_NAMES = ("UD", "Ultimate Defense", "Vengeance", "Mirage", "Ultimate Evasion", "Arcane Shield", "Celestial Shield")
LIMIT_NAMES = ("Frenzy", "Zealot", "Guts", "Angelic Icon")
CTRL_FX = ("Stun", "Sleep", "Root", "Silence", "Mute", "Fear", "Anchor", "Bluff", "Paralyze", "TargetCancel")
DAMAGE_CATS = ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain")


def fx_names(s):
    fxs = s.get("effects") or []
    return {fx.get("name") for fx in fxs if isinstance(fx, dict)} | {str(fx) for fx in fxs if not isinstance(fx, dict)}


def best_dir(tx, ty):
    return max(range(1, 9), key=lambda k: DIRS[k][0] * tx + DIRS[k][1] * ty)


def _summons(u, mask):
    res = []
    for i, s in enumerate(u.skills[:MAX_SK]):
        if mask[10 + i] and (s.get("category") == "Summon" or "Summon" in fx_names(s) or s.get("summon")):
            res.append((i, s))
    res.sort(key=lambda t: (-(t[1].get("level") or 0), -(t[1].get("mp") or 0)))
    return res


def choose_action(env, u, e):
    mask = env.action_masks(u, e)
    dx, dy = e.x - u.x, e.y - u.y
    d = math.hypot(dx, dy) or 1.0
    now = env.t * DT

    if now < PREP_MS:
        if now < DRAFT_MS:
            if env.t >= getattr(env, "_next_draft_tick", 0):
                for b_idx in range(len(BUFF_IDS)):
                    if mask[DRAFT_ACTION_OFFSET + b_idx]:
                        return DRAFT_ACTION_OFFSET + b_idx
            return 0
        for i, _ in _summons(u, mask):
            return 10 + i
        for i, s in enumerate(u.skills[:MAX_SK]):
            if mask[10 + i] and s.get("targetType") == "SELF":
                return 10 + i
        return 0

    if u.pet_hp <= 0.0:
        for i, _ in _summons(u, mask):
            return 10 + i

    heal_thr = 0.70 if u.name in HEAL_CLASSES else 0.50
    if u.hp < u.max_hp * heal_thr:
        best_i, best_p = None, -1.0
        for i, s in enumerate(u.skills):
            if not mask[10 + i]:
                continue
            names = fx_names(s) | {str(s.get("name", ""))}
            if s.get("category") == "Heal" or "Heal" in names or "RestoreHp" in names:
                p = float(s.get("power") or 0)
                if p > best_p:
                    best_p, best_i = p, i
        if best_i is not None:
            return 10 + best_i
    if u.hp < u.max_hp * 0.35:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) in SAVE_NAMES:
                return 10 + i
    if u.hp <= u.max_hp * 0.30:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) in LIMIT_NAMES:
                return 10 + i

    enemy_ctrl = any(getattr(e, k, 0) > 0 for k in ("stun", "sleep", "root", "silence", "fear", "anchor", "paralyze"))
    if not enemy_ctrl and env.rng.random() < 0.75:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and any(c in fx_names(s) for c in CTRL_FX):
                return 10 + i

    dmg = []
    for i, s in enumerate(u.skills):
        if not mask[10 + i]:
            continue
        names = fx_names(s)
        if s.get("category") in DAMAGE_CATS or any("Damage" in str(fx) for fx in names):
            dmg.append((float(s.get("power") or 0), i))
    if dmg:
        dmg.sort(key=lambda t: -t[0])
        return 10 + dmg[0][1]
    for i, s in enumerate(u.skills):
        if mask[10 + i] and (s.get("category") == "Debuff" or "Debuff" in fx_names(s)):
            return 10 + i

    max_rng = max([u.auto_range] + [float(s.get("range") or 0) for s in u.skills])
    if max_rng > 300:
        if (not u.los(e)) or d > max(350.0, max_rng * 0.85):
            return best_dir(dx / d, dy / d) if u.root <= 0 else 0
        if d < 220 and u.root <= 0:
            if math.hypot(u.x, u.y) > R_A * 0.80:
                return best_dir(-dy / d, dx / d)
            return best_dir(-dx / d, -dy / d)
        if mask[9]:
            return 9
        return 0
    if d <= u.auto_range and mask[9]:
        return 9
    if d > 45 and u.root <= 0:
        return best_dir(dx / d, dy / d)
    return 0
