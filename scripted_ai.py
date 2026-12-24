import math
from arena_env import DIRS, R_A, DT, PREP_MS, MAX_SK, COLS, TARGET_ACTION_OFFSET

HEAL_CLASSES = ("Cardinal", "Eva's Saint", "Shillien Saint", "Hierophant")
SUMMON_CLASSES = ("Arcana Lord", "Elemental Master", "Spectral Master")
MAGE_CLASSES = ("Archmage", "Soultaker", "Mystic Muse", "Storm Screamer")
ARCHER_CLASSES = ("Sagittarius", "Moonlight Sentinel", "Ghost Sentinel")
HYBRID_ORC_CLASSES = ("Dominator", "Doomcryer")

SAVE_NAMES = ("Ultimate Defense", "Vengeance", "Ultimate Evasion", "Dodge", "Counterattack", "Mirage", "Arcane Shield")
LIMIT_NAMES = ("Frenzy", "Zealot", "Guts", "Angelic Icon")
CTRL_FX = ("Stun", "Sleep", "Root", "Silence", "Mute", "Fear", "Anchor", "Bluff", "Paralyze")
DAMAGE_CATS = ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain")
HEAL_SKIP_NAMES = ("Self Heal", "Group Heal")


def fx_names(s):
    fxs = s.get("effects") or []
    return {fx.get("name") for fx in fxs if isinstance(fx, dict)} | {str(fx) for fx in fxs if not isinstance(fx, dict)}


def is_heal(s):
    return s.get("category") == "Heal" or "Heal" in (fx_names(s) | {str(s.get("name", ""))}) or "RestoreHp" in fx_names(s)


def can_toggle(s, u):
    if s.get("operateType") == "T":
        return s.get("name") not in u.active_toggles and len(u.active_toggles) < 2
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
        if mask[10 + i] and any(c in fx_names(s) for c in CTRL_FX):
            out.append(i)
    return out


def _debuff_idxs(u, mask):
    out = []
    for i, s in enumerate(u.skills):
        if mask[10 + i] and (s.get("category") == "Debuff" or "Debuff" in fx_names(s)):
            out.append(i)
    return out


def _dmg_idxs(u, mask):
    out = []
    for i, s in enumerate(u.skills):
        if mask[10 + i] and s.get("category") in DAMAGE_CATS:
            out.append((float(s.get("power") or 0), i))
    out.sort(key=lambda t: -t[0])
    return out


