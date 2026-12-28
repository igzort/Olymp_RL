import math
import numpy as np
from env.constants import *

def get_obs(env, u=None, e=None):
        if u is None or e is None:
            u, e = env.agent, env.enemy
        if u is None or e is None:
            # среда ещё не сброшена — вернуть нулевой вектор правильной длины
            return np.zeros(env.observation_space.shape[0], dtype=np.float32)
        t_ms = env.t * DT
        # признаки саммона (пета) наблюдаемого бойца u
        _pet = getattr(u, "pet", None)
        if _pet is not None:
            _pet_alive = float(getattr(_pet, "hp", 0.0) > 0)
            _pet_hp_ratio = getattr(_pet, "hp", 0.0) / max(getattr(_pet, "max_hp", 1.0), 1.0)
            _pet_mp_ratio = getattr(_pet, "mp", 0.0) / max(getattr(_pet, "max_mp", 1.0), 1.0)
            _pet_buffs_ratio = min(1.0, len(getattr(_pet, "active_buffs", {})) / 8.0)
            _pet_debuffs_ratio = min(1.0, len(getattr(_pet, "active_debuffs", {})) / 8.0)
            _pet_dist_ratio = (u.dist(_pet) / R_A) if hasattr(_pet, "x") else 0.0
        else:
            _pet_alive = float(getattr(u, "pet_hp", 0.0) > 0)
            _pet_hp_ratio = getattr(u, "pet_hp", 0.0) / max(getattr(u, "pet_max_hp", 1.0), 1.0)
            _pet_mp_ratio = 0.0
            _pet_buffs_ratio = 0.0
            _pet_debuffs_ratio = 0.0
            _pet_x = getattr(u, "pet_x", 0.0)
            _pet_y = getattr(u, "pet_y", 0.0)
            _pet_dist_ratio = math.hypot(u.x - _pet_x, u.y - _pet_y) / R_A if _pet_alive else 0.0
        base = [
            u.hp / u.max_hp, u.mp / u.max_mp, u.cp / max(u.max_cp, 1.0),
            e.hp / e.max_hp, e.mp / e.max_mp, e.cp / max(e.max_cp, 1.0),
            u.x / R_A, u.y / R_A, e.x / R_A, e.y / R_A,
            u.dist(e) / R_A,
            1.0 if t_ms < PREP_MS else 0.0,                                   # фаза подготовки/боя (<30 сек)
            # свой НПЦ-менеджер: относительный вектор до него и доля взятых у него баффов
            ((NPC_POS_AGENT[0] - u.x) if u is env.agent else (NPC_POS_ENEMY[0] - u.x)) / R_A,
            ((NPC_POS_AGENT[1] - u.y) if u is env.agent else (NPC_POS_ENEMY[1] - u.y)) / R_A,
            len(u.drafted_buffs) / NPC_BUFF_MAX,                              # доля НПЦ-баффов [0..1]
            max(0.0, ROUND_MS - t_ms) / ROUND_MS,                              # остаток времени раунда
            u.charges / 7.0, e.charges / 7.0,                                  # заряды Тира/Глада
            _pet_alive, _pet_hp_ratio, _pet_mp_ratio, _pet_buffs_ratio, _pet_debuffs_ratio, _pet_dist_ratio,
            len(u.active_cubics) / 5.0, len(e.active_cubics) / 5.0,           # активные кубики
            # флаги эффектов / контроля / стоек (u)
            float(u.stun > 0), float(u.root > 0), float(u.silence > 0), float(u.fear > 0),
            float(u.anchor > 0), float(u.gloom > 0), float(u.slow > 0), float(u.ud > 0),
            float(u.dash > 0), float(u.zealot > 0), float(u.frenzy > 0), float(u.angelic > 0),
            float(u.mirage > 0), float(u.ue > 0), float(u.sitting),
            # флаги эффектов / контроля / стоек (e)
            float(e.stun > 0), float(e.root > 0), float(e.silence > 0), float(e.fear > 0),
            float(e.anchor > 0), float(e.gloom > 0), float(e.slow > 0), float(e.ud > 0),
            float(e.dash > 0), float(e.zealot > 0), float(e.frenzy > 0), float(e.angelic > 0),
            float(e.mirage > 0), float(e.ue > 0), float(e.sitting),
            float(u.los(e)),
            float(u.target == "SELF"), float(u.target == "PET"), float(u.target == "ENEMY"),
            float(e.cast is not None),
            float(u.cast is not None),
            float(getattr(e, "sleep", 0) > 0),
            float(getattr(e, "paralyze", 0) > 0),
            float(any(u.cd[i] <= 0 and u.mp >= (s.get("mp") or 0) and ((s.get("category") == "Heal") or ("Heal" in (s.get("name") or ""))) for i, s in enumerate(u.skills[:MAX_SK]))),
        ]
        base += env._raycast(u)
        dist_ue = u.dist(e)
        los_ue = u.los(e)
        dmg_cats = ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain")
        ctrl_effs = {"Stun", "Sleep", "Root", "Fear", "Paralyze", "Confuse", "Mute",
                     "PhysicalMute", "Bluff", "Anchor", "Petrification", "TargetCancel", "Cancel",
                     "Silence", "Slow", "Gloom", "Dispel", "Unsummon"}
        _all_archs = ['ARCHER_LIGHT', 'DAGGER_LIGHT', 'HEALER_ROBE', 'MAGE_ROBE', 'TANK_HEAVY', 'WARRIOR_HEAVY']
        _u_arch = str(getattr(u, "archetype", ""))
        _e_arch = str(getattr(e, "archetype", ""))
        base += [1.0 if _u_arch == a_nm else 0.0 for a_nm in _all_archs]
        base += [1.0 if _e_arch == a_nm else 0.0 for a_nm in _all_archs]
        base += [
            min(2.0, float(getattr(u, "auto_range", 40.0)) / 900.0),
            min(3.0, float(getattr(u, "p_atk", 0.0)) / 2000.0),
            min(3.0, float(getattr(u, "m_atk", 0.0)) / 3000.0),
            min(3.0, float(u.eff_p_def()) / 2000.0),
            min(3.0, float(u.eff_m_def()) / 2000.0),
            min(2.0, float(u.eff_speed()) / 200.0),
            1.0 if (u.mp / max(u.max_mp, 1.0)) < 0.25 else 0.0,
        ]
        sk = []
        for i in range(45):
            if i >= len(u.skills):
                sk += [0.0] * 19
                continue
            s = u.skills[i]
            sname = s.get("name") or ""
            mp = s.get("mp") or 0.0
            power = s.get("power") or 0.0
            r = s.get("range")
            cat = s.get("category", "")
            fxn = {x.get("name") for x in (s.get("effects") or []) if isinstance(x, dict)}
            is_nuke = cat in dmg_cats
            is_heal = (cat == "Heal") or ("Heal" in sname) or bool(fxn & {"Heal", "HealPercent", "RestoreHp"})
            is_buff = cat in ("SelfBuff", "Buff", "Toggle") or s.get("targetType") == "PARTY" or "Song of " in sname or "Dance of " in sname
            is_debuff = (cat == "Debuff") or ("Debuff" in fxn)
            is_control = bool(fxn & ctrl_effs)
            is_summon_pet = cat == "Summon"
            is_cubic = "Cubic" in sname
            is_toggle = (s.get("operateType") == "T") or (cat == "Toggle")
            is_charge_builder = sname in CHARGE_BUILD_SKILLS
            already_active = (sname in u.active_toggles) or (sname in u.active_cubics) or (sname in u.active_buffs)
            cd_ready = 1.0 if (u.cd[i] <= 0 and u.cast is None and u.stun <= 0 and u.silence <= 0) else 0.0
            mp_enough = 1.0 if u.mp >= mp else 0.0
            mp_cost_ratio = mp / max(u.max_mp, 1.0)
            range_ok = 1.0 if (r is None or dist_ue <= float(r)) and los_ue else 0.0
            power_norm = min(2.0, power / 150.0)
            tt = s.get("targetType", "")
            is_hostile = is_nuke or is_debuff or is_control
            need_pet_tgt = (tt == "SERVITOR") or ("Servitor" in sname)
            need_self_tgt = (tt in ("ONE", "PARTY_MEMBER")) and (not is_hostile) and (not need_pet_tgt)
            need_enemy_tgt = (tt in ("ONE", "PARTY_MEMBER")) and is_hostile
            sk += [
                1.0,            # slot_exists
                cd_ready,       # cd_ready
                mp_enough,      # mp_enough
                mp_cost_ratio,  # mp_cost_ratio
                range_ok,       # range_ok
                power_norm,     # power_norm
                1.0 if is_nuke else 0.0,           # is_nuke
                1.0 if is_heal else 0.0,           # is_heal
                1.0 if is_buff else 0.0,           # is_buff
                1.0 if is_debuff else 0.0,         # is_debuff
                1.0 if is_control else 0.0,        # is_control
                1.0 if is_summon_pet else 0.0,     # is_summon_pet
                1.0 if is_cubic else 0.0,          # is_cubic
                1.0 if is_toggle else 0.0,         # is_toggle
                1.0 if is_charge_builder else 0.0, # is_charge_builder
                1.0 if already_active else 0.0,    # already_active
                1.0 if need_self_tgt else 0.0,     # need_self_tgt
                1.0 if need_pet_tgt else 0.0,      # need_pet_tgt
                1.0 if need_enemy_tgt else 0.0,    # need_enemy_tgt
            ]
        return np.array(base + sk, dtype=np.float32)

