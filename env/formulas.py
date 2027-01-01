import math, random
from env.constants import *

def _resolve_power(power):
    """Безопасно разворачивает power: список/словарь -> последнее числовое значение."""
    if isinstance(power, (list, tuple)):
        for v in reversed(power):
            if isinstance(v, (int, float)):
                return float(v)
        return 0.0
    if isinstance(power, dict):
        for v in reversed(list(power.values())):
            if isinstance(v, (int, float)):
                return float(v)
        return 0.0
    try:
        return float(power or 0.0)
    except (TypeError, ValueError):
        return 0.0



_STAT_CURVE = {
    "STR": (1.036, -34.845),
    "INT": (1.020, -31.375),
    "CON": (1.030, -27.632),
    "MEN": (1.010, 0.060),
    "DEX": (1.009, -19.360),
    "WIT": (1.050, -20.000),
}

def _stat_bonus(env, val, stat="STR"):
    base, offset = _STAT_CURVE.get(str(stat).upper(), (1.036, -34.845))
    return base ** (float(val) + offset)

def _calc_crit(env, u, tgt, skill=None):
    """calcCrit(attacker, target, skill) — возврат True при крите."""
    if skill is not None:
        base_crit = float(skill.get("baseCritRate", 0) or 0)
        rate = base_crit * 10.0 * env._stat_bonus(getattr(u, "str", 1), "STR")
    else:
        rate = float(getattr(u, "crit_rate", 0.0))

    def_crit = float(getattr(tgt, "def_crit_rate", 0.0))
    def_crit_add = float(getattr(tgt, "def_crit_rate_add", 0.0))
    return (def_crit + rate + def_crit_add) > env.rng.random() * 1000.0

def _calc_mcrit(env, m_rate):
    """calcMCrit(mRate) — возврат True при маг. крите."""
    return m_rate > env.rng.random() * 1000.0

def _calc_atk_break(env, tgt, dmg):
    """calcAtkBreak(target, dmg) — True если каст цели прерван."""
    if tgt.cast is None:
        return False

    init = 0.0
    if tgt.cast is not None:  # ALT_GAME_CANCEL_CAST + цель кастует
        init = 15.0

    if init <= 0:
        return False

    init += math.sqrt(13.0 * dmg)
    init -= ((env._stat_bonus(getattr(tgt, "men", 1), "MEN") * 100.0) - 100.0)

    rate = init + float(getattr(tgt, 'attack_cancel', 0.0))
    rate = max(1.0, min(99.0, rate))
    return env.rng.random() * 100.0 < rate

def _calc_damage_reflected(env, u, tgt, dmg, skill=None, crit=False):
    """calcDamageReflected(attacker, target, skill, crit) — отражение физ. урона в ближнем бою обратно атакующему u."""
    if skill is not None:
        is_magic = bool(skill.get("isMagic", False))
        cast_range = skill.get("castRange", 0)
        if is_magic or (cast_range is not None and cast_range > 40):
            return
    chance = float(getattr(tgt, "vengeance_skill_physical_damage", 0.0))
    if env.rng.random() * 100.0 >= chance:
        return
    counterdmg = ((float(getattr(tgt, "p_atk", 0.0)) * 10.0) * 70.0) / max(float(u.eff_p_def()) if hasattr(u, "eff_p_def") else float(getattr(u, "p_def", 1.0)), 1.0)
    counterdmg = max(0.0, counterdmg)
    if counterdmg > 0:
        env._hit(tgt, u, counterdmg)
        if crit:
            env._hit(tgt, u, counterdmg)

def _calc_buff_debuff_reflection(env, tgt, skill):
    """calcBuffDebuffReflection(target, skill) — True если дебафф отражается обратно кастеру."""
    is_debuff = bool(skill.get("isDebuff", False)) or "Debuff" in (skill.get("name") or "")
    activate_rate = skill.get("activateRate", -1)
    if not is_debuff or activate_rate == -1:
        return False
    stat_name = "reflect_skill_magic" if bool(skill.get("isMagic", False)) else "reflect_skill_physic"
    reflect_chance = float(getattr(tgt, stat_name, 0.0))
    return reflect_chance > env.rng.random() * 100.0

