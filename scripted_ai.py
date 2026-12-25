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
TANK_CLASSES = ("Phoenix Knight", "Hell Knight", "Eva's Templar", "Shilien Templar")
DAGGER_CLASSES = ("Adventurer", "Wind Rider", "Ghost Hunter")
DARK_ELF_AND_NECRO = ("Soultaker", "Shilien Templar", "Shillien Saint", "Spectral Dancer", "Ghost Hunter", "Ghost Sentinel", "Spectral Master", "Storm Screamer")
STUN_PARALYZE_CLASSES = (
    "Phoenix Knight", "Hell Knight", "Eva's Templar", "Shilien Templar",
    "Sagittarius", "Moonlight Sentinel", "Ghost Sentinel",
    "Titan", "Grand Khavatari", "Dreadnought", "Duelist",
    "Fortune Seeker", "Maestro", "Soultaker", "Storm Screamer", "Adventurer", "Wind Rider", "Ghost Hunter"
)

BARD_CLASSES = ("Spectral Dancer", "Sword Muse")
ORC_AND_SORC = ("Archmage", "Titan", "Grand Khavatari", "Dominator", "Doomcryer")

BD_BASE_DANCES = ("Dance of Fire", "Dance of Fury", "Dance of the Warrior", "Dance of the Vampire", "Dance of Light", "Dance of Concentration")
SWS_BASE_SONGS = ("Song of Champion", "Song of Hunter", "Song of Earth", "Song of Warding", "Song of Vitality", "Song of Wind")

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

def _tank_prep_allowed(u, e, name):
    ename = getattr(e, "name", "")
    is_arch = ename in ARCHER_CLASSES
    is_dagger = ename in DAGGER_CLASSES
    is_caster = ename in MAGE_CLASSES or ename in HEAL_CLASSES or ename in SUMMON_CLASSES or ename in HYBRID_ORC_CLASSES
    is_phys = not is_caster
    if name in ("Ultimate Defense", "Vengeance", "Touch of Life", "Aura of Hate", "Aggression", "Sacrifice", "Relax"):
        return False
    if name == "Angelic Icon":
        return u.name == "Phoenix Knight"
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
        if mask[10 + i] and (s.get("category") == "Debuff" or "Debuff" in fx_names(s)):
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


