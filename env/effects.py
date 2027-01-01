import math, random
from env.constants import *
from env.formulas import _resolve_power

_FULL_STAT_ALIAS = {
    "maxHp": "max_hp", "maxMp": "max_mp", "maxCp": "max_cp",
    "pAtk": "p_atk", "pDef": "p_def", "mAtk": "m_atk", "mDef": "m_def",
    "runSpd": "speed", "pAtkSpd": "atk_spd", "mAtkSpd": "m_atk_spd",
    "rCrit": "crit_rate", "critRate": "crit_rate",
    "cAtk": "crit_dmg_mult", "critDmg": "crit_dmg_mult",
    "critDmgPos": "crit_dmg_pos", "critRatePos": "crit_dmg_pos", "critDmgAdd": "crit_dmg_add",
    "mCritRate": "mcrit_rate", "rEvas": "evasion", "accCombat": "accuracy",
    "rShld": "shield_rate", "sDef": "shield_def", "pAtkRange": "auto_range",
    "absorbDam": "vampiric_pct", "reflectDam": "reflect_pct",
    "healEffect": "heal_effect_mult", "pSkillEvas": "p_skill_evas",
    "regHp": "reg_hp_add", "regMp": "reg_mp_add",
    "mentalRes": "mentalRes", "fireRes": "fireRes", "waterRes": "waterRes", "windRes": "windRes", "earthRes": "earthRes", "holyRes": "holyRes", "darkRes": "darkRes", "cancel": "attack_cancel", "debuffVuln": "debuff_res", "cancelVuln": "cancel_res",
    "blowRate": "blow_rate_mult", "skillCriticalProbability": "skill_critical_probability", "skillCritical": "skill_critical", "transDam": "transfer_pain_pct",
    "debuffImmunity": "debuff_immunity",
}

def _remove_buff_with_mods(unit, bname):
    unit.active_buffs.pop(bname, None)
    if hasattr(unit, "drafted_buffs") and isinstance(unit.drafted_buffs, list):
        unit.drafted_buffs = [b for b in unit.drafted_buffs if b != bname]
    abn_map = getattr(unit, "_buff_abn_map", None)
    if isinstance(abn_map, dict):
        abn_map.pop(bname, None)
    abn_lvl_map = getattr(unit, "_buff_abn_lvl_map", None)
    if isinstance(abn_lvl_map, dict):
        abn_lvl_map.pop(bname, None)
    for stat, op, val in (getattr(unit, "active_buff_mods", {}) or {}).pop(bname, []):
        if op == "add":
            if str(stat).startswith("trait:"):
                tk = stat.split(":", 1)[1]
                bt = getattr(unit, "buff_traits", {})
                bt[tk] = max(0.0, bt.get(tk, 0.0) - val)
            else:
                setattr(unit, stat, getattr(unit, stat, 0.0) - val)
        elif op == "mul" and val != 0:
            setattr(unit, stat, getattr(unit, stat, 1.0) / val)


def _check_and_replace_abnormal(unit, bname, ab_type, ab_lvl):
    if not ab_type or ab_type in ("NONE", "BUFF", "SONG_OF_EARTH", "DANCE_OF_FIRE"):
        return True
    if not hasattr(unit, "_buff_abn_map") or unit._buff_abn_map is None:
        unit._buff_abn_map = {}
    if not hasattr(unit, "_buff_abn_lvl_map") or unit._buff_abn_lvl_map is None:
        unit._buff_abn_lvl_map = {}
    new_lvl = int(ab_lvl or 0)
    for old_name in list(unit.active_buffs.keys()):
        if old_name == bname:
            old_lvl = int(unit._buff_abn_lvl_map.get(old_name, 0) or 0)
            if old_lvl > new_lvl:
                return False
            if old_lvl < new_lvl:
                _remove_buff_with_mods(unit, old_name)
            continue
        old_type = unit._buff_abn_map.get(old_name, "")
        old_lvl = int(unit._buff_abn_lvl_map.get(old_name, 0) or 0)
        if not old_type:
            for cand in list(unit.skills or []) + list(OLY_BUFF_POOL.values()):
                if cand.get("name") == old_name and cand.get("abnormalType"):
                    old_type = cand.get("abnormalType", "")
                    old_lvl = int(cand.get("abnormalLevel") or cand.get("level") or 0)
                    break
        if old_type == ab_type:
            if old_lvl > new_lvl:
                return False
            _remove_buff_with_mods(unit, old_name)
    unit._buff_abn_map[bname] = ab_type
    unit._buff_abn_lvl_map[bname] = new_lvl
    return True


