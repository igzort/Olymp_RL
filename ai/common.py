import math
from arena_env import DIRS, R_A, ARENA_W, ARENA_H, DT, PREP_MS, MAX_SK, COLS, TARGET_ACTION_OFFSET

HEAL_CLASSES = ("Cardinal", "Eva's Saint", "Shilien Saint", "Shillien Saint", "Hierophant")
SUMMON_CLASSES = ("Arcana Lord", "Elemental Master", "Spectral Master")
MAGE_CLASSES = ("Archmage", "Soultaker", "Mystic Muse", "Storm Screamer")
ARCHER_CLASSES = ("Sagittarius", "Moonlight Sentinel", "Ghost Sentinel")
HYBRID_ORC_CLASSES = ("Dominator", "Doomcryer")

SAVE_NAMES = ("Ultimate Defense", "Vengeance", "Ultimate Evasion", "Dodge", "Counterattack", "Mirage", "Arcane Shield")
LIMIT_NAMES = ("Frenzy", "Zealot", "Guts", "Angelic Icon")
CTRL_FX = ("Stun", "Sleep", "Root", "Silence", "Mute", "Fear", "Anchor", "Bluff", "Paralyze")
DAMAGE_CATS = ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain")
HEAL_SKIP_NAMES = ("Self Heal", "Group Heal")
TANK_CLASSES = ("Phoenix Knight", "Hell Knight", "Eva's Templar", "Shilien Templar")
DAGGER_CLASSES = ("Adventurer", "Wind Rider", "Ghost Hunter")
DARK_ELF_AND_NECRO = ("Soultaker", "Shilien Templar", "Shilien Saint", "Shillien Saint", "Spectral Dancer", "Ghost Hunter", "Ghost Sentinel", "Spectral Master", "Storm Screamer")
STUN_PARALYZE_CLASSES = (
    "Phoenix Knight", "Hell Knight", "Eva's Templar", "Shilien Templar",
    "Sagittarius", "Moonlight Sentinel", "Ghost Sentinel",
    "Titan", "Grand Khavatari", "Dreadnought", "Duelist",
    "Fortune Seeker", "Maestro", "Soultaker", "Storm Screamer", "Adventurer", "Wind Rider", "Ghost Hunter"
)

BARD_CLASSES = ("Spectral Dancer", "Sword Muse")
ORC_AND_SORC = ("Archmage", "Titan", "Grand Khavatari", "Dominator", "Doomcryer")

FIGHTER_CLASSES = ("Titan", "Grand Khavatari", "Duelist", "Dreadnought", "Fortune Seeker", "Maestro")
ORC_MYSTIC_CLASSES = ("Dominator", "Doomcryer")

BD_BASE_DANCES = ("Dance of Fire", "Dance of Fury", "Dance of the Warrior", "Dance of the Vampire", "Dance of Light", "Dance of Concentration")
SWS_BASE_SONGS = ("Song of Champion", "Song of Hunter", "Song of Earth", "Song of Warding", "Song of Vitality", "Song of Wind")


def fx_names(s):
    fxs = s.get("effects") or []
    return {fx.get("name") for fx in fxs if isinstance(fx, dict)} | {str(fx) for fx in fxs if not isinstance(fx, dict)}


def is_heal(s):
    return s.get("category") == "Heal" or "Heal" in (fx_names(s) | {str(s.get("name", ""))}) or "RestoreHp" in fx_names(s)


def can_toggle(s, u):
    if s.get("operateType") == "T":
        max_tog = 3 if getattr(u, "name", "") == "Phoenix Knight" else 2
        return s.get("name") not in u.active_toggles and len(u.active_toggles) < max_tog
    return True


def best_dir(tx, ty):
    return max(range(1, 9), key=lambda k: DIRS[k][0] * tx + DIRS[k][1] * ty)


def _summons(u, mask):
    res = []
    for i, s in enumerate(u.skills[:MAX_SK]):
        if mask[10 + i] and (s.get("category") == "Summon" or "Summon" in fx_names(s) or s.get("summon")):
            res.append((i, s))
    res.sort(key=lambda t: ("Cubic" in str(t[1].get("name", "")), -(t[1].get("level") or 0), -(t[1].get("mp") or 0)))
    return res


def _ctrl_idxs(u, mask):
    out = []
    for i, s in enumerate(u.skills):
        if not mask[10 + i]:
            continue
        nm = str(s.get("name", ""))
        if nm == "Dance of Medusa":
            continue
        if any(c in fx_names(s) for c in CTRL_FX):
            out.append(i)
    out.sort(key=lambda idx: 0 if str(u.skills[idx].get("name", "")) == "Song of Silence" else 1)
    return out