def _calc_cancel_success(env, info, cancel_magic_lvl, rate, skill):
    """calcCancelSuccess(info, cancelMagicLvl, rate, skill) — шанс успешного снятия баффа/дебаффа."""
    info_magic_lvl = int(info.get("magicLevel", 0) or 0) if isinstance(info, dict) else 0
    if info_magic_lvl > 0:
        chance = rate * (1.0 + ((cancel_magic_lvl - info_magic_lvl) / 100.0))
    else:
        chance = rate
    chance = int(chance)
    min_chance = int(skill.get("minChance", 0) or 0) if isinstance(skill, dict) else 0
    max_chance = int(skill.get("maxChance", 100) or 100) if isinstance(skill, dict) else 100
    chance = max(min_chance, min(max_chance, chance))
    return env.rng.random() * 100.0 < chance

def _calc_steal_effects(env, tgt, amount):
    """calcStealEffects(target, amount) — список похищаемых баффов (в обратном порядке)."""
    canceled = []
    buffs = list(tgt.active_buffs.keys()) if getattr(tgt, "active_buffs", None) else []
    buffs += list(getattr(tgt, "drafted_buffs", []))
    for i in range(len(buffs) - 1, -1, -1):
        if len(canceled) >= amount:
            break
        canceled.append(buffs[i])
    return canceled

def _calc_cancel_effects(env, u, tgt, s, slot, rate, max_):
    """calcCancelEffects(creature, target, skill, slot, rate, max) — список снятых баффов/дебаффов с откатом модов."""
    canceled = []
    if slot == "buff":
        cancel_magic_lvl = int(s.get("magicLevel", getattr(u, "level", 1)) or getattr(u, "level", 1))
        vuln = float(getattr(tgt, "cancel_vuln", 0.0))
        prof = float(getattr(u, "cancel_prof", 0.0))
        res_mod = 1.0 + (((vuln + prof) * -1.0) / 100.0)
        final_rate = rate / res_mod
        buffs = list(tgt.active_buffs.keys()) if getattr(tgt, "active_buffs", None) else []
        buffs += list(getattr(tgt, "drafted_buffs", []))
        for i in range(len(buffs) - 1, -1, -1):
            if len(canceled) >= max_:
                break
            name = buffs[i]
            info = tgt.active_buffs.get(name) if isinstance(tgt.active_buffs, dict) else None
            if not env._calc_cancel_success(info or {}, cancel_magic_lvl, int(final_rate), s):
                continue
            canceled.append(name)
            mods = tgt.active_buff_mods.pop(name, []) if isinstance(getattr(tgt, "active_buff_mods", None), dict) else []
            for stat, op, val in mods:
                if op == "add":
                    cur = getattr(tgt, stat, 0.0)
                    setattr(tgt, stat, cur - val)
                elif op == "mul":
                    cur = getattr(tgt, stat, 1.0)
                    setattr(tgt, stat, cur / val if val != 0 else cur)
    elif slot == "debuff":
        debuffs = list(getattr(tgt, "drafted_buffs", []))
        for name in reversed(debuffs):
            if len(canceled) >= max_:
                break
            if env.rng.random() * 100.0 <= rate:
                canceled.append(name)
                mods = tgt.active_buff_mods.pop(name, []) if isinstance(getattr(tgt, "active_buff_mods", None), dict) else []
                for stat, op, val in mods:
                    if op == "add":
                        cur = getattr(tgt, stat, 0.0)
                        setattr(tgt, stat, cur - val)
                    elif op == "mul":
                        cur = getattr(tgt, stat, 1.0)
                        setattr(tgt, stat, cur / val if val != 0 else cur)
    return canceled