def _apply(env, u, s, tgt):
    _sk_outcome = None
    fxs = s["effects"] or []
    fx_names = {fx.get("name") for fx in fxs if isinstance(fx, dict)}
    fx_names |= {str(fx) for fx in fxs if not isinstance(fx, dict)}
    hp_dmg = 0.0
    name = s.get("name") or ""
    # ретарт целевых баффов/песен/танцев/чантов/хилов на самого кастера
    # (на Олимпиаде 1x1 PARTY/SELF и соседние целевые типы действуют на кастера, а не на врага)
    _tt = s.get("targetType")
    if _tt == "PET":
        # PET-скилл никогда не подменяется на кастера; если питомца нет — скилл бесполезен
        if u.pet_hp <= 0:
            return 0.0
    elif _tt in ("SELF", "PARTY", "ONE", "CLAN", "ALLY"):
        _is_ctrl = bool(fx_names & {
            "Stun", "Sleep", "Root", "Fear", "Paralyze", "Confuse", "Mute",
            "PhysicalMute", "Anchor", "Silence", "Slow", "Gloom", "Cancel",
            "Dispel", "Unsummon", "Debuff", "Bluff", "TargetCancel",
            "RandomizeHate", "DeleteHateOfMe",
        })
        _is_dmg = s.get("category") in ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain") or bool(
            fx_names & {"PhysicalDamage", "MagicalDamage", "HpDrain", "FatalBlow"})
        if not (_is_ctrl or _is_dmg) or name in ("Invocation", "Force Meditation"):
            tgt = u  # dst -> caster, бафф/хил пойдёт в caster.active_buffs
    if name == "Power Shot" and u.cid not in (92, 102, 109):
        return 0.0
    if name in ("Shield Slam", "Shield Bash", "Bluff") and tgt is not None:
        tgt.cast = None
    if name in ("Aura of Hate", "Aggression") and tgt is not None and u.dist(tgt) <= (600.0 if name == "Aggression" else 350.0) and u.los(tgt):
        tgt.target = "ENEMY"
        tgt.taunt = 3000.0
        tgt.active_debuffs["Aggression"] = 3000.0
    if name in ("Cure Poison", "Antidote", "Poison Recovery", "Purify"):
        tgt.poison = 0.0
        if getattr(tgt, "active_dots", None):
            tgt.active_dots = [d for d in tgt.active_dots if "Poison" not in d.get("name", "")]
        for dk in [k for k in getattr(tgt, "active_debuffs", {}) if "Poison" in k]:
            tgt.active_debuffs.pop(dk, None)
    if "Cubic" in name:
        u.active_cubics.add(name)
        cfx = next((fx for fx in (s.get("effects") or []) if isinstance(fx, dict) and fx.get("name") == "SummonCubic"), None)
        if cfx:
            clvl = int(s.get("level") or 1)
            plist = cfx.get("cubicPower") or [1000]
            cpow = float(plist[min(len(plist) - 1, max(0, clvl - 1))])
            cdelay = float(cfx.get("cubicDelay") or 10) * 1000.0
            u.cubic_states[name] = {
                "cid": int(cfx.get("cubicId") or 0),
                "delay_ms": cdelay,
                "timer_ms": 1000.0,
                "rem_ms": float(cfx.get("cubicDuration") or 900) * 1000.0,
                "max_count": int(cfx.get("cubicMaxCount") or 20),
                "chance": float(cfx.get("cubicSkillChance") or 0) / 100.0,
                "power": cpow,
                "c1": float(cfx.get("cubicSkill1Chance") or 33) / 100.0,
                "c2": float(cfx.get("cubicSkill2Chance") or 33) / 100.0,
                "c3": float(cfx.get("cubicSkill3Chance") or 33) / 100.0,
                "level": clvl,
            }  # запрет повторного вызова этого кубика в бою
    # --- зарядки Тира/Глада: +1 заряд (потолок 7) ---
    if name in CHARGE_BUILD_SKILLS:
        u.charges = min(7, u.charges + 1)
    # --- Sonic Rage / Raging Force: обычный урон с руки (как в Interlude) ---
    if name in ("Sonic Rage", "Raging Force"):
        hp_dmg += env._hit(u, tgt, 70.0 * u.p_atk / max(tgt.eff_p_def(), 1.0))
    # --- тоггл-скиллы (operateType == "T"): вкл/выкл с откатом стат-модификаторов ---
    if s.get("operateType") == "T":
        if name in u.active_toggles:
            # не выключать полезный боевой тоггл при достаточно высоком HP/MP
            if u.mp > u.max_mp * 0.25 and u.hp > u.max_hp * 0.25:
                return 0.0
            # выключить тоггл и откатить его стат-модификаторы
            u.active_toggles.discard(name)
            for stat, op, val in u.toggle_mods.pop(name, []):
                if op == "add":
                    if str(stat).startswith("trait:"):
                        _tk = stat.split(":", 1)[1]
                        _bt = getattr(u, "buff_traits", {})
                        _bt[_tk] = max(0.0, _bt.get(_tk, 0.0) - val)
                    else:
                        cur = getattr(u, stat, 0.0)
                        setattr(u, stat, cur - val)
                elif op == "mul":
                    cur = getattr(u, stat, 1.0)
                    setattr(u, stat, cur / val if val != 0 else cur)
        else:
            # включить тоггл и применить стат-модификаторы из эффектов
            u.active_toggles.add(name)
            mods = []
            _T_ALIAS = {
                "maxHp": "max_hp", "maxMp": "max_mp", "maxCp": "max_cp",
                "pAtk": "p_atk", "pDef": "p_def", "mAtk": "m_atk", "mDef": "m_def",
                "runSpd": "speed", "pAtkSpd": "atk_spd", "mAtkSpd": "m_atk_spd",
                "rCrit": "crit_rate", "cAtk": "crit_dmg_mult", "critDmgPos": "crit_dmg_pos",
                "rEvas": "evasion", "accCombat": "accuracy", "rShld": "shield_rate", "sDef": "shield_def",
            }
            _t_lvl = int(s.get("level") or 1)
            for fx in (s.get("effects") or []):
                if not isinstance(fx, dict):
                    continue
                _pairs = []
                if fx.get("name") == "DefenceTrait":
                    _bt = getattr(u, "buff_traits", None)
                    if _bt is None:
                        _bt = {}
                        u.buff_traits = _bt
                    for _tk, _tv in fx.items():
                        if _tk == "name":
                            continue
                        if isinstance(_tv, list) and _tv:
                            _tv = _tv[min(len(_tv) - 1, max(0, _t_lvl - 1))]
                        if isinstance(_tv, (int, float)) and _tv != 0:
                            _bt[_tk] = _bt.get(_tk, 0.0) + float(_tv)
                            mods.append((f"trait:{_tk}", "add", float(_tv)))
                    continue
                if fx.get("name") == "DefenceTrait":
                    _bt = getattr(buff_owner, "buff_traits", None)
                    if _bt is None:
                        _bt = {}
                        buff_owner.buff_traits = _bt
                    for _tk, _tv in fx.items():
                        if _tk == "name":
                            continue
                        if isinstance(_tv, list) and _tv:
                            _tv = _tv[min(len(_tv) - 1, max(0, _blvl - 1))]
                        if isinstance(_tv, (int, float)) and _tv != 0:
                            _bt[_tk] = _bt.get(_tk, 0.0) + float(_tv)
                            mods.append((f"trait:{_tk}", "add", float(_tv)))
                    continue
                if isinstance(fx.get("set"), dict) and fx["set"].get("stat"):
                    _st_s = _FULL_STAT_ALIAS.get(fx["set"]["stat"], fx["set"]["stat"])
                    _st_v = float(fx["set"].get("value", 1.0) or 1.0)
                    setattr(u, _st_s, _st_v)
                    mods.append((_st_s, "add", _st_v))
                    continue
                if fx.get("stat") and fx.get("op"):
                    _pairs.append((fx.get("op"), fx.get("stat"), fx.get("value", 0.0)))
                for _nop in ("add", "mul", "sub"):
                    _nd = fx.get(_nop)
                    if isinstance(_nd, dict) and _nd.get("stat"):
                        _pairs.append((_nop, _nd.get("stat"), _nd.get("value", 0.0)))
                for op, raw_st, raw_v in _pairs:
                    if isinstance(raw_v, dict):
                        raw_v = raw_v.get("value", 0.0)
                    if isinstance(raw_v, (list, tuple)):
                        raw_v = raw_v[min(len(raw_v) - 1, max(0, _t_lvl - 1))] if raw_v else 0.0
                    if not isinstance(raw_v, (int, float, str)):
                        continue
                    val = float(raw_v or 0.0)
                    if val == 0:
                        continue
                    stat = _FULL_STAT_ALIAS.get(raw_st, raw_st)
                    if op == "sub":
                        op = "add"
                        if raw_st not in ("debuffVuln", "cancelVuln"):
                            val = -val
                    elif op == "add" and raw_st in ("debuffVuln", "cancelVuln"):
                        val = -val
                    if op == "add":
                        setattr(u, stat, getattr(u, stat, 0.0) + val)
                    elif op == "mul":
                        setattr(u, stat, getattr(u, stat, 1.0) * val)
                    mods.append((stat, op, val))
            u.toggle_mods[name] = mods
        u.toggle_cd[name] = 60000.0
        if env.t * DT < PREP_MS:
            u.step_bonus += 0.12
        return 0.0

    # --- Mana Burn / Mana Dam: сжигает ману цели, наносит 0 HP-урона, кастеру микро-награда ---
    if "ManaBurn" in fx_names or "ManaDam" in fx_names or "Mana Burn" in name or "Mana Storm" in name:
        if tgt.active_buffs.get("Magical Mirror", 0) > 0 and env.rng.random() < 0.30:
            return 0.0
        if not env._calc_magic_success(u, tgt, s):
            return 0.0
        power = _resolve_power(s.get("power")) or 100.0
        m_atk = float(u.m_atk) * 4.0
        m_def = max(float(tgt.eff_m_def()), 1.0)
        burned = (float(tgt.max_mp) / 97.0) * power * math.sqrt(max(m_atk, 1.0)) / m_def
        m_rate = float(getattr(u, "mcrit_rate", 0.0))
        if env._calc_mcrit(m_rate):
            burned *= 2.0
        burned = min(float(tgt.mp), burned)
        if burned > 0.0:
            tgt.mp = max(0.0, float(tgt.mp) - burned)
            u.healed += 0.3 * burned / max(float(tgt.max_mp), 1.0)
        return 0.0
    power = _resolve_power(s.get("power"))
    if s.get("category") in ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain") and power <= 0:
        power = max(power, 50.0 + u.level * 0.5)
    if name in ("Corpse Burst", "Corpse Life Drain"):
        if getattr(u, "pet_corpse", False):
            u.pet_corpse = False
        elif getattr(tgt, "pet_corpse", False):
            tgt.pet_corpse = False
    if "Summon" in fx_names and s.get("summon"):
        sm = s["summon"]
        u.pet_max_hp = float(sm.get("hp", 3500))
        u.pet_hp = u.pet_max_hp
        u.pet_corpse = False
        u.pet_name = str(s.get("name", "Саммон")).replace("Summon ", "")[:16]
        u.pet_patk = float(sm.get("pAtk", 600))
        u.pet_spd = float(sm.get("runSpd", 150))
        u.pet_atk_cd = 300000.0 / max(float(sm.get("atkSpd", 400)), 100.0)
        u.pet_x, u.pet_y = u.x + 15.0, u.y
        if env.t * DT < PREP_MS:
            u.step_bonus += 0.12
        else:
            u.step_bonus += 0.4
        # скопировать текущие бафф-модификаторы хозяина на только что призываемого саммона
        if getattr(u, "pet", None) is not None:
            u.pet.active_buff_mods = dict(getattr(u, "active_buff_mods", {}))
    if "TransferPain" in fx_names or name == "Transfer Pain":
        u.tp = 15000.0
    if name in ("Ultimate Defense", "Vengeance"): u.ud = float(s.get("abnormalTime") or 30) * 1000.0
    is_servitor_heal = "Servitor" in name and ("Heal" in fx_names or "HealPercent" in fx_names or "RestoreHp" in fx_names or s.get("category") == "Heal")
    if is_servitor_heal and u.pet_hp > 0:
        heal = _resolve_power(s.get("power"))
        if name == "Servitor Heal" and heal is not None and heal < 936.0:
            heal = 936.0
        if heal and heal > 0:
            if s.get("category") == "HealPercent" or "HealPercent" in fx_names or "RestoreHp" in fx_names:
                heal = u.pet_max_hp * (heal / 100.0)
            else:
                heal += math.sqrt(max(float(u.m_atk), 1.0) * 16.0)
            heal *= float(getattr(u, "heal_effect_mult", 1.0))
            u.pet_hp = min(getattr(u, "pet_max_hp", 3500.0), u.pet_hp + heal)
            u.healed += heal
            u.last_heals.append(f"{name} (+{int(heal)})")
            u.last_heals = u.last_heals[-4:]
    elif "Heal" in fx_names or "HealPercent" in fx_names or "RestoreHp" in fx_names or s.get("category") == "Heal":
        heal = _resolve_power(s.get("power"))
        if heal and heal > 0:
            if s.get("category") == "HealPercent" or "HealPercent" in fx_names or "RestoreHp" in fx_names:
                heal = u.max_hp * (heal / 100.0)
            else:
                heal += math.sqrt(max(float(u.m_atk), 1.0) * 4.0)
        heal *= float(getattr(u, 'heal_effect_mult', 1.0))
        u.hp = min(u.max_hp, u.hp + heal)
        u.healed += heal
        if heal > 0:
            u.last_heals.append(f"{name} (+{int(heal)})")
            u.last_heals = u.last_heals[-4:]
    # --- Part 3.2: Invincible, FocusEnergy, CpHeal, RebalanceHP, ManaHeal, HpByLevel, Cleanse/Dispel ---
    for fx in fxs:
        if not isinstance(fx, dict):
            continue
        _fn = fx.get("name")
        _slvl = int(s.get("level") or 1)
        if _fn == "Invincible":
            _inv_dur = float(s.get("abnormalTime") or 10) * 1000.0
            u.invul_ms = max(getattr(u, "invul_ms", 0.0), _inv_dur)
            u.active_buffs[name] = _inv_dur
        elif _fn == "FocusEnergy":
            _ch_v = fx.get("charge", 1)
            if isinstance(_ch_v, list) and _ch_v:
                _ch_v = _ch_v[min(len(_ch_v) - 1, max(0, _slvl - 1))]
            u.charges = min(7, max(u.charges, int(_ch_v or 1)))
        elif _fn == "CpHeal":
            _cp_add = _resolve_power(fx.get("power")) or _resolve_power(s.get("power")) or 500.0
            tgt.cp = min(tgt.max_cp, tgt.cp + _cp_add)
        elif _fn == "RebalanceHP" and u.pet_hp > 0 and getattr(u, "pet_max_hp", 0.0) > 0:
            _avg_pct = (u.hp / max(u.max_hp, 1.0) + u.pet_hp / max(u.pet_max_hp, 1.0)) * 0.5
            u.hp = min(u.max_hp, max(1.0, u.max_hp * _avg_pct))
            u.pet_hp = min(u.pet_max_hp, max(1.0, u.pet_max_hp * _avg_pct))
        elif _fn in ("ManaHeal", "ManaHealByLevel", "ManaHealOverTime"):
            _mp_pow = _resolve_power(fx.get("power")) or _resolve_power(s.get("power")) or 60.0
            _mp_gain = _mp_pow + (math.sqrt(max(float(u.m_atk), 1.0)) * 0.5 if _fn == "ManaHealByLevel" else 0.0)
            if _fn == "ManaHealOverTime":
                _mp_gain *= 5.0
            tgt.mp = min(tgt.max_mp, tgt.mp + _mp_gain)
        elif _fn == "HpByLevel":
            _hp_gain = _resolve_power(fx.get("power")) or 300.0
            u.hp = min(u.max_hp, u.hp + _hp_gain)
            u.healed += _hp_gain
        elif _fn == "DispelBySlot":
            _d_raw = fx.get("dispel") or ""
            if isinstance(_d_raw, list):
                _d_str = ";".join(str(x) for x in _d_raw).upper()
            else:
                _d_str = str(_d_raw).upper()
            _d_tgt = tgt
            if "ROOT" in _d_str:
                _d_tgt.root = 0.0
                for _k in [k for k in _d_tgt.active_debuffs if "Root" in k or "Shackle" in k or "Arrest" in k or "Binding" in k]:
                    _d_tgt.active_debuffs.pop(_k, None)
            if "PARALYZE" in _d_str:
                _d_tgt.paralyze = 0.0
                _d_tgt.anchor = 0.0
                for _k in [k for k in _d_tgt.active_debuffs if "Anchor" in k or "Lightning" in k or "Medusa" in k]:
                    _d_tgt.active_debuffs.pop(_k, None)
            if "BLEED" in _d_str:
                if getattr(_d_tgt, "active_dots", None):
                    _d_tgt.active_dots = [d for d in _d_tgt.active_dots if "Bleed" not in d.get("name", "")]
                for _k in [k for k in _d_tgt.active_debuffs if "Bleed" in k]:
                    _d_tgt.active_debuffs.pop(_k, None)
            if "POISON" in _d_str:
                if getattr(_d_tgt, "active_dots", None):
                    _d_tgt.active_dots = [d for d in _d_tgt.active_dots if "Poison" not in d.get("name", "")]
                for _k in [k for k in _d_tgt.active_debuffs if "Poison" in k]:
                    _d_tgt.active_debuffs.pop(_k, None)
            if "SHOCK" in _d_str or "STUN" in _d_str:
                _d_tgt.stun = 0.0
                for _k in [k for k in _d_tgt.active_debuffs if "Stun" in k or "Shock" in k or "Bash" in k or "Slam" in k]:
                    _d_tgt.active_debuffs.pop(_k, None)
        elif _fn == "DispelByCategory" and fx.get("slot") == "debuff":
            if tgt is u:
                _clear_attrs = ("root", "slow", "gloom", "taunt")
                _cc_keep = ("Stun", "Shock", "Bash", "Slam", "Sleep", "Trance", "Silence", "Mute", "Fear", "Anchor", "Lightning", "Medusa", "Doom")
                for _da in _clear_attrs:
                    setattr(tgt, _da, 0.0)
                tgt.active_dots = []
                for _dk in [k for k in list(tgt.active_debuffs.keys()) if not any(w in k for w in _cc_keep)]:
                    tgt.active_debuffs.pop(_dk, None)
            else:
                for _da in ("stun", "sleep", "paralyze", "root", "silence", "phys_silence", "fear", "anchor", "slow", "gloom", "taunt"):
                    setattr(tgt, _da, 0.0)
                tgt.active_dots = []
                tgt.active_debuffs.clear()
        elif _fn == "DispelBySlotProbability" and tgt is not u and tgt.ud <= 0:
            _slots = {sl.strip() for sl in str(fx.get("dispel") or "").split(";") if sl.strip()}
            _d_rate = float(fx.get("rate") or fx.get("chance") or s.get("activateRate") or 40)
            _cv = float(getattr(tgt, "cancel_vuln", 0.0) or 0.0)
            _prob = max(0.01, min(0.95, (_d_rate / 100.0) * (1.0 + _cv / 100.0)))
            _abn_map = getattr(tgt, "_buff_abn_map", {}) or {}
            _to_strip = [bn for bn in list(tgt.active_buffs.keys()) if _abn_map.get(bn) in _slots]
            _stripped_any = False
            for _cn in _to_strip:
                if env.rng.random() < _prob:
                    _remove_buff_with_mods(tgt, _cn)
                    _stripped_any = True
            if _stripped_any:
                _sk_outcome = "ok"
        elif _fn == "DispelRandom" and tgt is not u and tgt.ud <= 0:
            _d_max = int(fx.get("max") or 5)
            _d_rate = int(fx.get("chance") or s.get("activateRate") or 50)
            _canceled = env._calc_cancel_effects(u, tgt, s, "buff", _d_rate, _d_max)
            if _canceled:
                _sk_outcome = "ok"
            for _cn in _canceled:
                _remove_buff_with_mods(tgt, _cn)

    if s.get("category") == "Blow":
        if not env._calc_blow_success(u, tgt, s):
            _sk_outcome = "fail"
        else:
            _sk_outcome = "ok"
            p_atk = u.p_atk
            ss_boost = 2.0 if s.get("ss", True) is not False else 1.0
            _vs_bonus = 600.0 if "Vicious Stance" in getattr(u, "active_toggles", set()) else 0.0
            base_mod = ((77.0 * (power + _vs_bonus + (p_atk * ss_boost))) / tgt.eff_p_def())
            crit_mod = getattr(u, "crit_dmg_mult", 1.0)
            ang = abs((math.atan2(u.y - tgt.y, u.x - tgt.x) - tgt.facing + math.pi) % (2 * math.pi) - math.pi)
            _ub = getattr(u, "active_buffs", {}) or {}
            if "Death Whisper" in _ub:
                crit_mod *= 1.35
            if "Focus Death" in _ub:
                crit_mod *= 1.90 if ang > 2.0 * math.pi / 3.0 else (0.70 if ang < math.pi / 3.0 else 1.30)
            if "Focus Power" in _ub:
                crit_mod *= 1.60 if ang > 2.0 * math.pi / 3.0 else (1.30 if ang >= math.pi / 3.0 else 1.0)
            crit_mod_pos = ((getattr(u, "crit_dmg_pos", 1.0) - 1.0) / 2.0) + 1.0
            crit_vuln_mod = getattr(tgt, "crit_dmg_vuln", 1.0)
            proximity = 1.2 if ang > math.pi else (1.0 if ang < math.pi / 2 else 1.1)
            pvp_bonus = 1.0
            _crit_add_mod = (float(getattr(u, 'crit_dmg_add', 0.0)) * 6.1 * 77.0) / max(float(tgt.eff_p_def()), 1.0)
            dmg = (base_mod * crit_mod * crit_mod_pos * crit_vuln_mod * proximity * pvp_bonus) + _crit_add_mod
            dmg *= getattr(u, "weapon_trait_mod", 1.0)
            dmg *= getattr(u, "general_trait_mod", 1.0)
            dmg *= getattr(u, "attribute_mod", 1.0)
            dmg *= getattr(u, "weapon_mod", 1.0)
            _blow_crit_rate = min(80.0, max(10.0, (getattr(u, "dex", 30.0) - 20.0) * 1.5))
            if env.rng.random() * 100.0 < _blow_crit_rate:
                dmg *= 2.0
            _tb_blow = getattr(tgt, "active_buffs", {}) or {}
            if "Dodge" in _tb_blow or ("Ultimate Evasion" in _tb_blow and env.rng.random() < 0.40):
                pass
            elif name == "Backstab":
                _saved_cp = tgt.cp
                tgt.cp = 0.0
                hp_dmg += env._hit(u, tgt, dmg)
                tgt.cp = _saved_cp
            else:
                hp_dmg += env._hit(u, tgt, dmg)
            if "Counterattack" in (getattr(tgt, "active_buffs", {}) or {}) and (s.get("range") or 40) <= 150:
                env._hit(tgt, u, dmg)
    else:
        atk_boost = 1.30 if (u.zealot > 0 or u.frenzy > 0 or u.angelic > 0) else 1.0
        charge_mult = 1.0
        if name in CHARGE_STRIKE_SKILLS and u.charges > 0:
            spent = min(2, u.charges)
            u.charges = max(0, u.charges - spent)
            charge_mult = 1.0 + 0.15 * spent
        atk_boost *= charge_mult
        if "MagicalDamage" in fx_names or "HpDrain" in fx_names or "DeathLink" in fx_names:
            if tgt.active_buffs.get("Magical Mirror", 0) > 0 and env.rng.random() < 0.30:
                pass  # Magical Mirror: отражение/блокировка магии со шансом 30%, не 100%
            elif not env._calc_magic_success(u, tgt, s):
                pass  # маг. фейл (calcMagicSuccess) — урон не наносится
            else:
                mult = (1.0 + 1.5 * max(0.0, 1.0 - u.hp / max(u.max_hp, 1.0))) if (name == "Curse Death Link" or "DeathLink" in fx_names) else 1.0
                m_atk = u.m_atk
                m_def = tgt.eff_m_def()
                bss = bool(s.get("bss"))
                m_atk *= 4.0
                _el = None
                _nl = name.lower()
                if any(k in _nl for k in ("fire", "prominence", "inferno", "blaze", "flame")):
                    _el = "FIRE"
                elif any(k in _nl for k in ("water", "hydro", "frost", "ice", "aqua", "blizzard")):
                    _el = "WATER"
                elif any(k in _nl for k in ("wind", "hurricane", "twister", "demon wind")):
                    _el = "WIND"
                elif any(k in _nl for k in ("dark", "death", "vampiric", "shadow", "corpse")):
                    _el = "DARK"
                elif any(k in _nl for k in ("light", "solar", "holy")):
                    _el = "HOLY"
                elif "earth" in _nl:
                    _el = "EARTH"
                _attr_mod = 1.0
                if _el is not None:
                    _ub = getattr(u, "active_buffs", {}) or {}
                    _att_val = 20.0 if ((_el == "FIRE" and "Seed of Fire" in _ub) or (_el == "WATER" and "Seed of Water" in _ub) or (_el == "WIND" and "Seed of Wind" in _ub)) else 0.0
                    _res_attr = {"FIRE": "fireRes", "WATER": "waterRes", "WIND": "windRes", "EARTH": "earthRes", "HOLY": "holyRes", "DARK": "darkRes"}[_el]
                    _def_val = float(getattr(tgt, _res_attr, 0.0))
                    _diff = _att_val - _def_val
                    if _diff > 0:
                        _attr_mod = min(1.25, 1.025 + math.sqrt((_diff ** 3) / 2.0) * 0.0001)
                    elif _diff < 0:
                        _attr_mod = max(0.75, 0.975 - math.sqrt((abs(_diff) ** 3) / 2.0) * 0.0001)
                dmg = (91.0 * math.sqrt(m_atk) / m_def) * power * mult * atk_boost * _attr_mod
                m_rate = float(getattr(u, "mcrit_rate", 0.0))
                mcrit = env._calc_mcrit(m_rate)
                if mcrit:
                    dmg *= 2.5 if (getattr(u, "is_player", False) and getattr(tgt, "is_player", False)) else 3.0
                    dmg *= getattr(u, "crit_dmg_mult", 1.0)
                hp_dmg += env._hit(u, tgt, dmg)
                if "HpDrain" in fx_names: u.hp = min(u.max_hp, u.hp + dmg * 0.60)
        if "PhysicalDamage" in fx_names or "FatalBlow" in fx_names or "EnergyDamage" in fx_names or "PhysicalDamageHpLink" in fx_names:
            if "EnergyDamage" in fx_names and u.charges > 0:
                _ed_spent = min(u.charges, int(s.get("num_charges") or 2))
                u.charges = max(0, u.charges - _ed_spent)
                atk_boost *= (1.0 + 0.15 * _ed_spent)
            if "PhysicalDamageHpLink" in fx_names:
                atk_boost *= (1.0 + 1.5 * max(0.0, 1.0 - u.hp / max(u.max_hp, 1.0)))
            if name in ("Sonic Rage", "Raging Force"):
                pass  # обычный урон с руки уже наложен выше
            elif env._calc_phys_skill_evasion(u, tgt, s):
                pass  # уворот от физ. скилла (calcPhysicalSkillEvasion)
            else:
                p_atk = u.p_atk
                ss_boost = 2.0 if bool(s.get("ss")) else 1.0
                dmg = (76.0 * ((p_atk * 2.0) + power) * atk_boost) / tgt.eff_p_def()
                crit = bool(s.get("crit")) and env._calc_crit(u, tgt, s)
                if crit:
                    dmg *= 2.0
                hp_dmg += env._hit(u, tgt, dmg)
                if "Counterattack" in (getattr(tgt, "active_buffs", {}) or {}) and not s.get("isMagic", False) and (s.get("range") or 40) <= 150:
                    env._hit(tgt, u, dmg)
    if "Gloom" in fx_names or "Surrender" in fx_names: tgt.gloom = 15000.0
    # срыв каста цели: Bluff / Switch / Trick (шанс 0.65)
    if ("Bluff" in fx_names or "Switch" in fx_names or "Trick" in fx_names or "TargetCancel" in fx_names) and tgt is not u and tgt.ud <= 0:
        _tc_rate = 60.0 if "Bluff" in fx_names else 40.0
        for _fx_tc in fxs:
            if isinstance(_fx_tc, dict) and _fx_tc.get("name") in ("TargetCancel", "Bluff", "Switch", "Trick"):
                _ch_v = _fx_tc.get("chance")
                if isinstance(_ch_v, (list, tuple)) and _ch_v:
                    _tc_rate = float(_ch_v[-1])
                elif isinstance(_ch_v, (int, float)):
                    _tc_rate = float(_ch_v)
        _tc_s = dict(s)
        _tc_s["activateRate"] = _tc_rate
        if env._calc_effect_success(u, tgt, _tc_s):
            _sk_outcome = "ok"
            tgt.cast = None
            tgt.target = None
            tgt.auto_attacking = False
            if "Bluff" in fx_names:
                tgt.facing = math.atan2(tgt.y - u.y, tgt.x - u.x)
    # дебаффы: реальный шанс прохождения (calcEffectSuccess), не пробивают активный UD
    ud_blocked = tgt.ud > 0
    if ("Unsummon" in fx_names or name == "Erase") and getattr(tgt, "pet_hp", 0.0) > 0:
        eff_s = dict(s)
        eff_s["activateRate"] = 80
        if env._calc_effect_success(u, tgt, eff_s):
            resist = min(0.95, max(0.0, tgt.mentalRes / 100.0))
            if env.rng.random() >= resist:
                tgt.pet_hp = 0.0
                tgt.pet_corpse = False
                if u.pet_hp <= 0.0 and u.target == "PET":
                    u.target = "ENEMY"
    if not ud_blocked and name in ("Block Wind Walk", "Mass Block Wind Walk", "Block Shield", "Mass Block Shield"):
        if "Wind Walk" in name:
            strip_names = ("Wind Walk", "Song of Wind")
            stat_name = "spd"
        else:
            strip_names = ("Shield", "Greater Shield", "Song of Earth")
            stat_name = "p_def"
        for sn in strip_names:
            if sn in tgt.active_buffs:
                tgt.active_buffs.pop(sn, None)
                tgt.drafted_buffs = [b for b in getattr(tgt, "drafted_buffs", []) if b != sn]
                for st_n, op_n, val_n in tgt.active_buff_mods.pop(sn, []):
                    if op_n == "add":
                        setattr(tgt, st_n, getattr(tgt, st_n, 0.0) - val_n)
                    elif op_n == "mul" and val_n != 0:
                        setattr(tgt, st_n, getattr(tgt, st_n, 1.0) / val_n)
        if name not in tgt.active_buffs:
            cur_v = getattr(tgt, stat_name, 100.0)
            setattr(tgt, stat_name, cur_v * 0.9)
            tgt.active_buff_mods[name] = [(stat_name, "mul", 0.9)]
        tgt.active_buffs[name] = 120000.0
        tgt.active_debuffs[name] = 120000.0
    # --- Lethal (halfLethal / fullLethal) ---
    for fx in fxs:
        if isinstance(fx, dict) and fx.get("name") == "Lethal" and tgt is not u and tgt.ud <= 0:
            _hl = float(fx.get("halfLethal") or 0.0)
            _fl = float(fx.get("fullLethal") or 0.0)
            _r_let = env.rng.random() * 100.0
            if _fl > 0 and _r_let < _fl:
                tgt.cp = 0.0
                tgt.hp = max(1.0, tgt.hp * 0.50)
            elif _hl > 0 and _r_let < _hl:
                tgt.cp = 0.0
        elif isinstance(fx, dict) and fx.get("name") == "CpDamPercent" and tgt is not u and tgt.ud <= 0:
            _cp_pct = _resolve_power(fx.get("power"))
            if _cp_pct > 0:
                tgt.cp = max(0.0, tgt.cp * (1.0 - min(100.0, _cp_pct) / 100.0))
        elif isinstance(fx, dict) and fx.get("name") in ("DamOverTime", "ManaDamOverTime") and tgt is not u and tgt.ud <= 0:
            _dot_s = dict(s)
            _dot_s["activateRate"] = _dot_s.get("activateRate") or 60
            if env._calc_effect_success(u, tgt, _dot_s):
                _dot_pow = _resolve_power(fx.get("power")) or 40.0
                _dot_dur = float(s.get("abnormalTime") or 15) * 1000.0
                _is_mp_dot = (fx.get("name") == "ManaDamOverTime")
                if not hasattr(tgt, "active_dots") or tgt.active_dots is None:
                    tgt.active_dots = []
                tgt.active_dots = [d for d in tgt.active_dots if d.get("name") != name]
                tgt.active_dots.append({"name": name, "rem_ms": _dot_dur, "tick_ms": 3000.0, "dmg": _dot_pow * 3.0, "is_mp": _is_mp_dot})
                tgt.active_debuffs[name] = _dot_dur
        elif isinstance(fx, dict) and fx.get("name") == "Petrification" and tgt is not u and tgt.ud <= 0:
            _pet_s = dict(s)
            _pet_s["activateRate"] = _pet_s.get("activateRate") or 60
            if env._calc_effect_success(u, tgt, _pet_s):
                _pet_dur = float(s.get("abnormalTime") or 15) * 1000.0
                tgt.paralyze = max(getattr(tgt, "paralyze", 0.0), _pet_dur)
                tgt.cast = None
                tgt.active_debuffs[name] = _pet_dur
        elif isinstance(fx, dict) and fx.get("name") == "SkillTurning" and tgt is not u and tgt.ud <= 0:
            _turn_ch = float(fx.get("chance") or 50.0)
            if env.rng.random() * 100.0 < _turn_ch:
                tgt.cast = None
        elif isinstance(fx, dict) and fx.get("name") == "Betray" and tgt is not u and getattr(tgt, "pet_hp", 0.0) > 0:
            _bet_s = dict(s)
            _bet_s["activateRate"] = _bet_s.get("activateRate") or 70
            if env._calc_effect_success(u, tgt, _bet_s):
                _bet_dmg = 70.0 * float(getattr(tgt, "pet_patk", 500.0)) / max(tgt.eff_p_def(), 1.0)
                hp_dmg += env._hit(u, tgt, _bet_dmg)
        elif isinstance(fx, dict) and fx.get("name") in ("TargetMe", "TargetMeProbability") and tgt is not u and tgt.ud <= 0:
            _tm_ch = float(fx.get("chance") or 80.0)
            if env.rng.random() * 100.0 < _tm_ch:
                tgt.target = "ENEMY"
                tgt.taunt = 3000.0
                tgt.active_debuffs[name] = 3000.0
        elif isinstance(fx, dict) and fx.get("name") == "RunAway" and tgt is not u and tgt.ud <= 0:
            _ra_s = dict(s)
            _ra_s["activateRate"] = _ra_s.get("activateRate") or fx.get("chance") or 20
            if env._calc_effect_success(u, tgt, _ra_s):
                _ra_dur = float(s.get("abnormalTime") or 10) * 1000.0
                tgt.fear = max(getattr(tgt, "fear", 0.0), _ra_dur)
                tgt.cast = None
                tgt.active_debuffs[name] = _ra_dur

    _db_abn = float(s.get("abnormalTime") or 0) * 1000.0
    # --- General stat Debuff handler (Hex, Power Break, Judgment, Tribunal, Wind Shackle, etc.) ---
    _has_stat_debuff = ("Debuff" in fx_names) or (
        ("ManaDamOverTime" in fx_names or "DamOverTime" in fx_names)
        and any(isinstance(_fx, dict) and any(_op in _fx for _op in ("add", "mul", "sub")) for _fx in fxs)
    )
    if _has_stat_debuff and tgt is not u and not ud_blocked and float(getattr(tgt, "debuff_immunity", 0.0)) <= 0:
        _db_s = dict(s)
        _db_s["activateRate"] = _db_s.get("activateRate") or (80 if "Vortex" in name else 60)
        if not env._calc_effect_success(u, tgt, _db_s):
            if _sk_outcome is None:
                _sk_outcome = "fail"
        else:
            _sk_outcome = "ok"
            _db_dur = _db_abn if _db_abn > 0 else 15000.0
            _dlvl = int(s.get("level") or 1)
            if not hasattr(tgt, "active_debuff_mods") or tgt.active_debuff_mods is None:
                tgt.active_debuff_mods = {}
            # Rollback previous instance of same debuff if re-applied
            for _ost, _oop, _oval in tgt.active_debuff_mods.pop(name, []):
                if _oop == "add":
                    setattr(tgt, _ost, getattr(tgt, _ost, 0.0) - _oval)
                elif _oop == "mul" and _oval != 0:
                    setattr(tgt, _ost, getattr(tgt, _ost, 1.0) / _oval)
            _dmods = []
            for fx in fxs:
                if not isinstance(fx, dict) or fx.get("name") != "Debuff":
                    continue
                _dpairs = []
                if fx.get("stat") and fx.get("op"):
                    _dpairs.append((fx.get("op"), fx.get("stat"), fx.get("value", 0.0)))
                for _nop in ("add", "mul", "sub"):
                    _nd = fx.get(_nop)
                    if isinstance(_nd, dict) and _nd.get("stat"):
                        _dpairs.append((_nop, _nd.get("stat"), _nd.get("value", 0.0)))
                for op, raw_st, raw_v in _dpairs:
                    if isinstance(raw_v, dict):
                        raw_v = raw_v.get("value", 0.0)
                    if isinstance(raw_v, (list, tuple)):
                        raw_v = raw_v[min(len(raw_v) - 1, max(0, _dlvl - 1))] if raw_v else 0.0
                    if not isinstance(raw_v, (int, float, str)):
                        continue
                    val = float(raw_v or 0.0)
                    if val == 0:
                        continue
                    stat = _FULL_STAT_ALIAS.get(raw_st, raw_st)
                    if op == "sub":
                        op = "add"; val = -val
                    if op == "add":
                        setattr(tgt, stat, getattr(tgt, stat, 0.0) + val)
                    elif op == "mul":
                        setattr(tgt, stat, getattr(tgt, stat, 1.0) * val)
                    _dmods.append((stat, op, val))
            _was_active = tgt.active_debuffs.get(name, 0.0) > 1500.0
            tgt.active_debuff_mods[name] = _dmods
            tgt.active_debuffs[name] = _db_dur
            if name == "Curse of Abyss" and not _was_active:
                u.step_bonus += 0.50

    for eff, attr, def_dur in (("Stun", "stun", 9000.0), ("Sleep", "sleep", 15000.0), ("Trance", "sleep", 15000.0), ("Root", "root", 15000.0), ("Silence", "silence", 15000.0),
                           ("Mute", "silence", 15000.0), ("PhysicalMute", "phys_silence", 15000.0),
                           ("Fear", "fear", 10000.0), ("Anchor", "anchor", 15000.0), ("Slow", "slow", 15000.0)):
        dur = _db_abn if _db_abn > 0 else def_dur
        if eff in fx_names and not ud_blocked:
            eff_s = dict(s)
            default_rate = 80 if name == "Trance" else (60 if name == "Song of Silence" else 30)
            eff_s["activateRate"] = eff_s.get("activateRate") or default_rate
            if not env._calc_effect_success(u, tgt, eff_s):
                if _sk_outcome is None:
                    _sk_outcome = "fail"
                continue
            if eff in ("Root", "Fear", "Silence", "Mute", "PhysicalMute", "Sleep", "Trance"):
                resist = min(0.95, max(0.0, tgt.mentalRes / 100.0))
                if env.rng.random() < resist:
                    if _sk_outcome is None:
                        _sk_outcome = "fail"
                    continue  # mentalRes блокирует
            _sk_outcome = "ok"
            setattr(tgt, attr, dur)
            tgt.active_debuffs[name] = dur
            if eff in ("Stun", "Sleep", "Fear", "Anchor", "Paralyze"):
                tgt.cast = None
    # временные таймеры селф-баффов/лимитов на кастере
    if "Dash" in fx_names: u.dash = 5000.0
    if name == "Ultimate Evasion": u.ue = 30000.0
    if "Zealot" in fx_names: u.zealot = 5000.0
    if "Frenzy" in fx_names: u.frenzy = 5000.0
    if "Angelic Icon" in fx_names: u.angelic = 5000.0
    if name == "Mirage": u.mirage = 60000.0
    # снять баффы с врага: Cancel / Steal Divinity / Warrior Bane / Mage Bane (calcCancelEffects)
    if "Cancel" in fx_names or "Steal Divinity" in fx_names or "Warrior Bane" in fx_names or "Mage Bane" in fx_names or "DispelBySlotProbability" in fx_names:
        if "Warrior Bane" in fx_names or "Warrior Bane" in name:
            _bane_targets = {"Haste", "Wind Walk", "Berserker Spirit"}
            canceled = []
            for _bn in list(getattr(tgt, "active_buffs", {}).keys()):
                if _bn in _bane_targets and env.rng.random() < 0.80:
                    canceled.append(_bn)
                    tgt.active_buffs.pop(_bn, None)
                    tgt.drafted_buffs = [b for b in getattr(tgt, "drafted_buffs", []) if b != _bn]
                    for _st, _op, _val in (tgt.active_buff_mods.pop(_bn, []) if isinstance(getattr(tgt, "active_buff_mods", None), dict) else []):
                        if _op == "add":
                            setattr(tgt, _st, getattr(tgt, _st, 0.0) - _val)
                        elif _op == "mul" and _val != 0:
                            setattr(tgt, _st, getattr(tgt, _st, 1.0) / _val)
            if canceled:
                u.step_bonus += 0.35 * len(canceled)
        elif "Mage Bane" in fx_names or "Mage Bane" in name:
            _bane_targets = {"Acumen", "Empower", "Berserker Spirit"}
            canceled = []
            for _bn in list(getattr(tgt, "active_buffs", {}).keys()):
                if _bn in _bane_targets and env.rng.random() < 0.80:
                    canceled.append(_bn)
                    tgt.active_buffs.pop(_bn, None)
                    tgt.drafted_buffs = [b for b in getattr(tgt, "drafted_buffs", []) if b != _bn]
                    for _st, _op, _val in (tgt.active_buff_mods.pop(_bn, []) if isinstance(getattr(tgt, "active_buff_mods", None), dict) else []):
                        if _op == "add":
                            setattr(tgt, _st, getattr(tgt, _st, 0.0) - _val)
                        elif _op == "mul" and _val != 0:
                            setattr(tgt, _st, getattr(tgt, _st, 1.0) / _val)
            if canceled:
                u.step_bonus += 0.35 * len(canceled)
        else:
            cancel_rate = int(s.get("activateRate", 30) or 30)
            canceled = env._calc_cancel_effects(u, tgt, s, "buff", cancel_rate, 3)
            for _cb in canceled:
                tgt.active_buffs.pop(_cb, None) if isinstance(tgt.active_buffs, dict) else None
                tgt.drafted_buffs = [b for b in getattr(tgt, "drafted_buffs", []) if b != _cb]
            if canceled:
                u.step_bonus += 0.25 * len(canceled)
    # --- единый механизм баффов: навешиваем бафф на кастера u (или цель tgt для SELF) ---
    is_damage_cat = s.get("category") in ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain") or bool(fx_names & {"PhysicalDamage", "MagicalDamage", "HpDrain", "FatalBlow", "EnergyDamage", "PhysicalDamageHpLink", "DeathLink", "CpDamPercent"})
    is_ctrl = bool(fx_names & {"Stun","Sleep","Root","Fear","Paralyze","Confuse","Mute","PhysicalMute","Anchor","Silence","Slow","Gloom","Cancel","Dispel","Unsummon","Debuff"})
    is_heal = bool(fx_names & {"Heal","HealPercent","RestoreHp"}) or "Heal" in name
    is_song_dance = s.get("targetType") == "PARTY" or "Song of " in name or "Dance of " in name
    _is_debuff_sk = (s.get("category") == "Debuff") or bool(s.get("isDebuff")) or ("DamOverTime" in fx_names) or ("ManaDamOverTime" in fx_names) or ("DispelBySlotProbability" in fx_names)
    is_buff = (tgt is u) and (not _is_debuff_sk) and (
        (s.get("category") in ("Buff", "SelfBuff") and not is_damage_cat and not is_ctrl and not is_heal and name not in ("Purify", "Vitalize", "Cure Poison", "Cure Bleeding", "Poison Recovery", "Escape Shackle", "Recharge", "Mass Recharge", "Erase"))
        or (s.get("operateType") == "A2" and s.get("targetType") in ("SELF","ONE","PARTY_MEMBER","PARTY")
            and not is_damage_cat and not is_ctrl and not is_heal)
        or is_song_dance
    )
    if is_buff:
        if _tt in ("ONE", "PARTY_MEMBER") and u.target == "PET" and u.pet_hp > 0 and getattr(u, "pet", None) is not None:
            buff_owner = u.pet
        else:
            buff_owner = u  # бафф навешивается на кастера
        bname = s.get("name") or ""
        if bname in ("Frenzy", "Guts"):
            other_fg = "Guts" if bname == "Frenzy" else "Frenzy"
            if other_fg in buff_owner.active_buffs:
                buff_owner.active_buffs.pop(other_fg, None)
                buff_owner.drafted_buffs = [b for b in getattr(buff_owner, "drafted_buffs", []) if b != other_fg]
                for stat, op, val in buff_owner.active_buff_mods.pop(other_fg, []):
                    if op == "mul" and val:
                        setattr(buff_owner, stat, getattr(buff_owner, stat) / val)
                    elif op == "add":
                        setattr(buff_owner, stat, getattr(buff_owner, stat) - val)
        ab_type = str(s.get("abnormalType") or "").strip()
        ab_lvl = s.get("abnormalLevel") if s.get("abnormalLevel") is not None else s.get("level", 1)
        if bname and ab_type and not _check_and_replace_abnormal(buff_owner, bname, ab_type, ab_lvl):
            bname = ""
        if bname and bname not in buff_owner.active_buffs:
            _old_bhp, _old_bmp, _old_bcp = buff_owner.max_hp, buff_owner.max_mp, buff_owner.max_cp
            _STAT_ALIAS = {
                "maxHp": "max_hp", "maxMp": "max_mp", "maxCp": "max_cp",
                "pAtk": "p_atk", "pDef": "p_def", "mAtk": "m_atk", "mDef": "m_def",
                "runSpd": "speed", "pAtkSpd": "atk_spd", "mAtkSpd": "m_atk_spd",
                "rCrit": "crit_rate", "cAtk": "crit_dmg_mult", "critDmgPos": "crit_dmg_pos",
                "rEvas": "evasion", "accCombat": "accuracy",
            }
            abn_val = s.get("abnormalTime")
            if abn_val is not None and float(abn_val) > 0:
                dur_ms = float(abn_val) * 1000.0
            else:
                dur_ms = 30000.0 if bname in {"Dash","Ultimate Evasion","Zealot","Frenzy","Angelic Icon","Mirage","Ultimate Defense"} else 0.0
            buff_owner.active_buffs[bname] = dur_ms
            # применить стат-модификаторы из эффектов (если ещё не висел)
            mods = []
            _blvl = int(s.get("level") or 1)
            for fx in (s.get("effects") or []):
                if not isinstance(fx, dict):
                    continue
                if fx.get("name") == "MaxHp":
                    _mhp_p = _resolve_power(fx.get("power")) or 20.0
                    _mhp_add = buff_owner.max_hp * (_mhp_p / 100.0) if fx.get("type") == "PER" else _mhp_p
                    buff_owner.max_hp += _mhp_add
                    buff_owner.hp = min(buff_owner.max_hp, buff_owner.hp + _mhp_add)
                    mods.append(("max_hp", "add", _mhp_add))
                    continue
                _bpairs = []
                if fx.get("stat") and fx.get("op"):
                    _bpairs.append((fx.get("op"), fx.get("stat"), fx.get("value", 0.0)))
                for _nop in ("add", "mul", "sub"):
                    _nd = fx.get(_nop)
                    if isinstance(_nd, dict) and _nd.get("stat"):
                        _bpairs.append((_nop, _nd.get("stat"), _nd.get("value", 0.0)))
                for op, raw_st, raw_v in _bpairs:
                    if isinstance(raw_v, dict):
                        _using = raw_v.get("using")
                        if isinstance(_using, dict) and _using.get("kind"):
                            _allowed_wk = {k.strip().upper() for k in str(_using["kind"]).split(",") if k.strip()}
                            _owner_wk = str(
                                getattr(buff_owner, "weapon_kind", None)
                                or getattr(buff_owner, "weaponKind", None)
                                or (getattr(buff_owner, "equipment", {}) or {}).get("weaponKind")
                                or ""
                            ).upper()
                            if _owner_wk and _owner_wk not in _allowed_wk:
                                continue
                        raw_v = raw_v.get("value", 0.0)
                    if isinstance(raw_v, (list, tuple)):
                        raw_v = raw_v[min(len(raw_v) - 1, max(0, _blvl - 1))] if raw_v else 0.0
                    if not isinstance(raw_v, (int, float, str)):
                        continue
                    val = float(raw_v or 0.0)
                    if val == 0:
                        continue
                    stat = _FULL_STAT_ALIAS.get(raw_st, raw_st)
                    if op == "sub":
                        op = "add"; val = -val
                    if op == "add":
                        setattr(buff_owner, stat, getattr(buff_owner, stat, 0.0) + val)
                    elif op == "mul":
                        setattr(buff_owner, stat, getattr(buff_owner, stat, 1.0) * val)
                    mods.append((stat, op, val))
            buff_owner.active_buff_mods[bname] = mods
            if _old_bhp > 0 and buff_owner.max_hp != _old_bhp:
                buff_owner.hp = min(buff_owner.max_hp, buff_owner.hp * buff_owner.max_hp / _old_bhp)
            if _old_bmp > 0 and buff_owner.max_mp != _old_bmp:
                buff_owner.mp = min(buff_owner.max_mp, buff_owner.mp * buff_owner.max_mp / _old_bmp)
            if _old_bcp > 0 and buff_owner.max_cp != _old_bcp:
                buff_owner.cp = min(buff_owner.max_cp, buff_owner.cp * buff_owner.max_cp / _old_bcp)
            # дублировать все стат-модификаторы баффа на живого саммона хозяина (песни, танцы, АОЕ-баффы, независимо от колонн)
            if buff_owner is u and getattr(u, "pet_hp", 0) > 0 and getattr(u, "pet", None) is not None:
                pet_mods = []
                for stat, op, val in mods:
                    if op == "add":
                        cur = getattr(u.pet, stat, 0.0)
                        setattr(u.pet, stat, cur + val)
                    elif op == "mul":
                        cur = getattr(u.pet, stat, 1.0)
                        setattr(u.pet, stat, cur * val)
                    pet_mods.append((stat, op, val))
                pet_abm = getattr(u.pet, "active_buff_mods", None)
                if pet_abm is None:
                    pet_abm = {}
                    u.pet.active_buff_mods = pet_abm
                pet_abm[bname] = pet_mods
            if s.get("operateType") == "T" or bname in TOGGLE_NAMES:
                buff_owner.toggle_cd[bname] = 180000.0
    # AoE урон по саммону цели (AURA / AREA)
    if hp_dmg > 0 and tgt is not u and _tt in ("AURA", "AREA") and getattr(tgt, "pet_hp", 0) > 0:
        _px = getattr(tgt, "pet_x", tgt.x)
        _py = getattr(tgt, "pet_y", tgt.y)
        _cx, _cy = (u.x, u.y) if _tt == "AURA" else (tgt.x, tgt.y)
        if math.hypot(_px - _cx, _py - _cy) <= 220.0:
            tgt.pet_hp = max(0.0, tgt.pet_hp - hp_dmg)
            if getattr(tgt, "pet", None) is not None:
                tgt.pet.hp = tgt.pet_hp
            if tgt.pet_hp <= 0.0:
                tgt.pet_corpse = True
                if tgt.target == "PET": tgt.target = None
    # бонус за баффы в фазе подготовки (тогглы и саммоны уже начислены выше)
    if env.t * DT < PREP_MS and is_buff and not ("Summon" in fx_names or "Cubic" in name):
        u.step_bonus += 0.12
    u.last_skill_outcome = _sk_outcome
    return hp_dmg