def choose_action(env, u, e):
    mask = env.action_masks(u, e)
    dx, dy = e.x - u.x, e.y - u.y
    d = math.hypot(dx, dy) or 1.0
    now = env.t * DT

    def move_dir(tx, ty):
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
                # ?????? ??????????? ?????? ?????? ?????? ??????? + ?????? ?????? ?????? ???? ??????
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

        if math.hypot(u.x + tx * 28.0, u.y + ty * 28.0) >= R_A - 22.0:
            cx_dir = -u.x / (math.hypot(u.x, u.y) or 1.0)
            cy_dir = -u.y / (math.hypot(u.x, u.y) or 1.0)
            tx, ty = tx * 0.35 + cx_dir * 0.85, ty * 0.35 + cy_dir * 0.85

        norm = math.hypot(tx, ty) or 1.0
        tx, ty = tx / norm, ty / norm
        # ???????? ?? 8 ??????????? ??????, ??????? ?? ????????? ? ???????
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
        if u.name == "Sword Muse":
            for i, s in enumerate(u.skills):
                if 10 + i < len(mask) and mask[10 + i] and str(s.get("name", "")) == "Song of Champion":
                    return ret(10 + i)
        for i, s in enumerate(u.skills):
            if 10 + i >= len(mask):
                break
            name = str(s.get("name", ""))
            if mask[10 + i] and not is_heal(s) and can_toggle(s, u) and ("Song of " in name or "Dance of " in name) and _bard_prep_allowed(u, e, name):
                return ret(10 + i)
        for i, s in enumerate(u.skills):
            if 10 + i >= len(mask):
                break
            if mask[10 + i] and not is_heal(s) and can_toggle(s, u) and (u.name not in TANK_CLASSES or _tank_prep_allowed(u, e, str(s.get("name", "")))) and (u.name not in BARD_CLASSES or _bard_prep_allowed(u, e, str(s.get("name", "")))) and str(s.get("name", "")) not in SAVE_NAMES and (str(s.get("name", "")) not in LIMIT_NAMES or now >= PREP_MS - 3000.0):
                return ret(10 + i)
        return ret(0)

    # ---------- Общие сейвы / лимиты / самохил (все роли) ----------
    if u.hp < u.max_hp * 0.30:
        for i, s in enumerate(u.skills):
            if mask[10 + i] and str(s.get("name", "")) == "Touch of Life":
                return ret(10 + i)
    if u.hp < u.max_hp * 0.50 and not any(sn in u.active_buffs for sn in SAVE_NAMES) and getattr(u, 'ud', 0) <= 0 and getattr(u, 'ue', 0) <= 0 and getattr(u, 'mirage', 0) <= 0:
        save_order = ("Vengeance", "Ultimate Evasion", "Dodge", "Counterattack", "Mirage", "Arcane Shield", "Ultimate Defense")
        for target_sn in save_order:
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) == target_sn:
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
        if not u.los(e) or d > 820:
            if u.root <= 0:
                return ret(move_dir(dx / d, dy / d))
            return ret(0)
        if mask[9] and getattr(u, "auto_cd", 0.0) <= 0:
            return ret(9)
        if not enemy_ctrl and d < 580:
            for i in _ctrl_idxs(u, mask):
                return ret(10 + i)
        for _, i in _dmg_idxs(u, mask):
            return ret(10 + i)
        if d < 650 and u.root <= 0:
            if math.hypot(u.x, u.y) > R_A * 0.78:
                sd = 1 if (u.x * dy - u.y * dx) >= 0 else -1
                return ret(move_dir(-sd * dy / d, sd * dx / d))
            return ret(move_dir(-dx / d, -dy / d))
        if mask[9]:
            return ret(9)
        return ret(0)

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
    # ---------- TANK: Phoenix Knight / Hell Knight / Eva's Templar / Shilien Templar ----------
    if u.name in BARD_CLASSES:
        ename = getattr(e, "name", "")
        is_silence_target = ename in MAGE_CLASSES or ename in HEAL_CLASSES or ename in SUMMON_CLASSES or ename in HYBRID_ORC_CLASSES or ename in TANK_CLASSES
        is_phys_enemy = ename not in MAGE_CLASSES and ename not in HEAL_CLASSES and ename not in SUMMON_CLASSES and ename not in HYBRID_ORC_CLASSES
        edebs = getattr(e, "active_debuffs", {})
        last_d = getattr(u, "_last_d", d)
        is_fleeing = (d > last_d + 2.5)
        if u.name == "Sword Muse" and is_silence_target and getattr(e, "silence", 0.0) <= 0 and d <= 600.0 and u.los(e):
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) == "Song of Silence":
                    return ret(10 + i)
        if is_fleeing and not enemy_ctrl and 120.0 < d <= 600.0 and u.los(e):
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) == "Arrest":
                    return ret(10 + i)
        if d > 38.0:
            if u.root <= 0 and getattr(u, "ud", 0) <= 0:
                return ret(move_dir(dx / d, dy / d))
            if mask[9] and getattr(u, "auto_cd", 0.0) <= 0:
                return ret(9)
            for rng_nm in ("Drain Health", "Freezing Strike"):
                for i, s in enumerate(u.skills):
                    if mask[10 + i] and str(s.get("name", "")) == rng_nm:
                        return ret(10 + i)
            return ret(0)
        if mask[9] and getattr(u, "auto_cd", 0.0) <= 0:
            return ret(9)
        if u.name == "Spectral Dancer":
            if "Hex" not in edebs and (now - getattr(u, "_last_hex_t", -9999.0)) >= 4000.0:
                for i, s in enumerate(u.skills):
                    if mask[10 + i] and str(s.get("name", "")) == "Hex":
                        u._last_hex_t = now
                        return ret(10 + i)
            if is_phys_enemy and "Power Break" not in edebs and (now - getattr(u, "_last_pb_t", -9999.0)) >= 4000.0:
                for i, s in enumerate(u.skills):
                    if mask[10 + i] and str(s.get("name", "")) == "Power Break":
                        u._last_pb_t = now
                        return ret(10 + i)
        for atk_nm in ("Demonic Blade Dance", "Poison Blade Dance", "Psycho Symphony", "Sword Symphony", "Deadly Strike", "Power Strike"):
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) == atk_nm:
                    return ret(10 + i)
        if mask[9]:
            return ret(9)
        return ret(0)

    if u.name in TANK_CLASSES:
        edebs = getattr(e, "active_debuffs", {})
        last_d = getattr(u, "_last_d", d)
        is_fleeing = (d > last_d + 2.5)
        # 1. ????? (Aggression / Aura of Hate): ?????? ????? ???? ??????? ???? (e.target == "SELF")
        if getattr(e, "target", "") == "SELF" and "Aggression" not in edebs and u.los(e):
            for t_nm, t_rng in (("Aggression", 600.0), ("Aura of Hate", 350.0)):
                if d <= t_rng:
                    for i, s in enumerate(u.skills):
                        if mask[10 + i] and str(s.get("name", "")) == t_nm:
                            return ret(10 + i)
        # 2. Arrest / Shackle / Entangle / Hamstring: ?????? ???? ???? ??????? ? ????????? ?????????
        if is_fleeing and not enemy_ctrl and 120.0 < d <= 600.0 and u.los(e):
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) in ("Arrest", "Shackle", "Entangle", "Hamstring"):
                    return ret(10 + i)
        reach = 200.0 if getattr(u, "ud", 0) > 0 else 38.0
        if d > reach:
            # ???????? ????????? ?????????
            if u.root <= 0 and getattr(u, "ud", 0) <= 0:
                return ret(move_dir(dx / d, dy / d))
            # ???? ?? ??????? ????????? ????????? (? ???? / ??? ??) ? ???? ???????? ???. ????????
            if mask[9] and getattr(u, "auto_cd", 0.0) <= 0:
                return ret(9)
            for rng_nm in ("Lightning Strike", "Drain Health", "Freezing Strike", "Holy Strike"):
                for i, s in enumerate(u.skills):
                    if mask[10 + i] and str(s.get("name", "")) == rng_nm:
                        return ret(10 + i)
            return ret(0)
        # 3. ? ????: ?????? ????????? ????????? (0 ??) ?? ????????
        if mask[9] and getattr(u, "auto_cd", 0.0) <= 0:
            return ret(9)
        # 4. ???? ???? ??? ? ????? ? ?? ?????? ???? ?? ????????? ?????/????????, ?????????? ??????????? + ??????? ?????
        if getattr(e, "stun", 0.0) > 0:
            for atk_nm in ("Judgment", "Tribunal", "Power Strike", "Mortal Blow"):
                for i, s in enumerate(u.skills):
                    if mask[10 + i] and str(s.get("name", "")) == atk_nm:
                        return ret(10 + i)
            if mask[9]:
                return ret(9)
            return ret(0)
        # 5. ???????? (Shield Slam -> Shield Stun / Shield Bash / Horror / Lightning Strike)
        if not enemy_ctrl:
            for c_nm in ("Shield Slam", "Shield Stun", "Shield Bash", "Horror"):
                for i, s in enumerate(u.skills):
                    if mask[10 + i] and str(s.get("name", "")) == c_nm:
                        return ret(10 + i)
        # 6. Hex ??? ? 4 ??? ???? ?? ?????? (?????????????? ? Cubic Hex) + Touch of Death ??? HP < 75%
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
        # 7. ?????? ?????? ? ??????????: Judgment / Tribunal / Power Strike / Mortal Blow
        for atk_nm in ("Judgment", "Tribunal", "Power Strike"):
            for i, s in enumerate(u.skills):
                if mask[10 + i] and str(s.get("name", "")) == atk_nm:
                    return ret(10 + i)
        if mask[9]:
            return ret(9)
        return ret(0)

    if d > 55:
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