def _calc_skill_mastery(env, u, s):
    """calcSkillMastery(actor, skill) — шанс мгновенного обнуления отката скилла (cd = 0)."""
    if not getattr(u, "is_player", False):
        return False
    if bool(s.get("isStatic", False)):
        return False
    val = float(getattr(u, "skill_critical", 0.0))
    if val == 0:
        return False
    chance = 0.0
    if val == 1:
        chance = env._stat_bonus(int(getattr(u, "str", 1)), "STR")
    elif val == 4:
        chance = env._stat_bonus(int(getattr(u, "int", 1)), "INT")
    chance *= float(getattr(u, "skill_critical_probability", 1.0))
    return env.rng.random() * 100.0 < chance

def _calc_hit_miss(env, u, tgt):
    """calcHitMiss(attacker, target) — True если автоатака промахивается."""
    chance = (80 + 2 * (float(getattr(u, "accuracy", 0)) - float(getattr(tgt, "evasion", 0)))) * 10
    chance = max(chance, 200)
    chance = min(chance, 980)
    return chance < env.rng.random() * 1000.0

def _skill_val(env, s, key, default=0.0):
    """Безопасно извлечь числовое значение из skill (число / список / таблица)."""
    v = s.get(key, default)
    if isinstance(v, (list, tuple)):
        for x in reversed(v):
            if isinstance(x, (int, float)):
                return float(x)
        return float(default)
    if isinstance(v, dict):
        for x in reversed(list(v.values())):
            if isinstance(x, (int, float)):
                return float(x)
        return float(default)
    try:
        return float(v)
    except (TypeError, ValueError):
        return float(default)

def _calc_blow_success(env, u, tgt, s):
    _b_mult = float(getattr(u, 'blow_rate_mult', 1.0))
    """calcBlowSuccess(attacker, target, skill) — шанс попадания блоу-скилла."""
    dex_mod = env._stat_bonus(getattr(u, "dex", 1))
    blow_chance = env._skill_val(s, "blowChance", 40.0)
    # позиционный модификатор относительно цели: front=1.0, behind=2.0, side=1.5
    ang = abs((math.atan2(u.y - tgt.y, u.x - tgt.x) - tgt.facing + math.pi) % (2 * math.pi) - math.pi)
    if ang < math.pi / 3.0:      # лицом к лицу (спереди)
        side_mod = 1.0
    elif ang > 2.0 * math.pi / 3.0:  # со спины (сзади)
        side_mod = 2.0
    else:                        # сбоку
        side_mod = 1.5
    base_rate = blow_chance * dex_mod * side_mod
    rate = base_rate  # calcStat(BLOW_RATE, ...) без внешних модификаторов
    return env.rng.random() * 100.0 < rate

def _calc_phys_skill_evasion(env, u, tgt, s):
    if float(getattr(tgt, 'p_skill_evas', 0.0)) > 0 and env.rng.random() * 100.0 < float(tgt.p_skill_evas):
        return True
    if s.get("isMagic", False):
        return False
    _tb = getattr(tgt, "active_buffs", {}) or {}
    if "Dodge" in _tb:
        return True
    if "Ultimate Evasion" in _tb and env.rng.random() < 0.40:
        return True
    p_skill_evasion = float(getattr(tgt, "pSkillEvas", 0.0) or 0.0)
    if p_skill_evasion <= 0.0:
        return False
    return env.rng.random() * 100.0 < p_skill_evasion

def _calc_magic_success(env, u, tgt, s):
    m_atk = max(float(getattr(u, "m_atk", 1.0)), 1.0)
    m_def = max(float(tgt.eff_m_def()), 1.0)
    lvl_diff = float(getattr(u, "level", 76)) - float(getattr(tgt, "level", 76))
    ratio = (math.sqrt(m_atk * 4.0) / m_def) * 11.0
    chance = min(0.99, max(0.05, 0.90 + 0.03 * lvl_diff + 0.05 * (ratio - 1.0)))
    return env.rng.random() < chance

