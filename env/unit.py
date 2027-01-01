import math
from env.constants import OLY_CLASSES, COLS, R_COL

class Unit:
    def __init__(self, name, x, y):
        cdata = None
        for c in OLY_CLASSES.values():
            if c["name"] == name:
                cdata = c
                break
        if cdata is None:
            raise ValueError("unknown class: %s" % name)
        st = cdata["unbuffed_stats"]
        self.name, self.x, self.y = name, x, y
        self.archetype = cdata.get("archetype", "")
        self.max_hp = float(st["HP"])
        self.max_mp = float(st["MP"])
        self.max_cp = float(st["CP"])
        self.hp, self.mp, self.cp = self.max_hp, self.max_mp, self.max_cp
        self.p_atk = float(st["PATK"])
        self.m_atk = float(st["MATK"])
        self.p_def = float(st["PDEF"])
        self.m_def = float(st["MDEF"])
        self.speed = float(st["MOVESP"])
        self.atk_spd = float(st["PATKSPD"])
        self.m_atk_spd = float(st["MATKSPD"])
        self.base_atk_spd = self.atk_spd
        self.base_m_atk_spd = self.m_atk_spd
        wk = cdata.get("equipment", {}).get("weaponKind", "")
        self.auto_range = 900.0 if wk == "BOW" else (80.0 if wk == "POLE" else 45.0)
        self._caster_classes = {
            "Soultaker", "Archmage", "Mystic Muse", "Storm Screamer",
            "Cardinal", "Eva's Saint", "Shillien Saint", "Hierophant",
            "Arcana Lord", "Elemental Master", "Spectral Master",
        }
        self.is_melee = (self.auto_range <= 80.0) and (self.name not in self._caster_classes)
        self.skills = [dict(s) for s in cdata["skills"]]   # своя копия (тайминги пересчитываются после драфта)
        # --- оружейно-несовместимые скиллы у Unit (Олимп 1x1) ---
        cls_name = self.name
        bow_classes = ("Sagittarius", "Moonlight Sentinel", "Ghost Sentinel")
        polearm_classes = ("Dreadnought", "Titan")
        polearm_names = {"Whirlwind", "Wild Sweep", "Howl", "Thunder Storm", "Shock Stomp", "Earthquake", "Provoke"}

        def _weapon_has_bow(s):
            for field in ("using", "weapon"):
                v = s.get(field)
                if isinstance(v, str) and "BOW" in v.upper():
                    return True
            return False

        _kept = []
        for _s in self.skills:
            _sname = str(_s.get("name", ""))
            is_bow = (_sname == "Stunning Shot") or _weapon_has_bow(_s)
            is_pole = _sname in polearm_names
            if is_bow and cls_name not in bow_classes:
                continue  # лучковые скиллы (Stunning Shot и с BOW в using/weapon) только у лучников
            if is_pole and cls_name not in polearm_classes:
                continue  # скиллы пики только у Dreadnought/Titan
            _kept.append(_s)
        self.skills = _kept
        # классы с Trance не используют обычный Sleep
        if any(str(sk.get("name")) == "Trance" for sk in self.skills):
            self.skills = [sk for sk in self.skills if str(sk.get("name")) != "Sleep"]
        self.cd = [0.0] * len(self.skills)
        self.auto_cd = 0.0
        self.auto_cd_max = 1000.0
        self.auto_attacking = False
        self.atk_cd = 0.0
        self.cast = None
        self.target = None
        self.stun = self.root = self.silence = self.phys_silence = self.ud = self.gloom = self.slow = self.tp = self.taunt = 0.0
        self.fear = self.anchor = 0.0
        self.mentalRes = 0.0
        self.fireRes = 0.0
        self.waterRes = 0.0
        self.windRes = 0.0
        self.earthRes = 0.0
        self.holyRes = 0.0
        self.darkRes = 0.0
        self.attack_cancel = 0.0
        self.cancel_res = 0.0
        self.debuff_res = 0.0
        self.dash = self.ue = self.zealot = self.frenzy = self.angelic = self.mirage = 0.0
        self.pet_hp = self.pet_cd = self.pet_x = self.pet_y = 0.0
        self.pet_corpse = False
        self.step_bonus = 0.0
        self.active_buffs = {}       # {skill_name: remaining_ms}
        self.active_buff_mods = {}   # {skill_name: [(stat, op, val), ...]} for rollback
        self.active_debuffs = {}     # {skill_name: remaining_ms} антиспам повторного каста дебаффа
        self.active_toggles = set()  # активированные тоггл-скиллы
        self.active_cubics = set()
        self.cubic_states = {}     # {skill_name: {cid, delay_ms, timer_ms, rem_ms, max_count, chance, power, c1, c2, c3, level}}
        self.active_dots = []      # ???????? DoT ?? ???????: [{name, rem_ms, tick_ms, dmg}]
        self.cubic_logs = []       # ??? ???????????? ??????? ??? ????-???? ? watch.py   # уже вызванные в бою кубики (запрет повторного призыва)
        self.toggle_mods = {}        # {skill_name: [(stat, op, val), ...]} стат-модификаторы тогглов для отката
        self.toggle_cd = {}          # {skill_name: remaining_ms} антиспам-пауза 3.0 сек на включение/выключение
        self.charges = 0             # заряды для Тира/Глада (потолок 7)
        self.pet_max_hp = self.pet_patk = self.pet_spd = self.pet_atk_cd = 0.0
        self.facing = 0.0
        self.rad = 24.0
        self.cid = int(cdata.get("classId", cdata.get("class_id", 0)) or 0)
        self.level = 80
        self.base_hp_regen = float(cdata.get("baseHpRegen", 4.0))   # HP за 3000 мс
        self.base_mp_regen = float(cdata.get("baseMpRegen", 3.0))   # MP за 3000 мс
        self.base_cp_regen = float(cdata.get("baseCpRegen", 5.0))   # CP за 3000 мс
        self.regen_timer = 0.0                                      # накопление до HP_REGENERATE_PERIOD
        self.sitting = False                                        # флаг сидения (Relax и т.п.)
        self._moving = False                                        # флаг движения в текущем тике
        self.damage_dealt = 0.0
        self.mp_spent = 0.0
        self.healed = 0.0
        self.skills_used = 0
        self.drafted_buffs = []
        self.alive = True
        self.last_attacks = []   # последние до 4 автоатак (вкл. урон саммона)
        self.last_heals = []     # последние до 4 хилов

        # --- статы из unbuffed_stats для формул шансов (calcCrit/calcMCrit/calcAtkBreak/calcHitMiss/calcShldUse) ---
        self.wit = float(st.get("WIT", 1))
        self.dex = float(st.get("DEX", 1))
        self.str = float(st.get("STR", 1))
        self.men = float(st.get("MEN", 1))
        self.con = float(st.get("CON", 35))
        self.int = float(st.get("INT", 20))
        _dex_sqrt = math.sqrt(max(self.dex, 1.0)) * 6.0
        _wpn_acc = -3.75 if wk in ('BOW', 'POLE') else (4.75 if wk in ('BLUNT', 'FIST') else 0.0)
        self.accuracy = _dex_sqrt + 95.0 + _wpn_acc + float(st.get('ACCCOMBAT', st.get('ACCURACY', 0)))
        self.evasion = _dex_sqrt + 93.2 + float(st.get('REVAS', st.get('EVASION', 0)))
        _base_wpn_crit = 12.0 if wk in ('DAGGER', 'BOW') else (8.0 if wk in ('SWORD', 'DUAL', 'POLE') else 4.0)
        _dex_crit_mult = 1.009 ** (self.dex - 19.360)
        _extra_crit = max(0.0, float(st.get('CRITRATE', 4.0)) - 4.0) * 10.0
        _wpn_str = str(cdata.get('equipment', {}).get('weapon', ''))
        _focus_bonus = 84.0 if ('Focus' in _wpn_str and _extra_crit == 0.0) else 0.0
        self.crit_rate = _base_wpn_crit * 10.0 * _dex_crit_mult + _extra_crit + _focus_bonus
        self.mcrit_rate = (1.05 ** (self.wit - 20.0)) * 10.0
        self.has_shield = bool(cdata.get("equipment", {}).get("shield", False) or st.get("HAS_SHIELD", False))
        _raw_rshld = float(st.get("SHIELD_RATE", st.get("RSHLD", 0)) or 0)
        self.shield_rate = (_raw_rshld if _raw_rshld > 0 else 20.0) if self.has_shield else 0.0
        _raw_sdef = float(st.get("SHIELD_DEF", 0) or 0)
        self.shield_def = (_raw_sdef if _raw_sdef > 0 else 271.0) if self.has_shield else 0.0
        self.shield_defence_angle = float(st.get("SHIELD_DEFENCE_ANGLE", 0))
        self.def_crit_rate = float(st.get("DEFENCE_CRITICAL_RATE", 0))
        self.def_crit_rate_add = float(st.get("DEFENCE_CRITICAL_RATE_ADD", 0))
        self.vampiric_pct = 0.0
        self.reflect_pct = 0.0
        self.heal_effect_mult = 1.0
        self.p_skill_evas = 0.0
        self.debuff_immunity = 0.0
        self.reg_hp_add = 0.0
        self.reg_mp_add = 0.0
        self.crit_dmg_add = float(st.get("CRITDMGADD", 0))
        self.crit_dmg_mult = 1.0
        self.crit_dmg_pos = 1.0
        self.invul_ms = 0.0

        self.passive_names = {p.get("name") for p in cdata.get("passives", []) if isinstance(p, dict)}
        self.passive_traits = {}
        self.blow_rate_mult = 1.0
        self.aegis = ("Aegis" in self.passive_names) or (self.name in ("Phoenix Knight", "Hell Knight"))
        if self.aegis and self.shield_defence_angle < 240.0:
            self.shield_defence_angle = 240.0
        self.magic_mp_mult = 1.0
        self.dance_mp_mult = 1.0
        self.is_player = True
        _has_sm = "Skill Mastery" in self.passive_names
        self.skill_critical = (4.0 if self.archetype in ("MAGE_ROBE", "HEALER_ROBE", "SUMMONER_ROBE") else 1.0) if _has_sm else 0.0
        self.skill_critical_probability = 1.0
        self.final_fortress_pdef = 215.75 if "Final Fortress" in self.passive_names else 0.0
        self.final_frenzy_patk = 129.3 if "Final Frenzy" in self.passive_names else 0.0
        self.acrobatic_evas = 6.0 if "Acrobatic Move" in self.passive_names else 0.0
        self.esprit_mp = 1.5 if "Esprit" in self.passive_names else 0.0
        self.clear_mind_mp = 4.9 if "Clear Mind" in self.passive_names else 0.0
        self.weapon_kind = str(wk or "").upper()
        if "Assassination" in self.passive_names and wk == "DAGGER":
            self.blow_rate_mult *= 1.20
        if "Divine Lore" in self.passive_names:
            self.magic_mp_mult *= 0.95
        if "Summon Lore" in self.passive_names and cdata.get("equipment", {}).get("armor") in ("ROBE", "MAGIC"):
            self.magic_mp_mult *= 0.97
        if "Inner Rhythm" in self.passive_names:
            self.dance_mp_mult *= 0.90
        if "Archery" in self.passive_names and wk == "BOW":
            self.auto_range += 100.0
        if "Long Shot" in self.passive_names and wk == "BOW":
            self.auto_range += 400.0
        if "Quick Step" in self.passive_names and self.name == "Adventurer" and self.speed < 135.0:
            self.speed += 11.0
        self.reg_mp_mult = 1.0
        if "Shield Mastery" in self.passive_names and self.has_shield:
            self.shield_rate *= 2.0 if self.archetype == "TANK_HEAVY" else 1.5
        if "Knighthood" in self.passive_names and self.has_shield:
            self.shield_def *= 1.1
        if "Fast HP Recovery" in self.passive_names:
            self.reg_hp_add += 4.0
        if "Fast Mana Recovery" in self.passive_names:
            self.reg_mp_add += 3.4
        if "Focus Mind" in self.passive_names:
            self.reg_mp_add += 3.1
        if "Mana Recovery" in self.passive_names and cdata.get("equipment", {}).get("armor") in ("ROBE", "MAGIC"):
            self.reg_mp_mult *= 1.2
        if "Quick Recovery" in self.passive_names:
            for _sk in self.skills:
                if _sk.get("isMagic") and _sk.get("reuse_ms") is not None:
                    _sk["reuse_ms"] = float(_sk["reuse_ms"]) * 0.70
        for p in cdata.get("passives", []):
            if not isinstance(p, dict):
                continue
            for eff in p.get("effects") or []:
                if isinstance(eff, dict) and eff.get("name") == "DefenceTrait":
                    for tk, tv in eff.items():
                        if tk != "name" and isinstance(tv, (int, float)):
                            self.passive_traits[tk] = self.passive_traits.get(tk, 0.0) + float(tv)


        # Cardinal (cid 97): исключаем чужой скилл Vampiric Touch, оставить олимпийские
        # Augment: Prominence, Might of Heaven и Mana Burn.
        if self.cid == 97:
            self.skills = [s for s in self.skills if s.get("name") != "Vampiric Touch"]

    def eff_p_atk(self): return self.p_atk + (self.final_frenzy_patk if self.hp < self.max_hp * 0.30 else 0.0)
    def eff_p_def(self): return self.p_def + (1800.0 if self.ud > 0 else 0.0) + (self.final_fortress_pdef if self.hp < self.max_hp * 0.30 else 0.0)
    def eff_m_def(self): return (self.m_def + (1350.0 if self.ud > 0 else 0.0)) * (0.77 if self.gloom > 0 else 1.0)
    def eff_speed(self): return self.speed * (1.30 if self.dash > 0 else 1.0) * (0.70 if self.slow > 0 else 1.0)
    def eff_evasion(self): return self.evasion + (self.acrobatic_evas if getattr(self, '_moving', False) else 0.0)
    def dist(self, o): return math.hypot(self.x - o.x, self.y - o.y)

    def los(self, o):
        if o is not self and "Stealth" in getattr(o, "active_buffs", {}):
            return False
        x1, y1, x2, y2 = self.x, self.y, o.x, o.y
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy
        for cx, cy in COLS:
            t = max(0.0, min(1.0, ((cx - x1) * dx + (cy - y1) * dy) / L2)) if L2 else 0.0
            if math.hypot(x1 + t * dx - cx, y1 + t * dy - cy) < R_COL + 10.0: return False
        return True

    def best_atk_range(self):
        best = float(self.auto_range)
        for s in self.skills:
            if s.get("category") not in ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain"):
                continue
            r = float(s.get("range") or 0)
            if r > best:
                best = r
        return best