def _debuff_idxs(u, mask):
    out = []
    for i, s in enumerate(u.skills):
        if mask[10 + i] and str(s.get("name", "")) not in ("Aura of Hate", "Aggression") and (s.get("category") == "Debuff" or "Debuff" in fx_names(s)):
            out.append(i)

    def _prio(idx):
        nm = str(u.skills[idx].get("name", ""))
        if nm == "Hex":
            return 0
        if nm in ("Power Break", "Judgment", "Tribunal", "Violent Temper"):
            return 1
        return 2

    out.sort(key=_prio)
    return out


def _dmg_idxs(u, mask):
    out = []
    for i, s in enumerate(u.skills):
        if mask[10 + i] and s.get("category") in DAMAGE_CATS:
            out.append((float(s.get("power") or 0), i))
    out.sort(key=lambda t: -t[0])
    return out


def compute_move_dir(env, u, e, tx, ty, dx, dy, d):
    if u.root > 0 or getattr(u, "ud", 0) > 0:
        return 0
    pillars = getattr(env, "pillars", []) or []
    urad = float(getattr(u, "rad", 24.0))
    if not u.los(e) and d > 60:
        blocker = None
        best_proj = float("inf")
        for cx, cy, cr in pillars:
            vx, vy = cx - u.x, cy - u.y
            proj = (vx * dx + vy * dy) / d
            if 0.0 < proj < d:
                perp = abs(vx * dy - vy * dx) / d
                if perp < cr + urad + 8.0 and proj < best_proj:
                    best_proj = proj
                    blocker = (cx, cy, cr)
        if blocker is not None:
            cx, cy, cr = blocker
            rx, ry = u.x - cx, u.y - cy
            dc = math.hypot(rx, ry) or 1.0
            sd = getattr(u, "_evade_sd", 0)
            if sd == 0:
                sd = 1 if (rx * dy - ry * dx) >= 0 else -1
                u._evade_sd = sd
            # evade around the pillar blocker: tangent plus outward bias
            tang_x, tang_y = -sd * (ry / dc), sd * (rx / dc)
            out_bias = 0.45 if dc < (cr + urad + 25.0) else 0.15
            tx = tang_x + (rx / dc) * out_bias
            ty = tang_y + (ry / dc) * out_bias
        else:
            sd = getattr(u, "_evade_sd", 0) or (1 if (u.x * dy - u.y * dx) >= 0 else -1)
            u._evade_sd = sd
            tx, ty = -sd * dy / d, sd * dx / d
    else:
        u._evade_sd = 0

    if abs(u.x + tx * 28.0) >= ARENA_W - 26.0 or abs(u.y + ty * 28.0) >= ARENA_H - 26.0:
        cx_dir = -u.x / (math.hypot(u.x, u.y) or 1.0)
        cy_dir = -u.y / (math.hypot(u.x, u.y) or 1.0)
        tx, ty = tx * 0.35 + cx_dir * 0.85, ty * 0.35 + cy_dir * 0.85

    norm = math.hypot(tx, ty) or 1.0
    tx, ty = tx / norm, ty / norm
    # snap to nearest of 8 movement dirs; fall back to best_dir if all blocked
    best_k = 0
    best_dot = -999.0
    for k in range(1, 9):
        kx, ky = DIRS[k]
        nx, ny = u.x + kx * 22.0, u.y + ky * 22.0
        if any(math.hypot(nx - cx, ny - cy) < cr + 11.0 for cx, cy, cr in pillars):
            continue
        dot = kx * tx + ky * ty
        if dot > best_dot:
            best_dot = dot
            best_k = k
    return best_k if best_k != 0 else best_dir(tx, ty)


def choose_default_combat(u, e, mask, d, dx, dy, enemy_ctrl, move_dir, ret):
    if d > 36.0:
        for i, s in enumerate(u.skills):
            if not mask[10 + i]:
                continue
            name = str(s.get("name", ""))
            if name == "Dash":
                return ret(10 + i)
        if not enemy_ctrl and d <= 600:
            for i in _ctrl_idxs(u, mask):
                if str(u.skills[i].get("name", "")) in ("Arrest", "Shackle", "Shield Slam", "Shield Stun", "Stunning Fist", "Hammer Crush"):
                    return ret(10 + i)
        if u.root <= 0:
            return ret(move_dir(dx / d, dy / d))
        for _, i in _dmg_idxs(u, mask):
            return ret(10 + i)
        if mask[9]:
            return ret(9)
        return ret(0)
    if not enemy_ctrl:
        for i in _ctrl_idxs(u, mask):
            return ret(10 + i)
    for i in _debuff_idxs(u, mask):
        dnm = str(u.skills[i].get("name", ""))
        if dnm == "Hex" and ("Hex" in getattr(e, "active_debuffs", {}) or "Cubic Hex" in getattr(e, "active_debuffs", {})):
            continue
        if dnm in ("Hex", "Power Break", "Judgment", "Tribunal", "Violent Temper", "Poison Blade Dance", "Poison"):
            return ret(10 + i)
    for _, i in _dmg_idxs(u, mask):
        return ret(10 + i)
    if mask[9]:
        return ret(9)
    return ret(0)