def _calc_effect_success(env, u, tgt, s):
    if float(getattr(tgt, 'debuff_immunity', 0.0)) > 0:
        return 0.0
    _pt = getattr(tgt, 'passive_traits', {}) or {}
    _bt = getattr(tgt, 'buff_traits', {}) or {}
    _fx_set = {fx.get('name') for fx in (s.get('effects') or []) if isinstance(fx, dict)}
    _trait_keys = []
    if _fx_set & {'Root'}:
        _trait_keys.append('HOLD')
    if _fx_set & {'Sleep', 'Trance'}:
        _trait_keys.append('SLEEP')
    if _fx_set & {'Fear', 'RunAway', 'Mute', 'PhysicalMute', 'Silence', 'Anchor', 'Confuse', 'Bluff', 'TargetCancel'}:
        _trait_keys.append('DERANGEMENT')
    if _fx_set & {'Stun', 'Shock'}:
        _trait_keys.append('SHOCK')
    if _fx_set & {'Paralyze'}:
        _trait_keys.append('PARALYZE')
    if _fx_set & {'Poison', 'DamOverTime'}:
        _trait_keys.append('POISON')
    if _fx_set & {'Bleed'}:
        _trait_keys.append('BLEED')
    _trait_vuln = 1.0
    for _tk in _trait_keys:
        _v = (1.0 - float(_pt.get(_tk, 0.0)) / 100.0) * (1.0 - float(_bt.get(_tk, 0.0)) / 100.0)
        _trait_vuln = min(_trait_vuln, _v)
    if set(_trait_keys) & {'HOLD', 'SLEEP', 'DERANGEMENT'}:
        _trait_vuln *= (1.0 - float(getattr(tgt, 'mentalRes', 0.0)) / 100.0)
    _trait_vuln = max(0.05, min(2.0, _trait_vuln))
    activate_rate = env._skill_val(s, "activateRate", 0.0)
    if activate_rate == -1.0 or activate_rate > 99.0:
        return True
    basic_prop = s.get("basicProperty", None)
    if basic_prop is None:
        basic_prop = s.get("basicProperties", None)
        if isinstance(basic_prop, list) and basic_prop:
            basic_prop = basic_prop[-1]
    bp = str(basic_prop or "").upper()
    _s_fxs = {fx.get("name") for fx in (s.get("effects") or []) if isinstance(fx, dict)}
    if not bp or bp == "NONE":
        if _s_fxs & {"Stun", "Shock", "Poison", "Bleed", "DamOverTime"}:
            bp = "CON"
        elif _s_fxs & {"Sleep", "Trance", "Root", "Fear", "Silence", "Mute", "PhysicalMute", "Anchor", "Paralyze", "Confuse", "Bluff", "Debuff"}:
            bp = "MEN"
    if not bp or bp == "NONE":
        return True
    magic_level = env._skill_val(s, "magicLevel", -1.0)
    if magic_level <= -1.0:
        magic_level = float(getattr(tgt, "level", 76)) + 3.0
    attacker_lvl = magic_level if magic_level > 0 else float(getattr(u, "level", 76))
    lvl_mod = 1.0 + ((attacker_lvl - float(getattr(tgt, "level", 76))) / 100.0)
    skill_lvl_bonus_rate_mod = 1.0 + (env._skill_val(s, "lvlBonusRate", 0.0) / 100.0)
    # targetBaseStat по basicProperty

    target_base_stat = 0.0
    if bp == "STR":
        target_base_stat = float(getattr(tgt, "str", 1))
    elif bp == "DEX":
        target_base_stat = float(getattr(tgt, "dex", 1))
    elif bp == "CON":
        target_base_stat = float(getattr(tgt, "con", 1))
    elif bp == "INT":
        target_base_stat = float(getattr(tgt, "int", 1))
    elif bp == "MEN":
        target_base_stat = float(getattr(tgt, "men", 1))
    elif bp == "WIT":
        target_base_stat = float(getattr(tgt, "wit", 1))
    base_mod = (((((magic_level - float(getattr(tgt, "level", 76))) + 3.0) *
                  env._skill_val(s, "lvlBonusRate", 0.0)) + activate_rate) + 30.0) - target_base_stat
    element_mod = 1.0   # calcAttributeBonus — без атрибутов в арене
    trait_mod = _trait_vuln
    buff_debuff_mod = 1.0
    _t_buffs = getattr(tgt, "active_buffs", {}) or {}
    _t_togs = getattr(tgt, "active_toggles", set()) or set()
    if "Stun" in _s_fxs or "Shock" in _s_fxs:
        if "Fortitude" in _t_togs:
            trait_mod *= 0.70
        if "Lionheart" in _t_buffs:
            trait_mod *= 0.60
    if "Touch of Life" in _t_buffs:
        buff_debuff_mod *= 0.70
    if "Angelic Icon" in _t_buffs:
        buff_debuff_mod *= 0.60
    if "Zealot" in _t_buffs:
        buff_debuff_mod *= 0.60
    m_atk_mod = 1.0
    if s.get("isMagic", True):
        m_atk = float(getattr(u, "m_atk", 0))
        tgt_m_def = float(getattr(tgt, "m_def", 1))
        m_atk_mod = (math.sqrt(max(m_atk, 0.0)) / max(tgt_m_def, 1.0)) * 11.0
    rate = base_mod * element_mod * trait_mod * m_atk_mod * buff_debuff_mod
    min_chance = env._skill_val(s, "minChance", 0.0)
    max_chance = env._skill_val(s, "maxChance", 100.0)
    if trait_mod > 0:
        final_rate = max(min_chance, min(rate, max_chance))
    else:
        final_rate = 0.0
    return env.rng.random() * 100.0 < final_rate