def choose_action(env, u, e):
    mask = env.action_masks(u, e)
    dx, dy = e.x - u.x, e.y - u.y
    d = math.hypot(dx, dy) or 1.0
    now = env.t * DT

    def move_dir(tx, ty):
        if u.root > 0: return 0
        # граница круглой арены — смещаем вектор к центру, чтобы не буксовать у стенки
        if math.hypot(u.x + tx * 25, u.y + ty * 25) >= R_A - 15:
            cx_dir = -u.x / (math.hypot(u.x, u.y) or 1.0)
            cy_dir = -u.y / (math.hypot(u.x, u.y) or 1.0)
            return best_dir(cx_dir, cy_dir)
        if not u.los(e) and d > 80:
            sd = getattr(u, '_evade_sd', 0)
            if sd == 0:
                sd = 1 if (u.x * dy - u.y * dx) >= 0 else -1
                u._evade_sd = sd
            return best_dir(-sd * dy / d, sd * dx / d)
        u._evade_sd = 0
        return best_dir(tx, ty)

    def ret(val):
        u._last_d = d
        return val

    # Не сбиваем свой текущий каст движением или другими действиями
    if getattr(u, "cast", None) is not None:
        return ret(0)

    # ---------- Фаза подготовки: с 0-й секунды ----------
    if now < PREP_MS:
        for i, _ in _summons(u, mask):
            return ret(10 + i)
        if u.target != "SELF" and mask[TARGET_ACTION_OFFSET + 0]:
            for i, s in enumerate(u.skills[:MAX_SK]):
                if i in getattr(u, '_prep_used', set()): continue
                if s.get("targetType") in ("ONE", "PARTY_MEMBER") and not is_heal(s) and can_toggle(s, u):
                    return ret(TARGET_ACTION_OFFSET + 0)
        for i, s in enumerate(u.skills):
            if 10 + i >= len(mask):
                break
            name = str(s.get("name", ""))
            if mask[10 + i] and not is_heal(s) and can_toggle(s, u) and ("Song of " in name or "Dance of " in name):
                return ret(10 + i)
        for i, s in enumerate(u.skills):
            if 10 + i >= len(mask):
                break
            if mask[10 + i] and not is_heal(s) and can_toggle(s, u) and str(s.get("name", "")) not in SAVE_NAMES and (str(s.get("name", "")) not in LIMIT_NAMES or now >= PREP_MS - 3000.0):
                return ret(10 + i)
        return ret(0)

    # ---------- Общие сейвы / лимиты / самохил (все роли) ----------
    if u.hp < u.max_hp * 0.50 and not any(sn in u.active_buffs for sn in SAVE_NAMES) and getattr(u, 'ud', 0) <= 0 and getattr(u, 'ue', 0) <= 0 and getattr(u, 'mirage', 0) <= 0:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) in SAVE_NAMES:
                return ret(10 + i)
    if u.hp <= u.max_hp * 0.30:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) in LIMIT_NAMES:
                return ret(10 + i)
    heal_thr = 0.70 if u.name in HEAL_CLASSES else (0.65 if u.name == "Phoenix Knight" else 0.45)
    if u.hp < u.max_hp * heal_thr:
        if u.target != "SELF" and mask[TARGET_ACTION_OFFSET + 0]:
            for i, s in enumerate(u.skills[:MAX_SK]):
                if is_heal(s) and s.get("targetType") in ("ONE", "PARTY_MEMBER") and env._ready(u, i):
                    return ret(TARGET_ACTION_OFFSET + 0)
        best_i, best_p = None, -1.0
        pref_i, pref_p = None, -1.0
        for i, s in enumerate(u.skills):
            if not mask[10 + i] or not is_heal(s):
                continue
            p = float(s.get("power") or 0)
            if str(s.get("name", "")) in HEAL_SKIP_NAMES:
                if p > best_p:
                    best_p, best_i = p, i
            elif p > pref_p:
                pref_p, pref_i = p, i
        if pref_i is not None:
            return ret(10 + pref_i)
        if best_i is not None:
            return ret(10 + best_i)

    if u.target != "ENEMY" and mask[TARGET_ACTION_OFFSET + 2]:
        return ret(TARGET_ACTION_OFFSET + 2)
    enemy_ctrl = any(getattr(e, k, 0) > 0 for k in ("stun", "sleep", "root", "silence", "fear", "anchor", "paralyze"))

    # ---------- HYBRID_ORC: Dominator / Doomcryer ----------
    if u.name in HYBRID_ORC_CLASSES:
        if d <= 120:
            if not enemy_ctrl:
                for i in _ctrl_idxs(u, mask):
                    return ret(10 + i)
            for i in _debuff_idxs(u, mask):
                return ret(10 + i)
            for _, i in _dmg_idxs(u, mask):
                return ret(10 + i)
            if mask[9]:
                return ret(9)
            if d > 35 and u.root <= 0:
                return ret(move_dir(dx / d, dy / d))
            return ret(0)
        if not u.los(e) or d > 550:
            if u.root <= 0:
                return ret(move_dir(dx / d, dy / d))
            return ret(0)
        if u.name in SUMMON_CLASSES:
            for _, i in _dmg_idxs(u, mask):
                return ret(10 + i)
        if not enemy_ctrl and u.name not in SUMMON_CLASSES:
            for i in _ctrl_idxs(u, mask):
                return ret(10 + i)
        for _, i in _dmg_idxs(u, mask):
            if u.skills[i].get("name") == "Mana Burn" and e.mp < 50:
                continue
            return ret(10 + i)
        if mask[9]:
            return ret(9)
        return ret(0)

    # ---------- MAGE: Archmage / Soultaker / Mystic Muse / Storm Screamer ----------
    if u.name in MAGE_CLASSES:
        if not u.los(e) or d > 550:
            if u.root <= 0:
                return ret(move_dir(dx / d, dy / d))
            return ret(0)
        if d < 220:
            if u.root > 0:
                return ret(0)
            if math.hypot(u.x, u.y) > R_A * 0.80:
                return ret(move_dir(-dy / d, dx / d) if u.x * dy - u.y * dx >= 0 else move_dir(dy / d, -dx / d))
            return ret(move_dir(-dx / d, -dy / d))
        if not enemy_ctrl and d < 350:
            for i in _ctrl_idxs(u, mask):
                return ret(10 + i)
        for _, i in _dmg_idxs(u, mask):
            return ret(10 + i)
        return ret(0)

    # ---------- ARCHER: Sagittarius / Moonlight Sentinel / Ghost Sentinel ----------
    if u.name in ARCHER_CLASSES:
        if not u.los(e) or d > 750:
            if u.root <= 0:
                return ret(move_dir(dx / d, dy / d))
            return ret(0)
        if not enemy_ctrl and d < 500:
            for i in _ctrl_idxs(u, mask):
                return ret(10 + i)
        for _, i in _dmg_idxs(u, mask):
            return ret(10 + i)
        if mask[9]:
            return ret(9)
        if d < 250:
            if u.root > 0:
                return ret(0)
            return ret(move_dir(-dx / d, -dy / d))
        return ret(0)

    # ---------- HEAL / SUMMON ----------
    if u.name in HEAL_CLASSES or u.name in SUMMON_CLASSES:
        if u.pet_hp <= 0.0:
            for i, _ in _summons(u, mask):
                return ret(10 + i)
        if not u.los(e) or d > 550:
            if u.root <= 0:
                return ret(move_dir(dx / d, dy / d))
            return ret(0)
        if d < 220:
            if u.name in HEAL_CLASSES and not enemy_ctrl:
                pref_ctrl = "Trance" if u.name in ("Cardinal", "Eva's Saint") else "Dryad Root"
                for i in _ctrl_idxs(u, mask):
                    if str(u.skills[i].get("name", "")) == pref_ctrl:
                        return ret(10 + i)
                for i in _ctrl_idxs(u, mask):
                    return ret(10 + i)
            if u.root > 0:
                return ret(0)
            return ret(move_dir(-dx / d, -dy / d))
        if u.name in SUMMON_CLASSES or u.name in HEAL_CLASSES:
            for _, i in _dmg_idxs(u, mask):
                if u.skills[i].get("name") == "Mana Burn" and e.mp < 50:
                    continue
                return ret(10 + i)
        if getattr(e, "sleep", 0) > 0:
            return ret(0)
        if mask[9]:
            return ret(9)
        return ret(0)

    # ---------- MELEE: всё остальное ----------
    if d > 55:
        for i, s in enumerate(u.skills):
            if not mask[10 + i]:
                continue
            name = str(s.get("name", ""))
            if name in ("Dash", "Sprint"):
                return ret(10 + i)
        if u.root <= 0:
            return ret(move_dir(dx / d, dy / d))
        if mask[9]:
            return ret(9)
        return ret(0)
    for _, i in _dmg_idxs(u, mask):
        if u.skills[i].get("category") in DAMAGE_CATS and not u.skills[i].get("isMagic"):
            return ret(10 + i)
    if not enemy_ctrl:
        for i in _ctrl_idxs(u, mask):
            s = u.skills[i]
            if "Root" in fx_names(s) or s.get("name") == "Shackle":
                continue
            return ret(10 + i)
    if mask[9]:
        return ret(9)
    return ret(0)