def _apply_buffs(env, u):
    old_hp, old_mp, old_cp = u.max_hp, u.max_mp, u.max_cp
    for b_idx in u.drafted_buffs:
        buff = OLY_BUFF_POOL[BUFF_IDS[b_idx]]
        bname = buff.get("name") or ""
        ab_type = str(buff.get("abnormalType") or "").strip()
        ab_lvl = buff.get("abnormalLevel") if buff.get("abnormalLevel") is not None else buff.get("level", 1)
        if bname and ab_type and not _check_and_replace_abnormal(u, bname, ab_type, ab_lvl):
            bname = ""
        if bname and bname not in u.active_buffs:
            u.active_buffs[bname] = float(buff.get("abnormalTime", 0) or 0) * 1000.0
            mods = []
            _BUFF_STAT_MAP = {
                "pAtk": "p_atk", "mAtk": "m_atk", "pDef": "p_def", "mDef": "m_def",
                "runSpd": "speed", "pAtkSpd": "atk_spd", "mAtkSpd": "m_atk_spd",
                "maxHp": "max_hp", "maxMp": "max_mp", "maxCp": "max_cp",
                "rCrit": "crit_rate", "mCritRate": "mcrit_rate",
                "accCombat": "accuracy", "rEvas": "evasion",
                "rShld": "shield_rate", "sDef": "shield_def",
            }
            for eff in buff.get("effects", []):
                raw_stat = eff.get("stat")
                stat = _BUFF_STAT_MAP.get(raw_stat, raw_stat)
                op = eff.get("op"); val = float(eff.get("value", 0.0))
                if not stat or not op or val == 0:
                    continue
                if op == "add":
                    cur = getattr(u, stat, 0.0)
                    setattr(u, stat, cur + val)
                elif op == "mul":
                    cur = getattr(u, stat, 1.0)
                    setattr(u, stat, cur * val)
                mods.append((stat, op, val))
            u.active_buff_mods[bname] = mods
    if old_hp > 0:
        u.hp = min(u.max_hp, u.hp * u.max_hp / old_hp)
    if old_mp > 0:
        u.mp = min(u.max_mp, u.mp * u.max_mp / old_mp)
    if old_cp > 0:
        u.cp = min(u.max_cp, u.cp * u.max_cp / old_cp)
    for s in u.skills:
        if s.get("cast_ms") is None or s.get("reuse_ms") is None:
            continue
        if "_base_cast_ms" not in s:
            s["_base_cast_ms"] = float(s["cast_ms"])
        if "_base_reuse_ms" not in s:
            s["_base_reuse_ms"] = float(s["reuse_ms"])
        spd = u.m_atk_spd if s.get("isMagic") else u.atk_spd
        base_spd = u.base_m_atk_spd if s.get("isMagic") else u.base_atk_spd
        if spd > 0 and base_spd > 0:
            r = base_spd / spd
            s["cast_ms"] = s["_base_cast_ms"] * r
            if s.get("isMagic") and not s.get("staticReuse", False):
                s["reuse_ms"] = s["_base_reuse_ms"] * r
            else:
                s["reuse_ms"] = s["_base_reuse_ms"]