def _calc_shld_use(env, u, tgt, skill=None):
    """calcShldUse(attacker, target, skill) — 0/1/2."""
    if skill is not None and skill.get("ignoreShield", False):
        return 0

    if not getattr(tgt, "has_shield", False):
        return 0

    shld_rate = float(getattr(tgt, "shield_rate", 0.0)) * env._stat_bonus(getattr(tgt, "dex", 1), "DEX")
    if shld_rate <= 1e-6:
        return 0

    degreeside = int(float(getattr(tgt, "shield_defence_angle", 0.0))) + 120
    if degreeside < 360:
        ang = abs((math.atan2(tgt.y - u.y, tgt.x - u.x) - tgt.facing + math.pi) % (2 * math.pi) - math.pi)
        if ang > math.radians(degreeside / 2):
            return 0

    if getattr(u, "auto_range", 200.0) > 300.0:  # лук (dальний бой)
        shld_rate *= 1.3

    if (shld_rate > 0) and ((100 - 0) < env.rng.random() * 100):  # ALT_PERFECT_SHLD_BLOCK = 0
        return 2
    elif shld_rate > env.rng.random() * 100:
        return 1
    return 0


def _calc_regen(env, u, kind):
    kind = str(kind).lower()
    lvl = getattr(u, 'level', 80)
    level_mod = (lvl + 89.0) / 100.0
    if kind == 'hp':
        con = float(getattr(u, 'con', 35.0))
        init = float(u.base_hp_regen) * level_mod * _stat_bonus(env, con, "CON")
        init += float(getattr(u, 'reg_hp_add', 0.0))
    elif kind == 'mp':
        men = float(getattr(u, 'men', 35.0))
        init = float(u.base_mp_regen) * level_mod * _stat_bonus(env, men, "MEN") * float(getattr(u, 'reg_mp_mult', 1.0))
        init += float(getattr(u, 'reg_mp_add', 0.0)) + (getattr(u, 'esprit_mp', 0.0) if getattr(u, '_moving', False) else getattr(u, 'clear_mind_mp', 0.0))
    else:
        con = float(getattr(u, 'con', 35.0))
        init = float(u.base_cp_regen) * level_mod * _stat_bonus(env, con, "CON")
    if getattr(u, 'sitting', False):
        init *= 1.5
    elif not getattr(u, '_moving', False):
        init *= 1.1
    else:
        init *= 0.7
    if u.active_buffs.get('Relax', 0) > 0:
        init *= 2.0
    return max(1.0, init)
