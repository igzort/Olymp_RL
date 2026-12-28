import math, random, json, os
import torch
import numpy as np
import gymnasium as gym
from gymnasium import spaces
from sb3_contrib import MaskablePPO

_HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(_HERE, "olymp_full.json"), encoding="utf-8") as _f:
    _OLYMP_DB = json.load(_f)
OLY_CLASSES = _OLYMP_DB["classes"]       # 31 полных профилей классов
OLY_BUFF_POOL = _OLYMP_DB["oly_buff_pool"]  # 13 баффов пула Олимпиады
BUFF_IDS = list(OLY_BUFF_POOL.keys())    # порядок драфта: индекс 0..12

MAX_SK, R_A, R_COL, DT, MAX_STEPS = 64, 620.0, 40.0, 100.0, 1800
ARENA_W, ARENA_H = 620.0, 480.0
HP_REGENERATE_PERIOD = 3000.0  # мс — период регенерации HP/MP/CP (как в Formulas.java)
DRAFT_STEPS = 9
DRAFT_ACTION_OFFSET = 10 + MAX_SK        # 74; действие драфта = DRAFT_ACTION_OFFSET + b_idx
TARGET_ACTION_OFFSET = DRAFT_ACTION_OFFSET + len(BUFF_IDS)  # +0: SELF, +1: PET, +2: ENEMY
# --- фазы раунда (олимпиада) ---
DRAFT_MS = 15000.0      # драфт НПЦ/ЛС-баффов: 0.0–15.0 сек
PREP_MS = 30000.0       # самоподготовка: 15.0–30.0 сек (ворота закрыты, нет движения/атак)
ROUND_MS = 180000.0     # полная длительность раунда: 180.0 сек (MAX_STEPS * DT)
DRAFT_INTERVAL_MS = DRAFT_MS / DRAFT_STEPS           # ~1666.7 мс между выборами баффа
DRAFT_TICK_INTERVAL = max(1, int(round(DRAFT_INTERVAL_MS / DT)))  # в тиках среды (DT = 100 мс)

# --- фиксированный спавн бойцов внутри круглой арены (R_A = 600) ---
SPAWN_POS_AGENT = (-500.0, 0.0)       # фиксированный спавн правого бойца (+500, 0)
SPAWN_POS_ENEMY = (500.0, 0.0)      # фиксированный спавн левого бойца (-500, 0)
NPC_POS_AGENT = (700.0, 0.0)         # НПЦ-менеджер правого бойца (баффы на preparación)
NPC_POS_ENEMY = (-700.0, 0.0)        # НПЦ-менеджер левого бойца (баффы на preparación)
NPC_BUFF_MAX = 5                     # максимум баффов у НПЦ
NPC_BUFF_DIST = 120.0                # дистанция до НПЦ для взятия баффа
NPC_BUFF_REWARD = 0.15               # награда за один взятый у НПЦ бафф

CHARGE_BUILD_SKILLS = {
    "Raging Force", "Sonic Rage", "Sonic Focus", "Focus Force",
    "Focus Sonic Mastery", "Focus Force Mastery",
}  # навыки накопления зарядов Тира/Глада (потолок 7)
CHARGE_STRIKE_SKILLS = {
    "Triple Sonic Slash", "Sonic Blaster", "Sonic Buster", "Sonic Storm",
    "Force Blaster", "Force Buster", "Force Storm",
    "Hurricane Assault", "Burning Fist", "Punch of Doom",
}  # ударные навыки с зарядами: тратят 2 заряда и +15% урона за потраченный заряд

ARCHETYPE_PRIO = {
    "WARRIOR": [8, 5, 1, 0, 3, 12],      # Might, Haste, Shield, Wind Walk, Blessed Body, Concentration
    "TANK":    [1, 3, 5, 0, 12, 2],      # Shield, Blessed Body, Haste, Wind Walk, Concentration, Magic Barrier
    "ARCHER":  [5, 8, 0, 1, 11, 10],     # Haste, Might, Wind Walk, Shield, Death Whisper, Focus
    "MAGE":    [6, 7, 2, 4, 0, 10],      # Acumen, Empower, Magic Barrier, Blessed Soul, Wind Walk, Focus
}

COLS = [(0.0, 0.0)]
R_COL = 95.0
DIRS = [(0,0),(0,1),(0.707,0.707),(1,0),(0.707,-0.707),(0,-1),(-0.707,-0.707),(-1,0),(-0.707,0.707)]

TOGGLE_NAMES = ("Arcane Wisdom", "Arcane Power", "Vicious Stance", "Transfer Pain", "Parry Stance", "Fortitude", "Defense Aura", "Guard Stance", "Riposte Stance", "Focus Skill Mastery", "Accuracy", "Soul Guard", "War Frenzy", "Fist Fury", "Polearm Accuracy", "Holy Blade", "Shield Fortress", "Holy Armor", "Dark Weapon")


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
        self.accuracy = float(st.get("ACCURACY", 0))
        self.evasion = float(st.get("EVASION", 0))
        self.crit_rate = float(st.get("CRITRATE", st.get("crit_rate", 4.0))) * 10.0
        if wk in ("SWORD", "DAGGER", "BOW", "FIST"):
            self.crit_rate += 84.0
        self.mcrit_rate = (1.05 ** (self.wit - 20.0)) * 80.0
        self.shield_rate = float(st.get("SHIELD_RATE", 0))
        self.shield_def = float(st.get("SHIELD_DEF", 0))
        self.shield_defence_angle = float(st.get("SHIELD_DEFENCE_ANGLE", 0))
        self.def_crit_rate = float(st.get("DEFENCE_CRITICAL_RATE", 0))
        self.def_crit_rate_add = float(st.get("DEFENCE_CRITICAL_RATE_ADD", 0))
        self.has_shield = bool(st.get("HAS_SHIELD", False))

        # Cardinal (cid 97): исключаем чужой скилл Vampiric Touch, оставить олимпийские
        # Augment: Prominence, Might of Heaven и Mana Burn.
        if self.cid == 97:
            self.skills = [s for s in self.skills if s.get("name") != "Vampiric Touch"]

    def eff_p_def(self): return self.p_def + (1800.0 if self.ud > 0 else 0.0)
    def eff_m_def(self): return (self.m_def + (1350.0 if self.ud > 0 else 0.0)) * (0.77 if self.gloom > 0 else 1.0)
    def eff_speed(self): return self.speed * (1.30 if self.dash > 0 else 1.0) * (0.70 if self.slow > 0 else 1.0)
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


def move_vec(x, y, vx, vy, step, pillars=None):
    max_x, max_y = ARENA_W - 24.0, ARENA_H - 24.0
    nx = max(-max_x, min(max_x, x + vx * step))
    ny = max(-max_y, min(max_y, y + vy * step))
    cols = pillars if pillars is not None else [(cx, cy, R_COL) for cx, cy in COLS]
    for cx, cy, cr in cols:
        safe_r = float(cr) + 18.0
        if math.hypot(nx - cx, ny - cy) <= safe_r:
            rx, ry = x - cx, y - cy
            rl = math.hypot(rx, ry) or 1.0
            tx, ty = -ry / rl, rx / rl
            if tx * vx + ty * vy < 0:
                tx, ty = -tx, -ty
            sx = max(-max_x, min(max_x, x + tx * step))
            sy = max(-max_y, min(max_y, y + ty * step))
            sr = math.hypot(sx - cx, sy - cy) or 1.0
            if sr < safe_r + 0.5:
                sx = max(-max_x, min(max_x, cx + (sx - cx) / sr * (safe_r + 0.5)))
                sy = max(-max_y, min(max_y, cy + (sy - cy) / sr * (safe_r + 0.5)))
            return sx, sy
    return nx, ny


class OlympArenaEnv(gym.Env):
    def __init__(self, agent_class=None, enemy_class=None, seed=None):
        super().__init__()
        self.fixed_a, self.fixed_e = agent_class, enemy_class
        self.rng = random.Random(seed)
        self.action_space = spaces.Discrete(10 + MAX_SK + len(BUFF_IDS) + 3)
        self.opp_model = None
        self.agent = self.enemy = None
        self.pillars = []
        self.t = 0
        # размерность наблюдения всегда равна фактической длине вектора из _get_obs
        _tmp_name = next(iter(OLY_CLASSES.values()))["name"]
        _tmp_u = Unit(_tmp_name, 0.0, 0.0)
        _tmp_e = Unit(_tmp_name, 0.0, 0.0)
        self.observation_space = spaces.Box(-5.0, 5.0, (len(self._get_obs(_tmp_u, _tmp_e)),), dtype=np.float32)

    def load_opp_weights(self, path="opp_weights.pt"):
        if self.opp_model is None:
            self.opp_model = MaskablePPO("MlpPolicy", self, policy_kwargs=dict(net_arch=[256, 256]), device="cpu")
        self.opp_model.policy.load_state_dict(
            torch.load(path, map_location="cpu", weights_only=True)
        )

    def reset(self, seed=None, options=None):
        super().reset(seed=seed)
        if seed is not None: self.rng = random.Random(seed)
        all_names = [c["name"] for c in OLY_CLASSES.values()]
        ac = self.fixed_a or self.rng.choice(all_names)
        ec = self.fixed_e or self.rng.choice(all_names)
        # фиксированный спавн по краям круглой арены (дистанция 1000)
        self.agent = Unit(ac, SPAWN_POS_AGENT[0], SPAWN_POS_AGENT[1])   # (+500, 0)
        self.enemy = Unit(ec, SPAWN_POS_ENEMY[0], SPAWN_POS_ENEMY[1])   # (-500, 0)
        self.agent._prep_used = set(); self.enemy._prep_used = set()
        self.use_self_play = False
        self.t = 0
        self._next_draft_tick = 0      # следующий тик, когда разрешён выбор баффа в драфте
        self._first_blood = None
        self._heal_reward_total = 0.0
        self._dmg_a_total = 0.0
        self._dmg_e_total = 0.0
        if self.rng.random() < 0.5:
            self.pillars = [(0.0, 0.0, 95.0)]
        else:
            self.pillars = self._random_pillars()
        # милишники начинают бой с зажатой автоатакой (F1), как в клиенте L2
        for u in (self.agent, self.enemy):
            if u.auto_range <= 80:
                u.auto_attacking = True
        return self._get_obs(self.agent, self.enemy), {}

    def _ready(self, u, i):
        s = u.skills[i]
        _mp_req = 10.0 if (s.get("name") == "Augment: Prominence" and u is getattr(self, "enemy", None) and not getattr(self, "use_self_play", False)) else float(s.get("mp") or 0)
        if u.cd[i] > 0 or u.cast is not None or u.mp < _mp_req or u.stun > 0 or getattr(u, "sleep", 0.0) > 0 or getattr(u, "fear", 0.0) > 0 or getattr(u, "anchor", 0.0) > 0 or getattr(u, "paralyze", 0.0) > 0: return False
        if s.get("cast_ms") is None and s.get("operateType") != "T":
            return False
        if s.get("isMagic", True) and u.silence > 0: return False
        if (not s.get("isMagic", True)) and s.get("operateType") != "T" and getattr(u, "phys_silence", 0.0) > 0: return False
        return True

    def action_masks(self, u=None, e=None):
        u, e = u or self.agent, e or self.enemy
        n = 10 + MAX_SK + len(BUFF_IDS) + 3
        m = np.zeros(n, dtype=bool)
        t_ms = self.t * DT
        if u.pet_hp <= 0 and getattr(e, "pet_hp", 0.0) <= 0 and u.target == "PET":
            u.target = None
        if u.cast is not None:
            m[0] = True
            return m
        # --- фаза подготовки у НПЦ: 0.0–30.0 сек, ворота закрыты ---
        if t_ms < PREP_MS:
            m[1:9] = False       # движение запрещено (m[1:8])
            m[0] = False         # ожидание временно закрыто — переопределяется ниже
            m[9] = False         # автоатака запрещена в подготовке
            if u.stun <= 0:
                m[TARGET_ACTION_OFFSET + 0] = (u.target != "SELF")
                m[TARGET_ACTION_OFFSET + 1] = (u.pet_hp > 0 and u.target != "PET")
                m[TARGET_ACTION_OFFSET + 2] = False
            aug_ids = {"3141", "3140", "3153"}
            npc_cnt = sum(1 for bi in u.drafted_buffs if str(BUFF_IDS[bi]) not in aug_ids)
            if self.t >= self._next_draft_tick and t_ms < 10000.0:
                for b_idx in range(len(BUFF_IDS)):
                    if b_idx not in u.drafted_buffs:
                        is_aug = str(BUFF_IDS[b_idx]) in aug_ids
                        if is_aug or npc_cnt < NPC_BUFF_MAX:
                            m[DRAFT_ACTION_OFFSET + b_idx] = True
            # скиллы подготовки: селф-баффы, togглы, саммоны, кубики, баффы саммонов, песни/танцы, итем-скиллы
            for i, s in enumerate(u.skills[:MAX_SK]):
                idx = 10 + i
                if idx >= n:
                    break
                name = s.get("name", "")
                target = s.get("targetType")
                cat = s.get("category", "")
                fxn = {fx.get("name") for fx in (s.get("effects") or []) if isinstance(fx, dict)}
                is_damage_cat = cat in ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain")
                is_ctrl = bool(fxn & {"Stun","Sleep","Root","Fear","Paralyze","Confuse","Mute","PhysicalMute","Anchor","Silence","Slow","Gloom","Cancel","Dispel","Unsummon","Debuff","Bluff","TargetCancel","RandomizeHate","DeleteHateOfMe"})
                is_debuff = cat == "Debuff" or "Debuff" in fxn

                is_toggle = (s.get("operateType") == "T") or (cat == "Toggle")
                is_summon = cat == "Summon" or "Cubic" in name
                is_servitor = "Servitor" in name
                is_self_buff = (target in ("SELF", "PARTY") or (target in ("ONE", "PARTY_MEMBER") and cat in ("SelfBuff", "Buff"))) and not is_damage_cat and not is_ctrl and not is_debuff
                is_item_skill = "Item Skill" in name
                is_song_dance = "Song of " in name or "Dance of " in name
                # --- общие 1x1 запреты (актуальны и в подготовке, и в бою) ---
                if name in ("Sacrifice", "Relax", "Balance Life", "Recharge", "Mass Recharge") or name.startswith("Mass Summon "):
                    m[idx] = False
                    continue
                if name in ("Aura of Hate", "Aggression"):
                    m[idx] = False
                    continue
                if name in ("Mortal Blow", "Sting") and getattr(u, "auto_range", 200) != 80:
                    m[idx] = False
                    continue
                if name == "Polearm Accuracy" and u.name != "Dreadnought":
                    m[idx] = False
                    continue
                # toggl на КД — недоступен (включая TOGGLE_NAMES, например Transfer Pain)
                if (is_toggle or name in TOGGLE_NAMES) and u.toggle_cd.get(name, 0.0) > 0.0:
                    m[idx] = False
                    continue
                # призыв саммона — только если питомец мёртв (кроме кубиков)
                if "Summon" in name and "Cubic" not in name and u.pet_hp > 0:
                    m[idx] = False
                    continue
                # Servitor-скиллы — только если питомец жив
                if is_servitor and u.pet_hp <= 0:
                    m[idx] = False
                    continue
                allowed = is_toggle or is_summon or is_self_buff or is_item_skill or is_song_dance or target in ("PET", "NONE")
                # при MP < 40% не тратить ману на платные скиллы (кроме Clarity, Invocation, Body To Mind)
                if allowed and u.mp < u.max_mp * 0.40 and (s.get("mp") or 0) > 0 and name not in ("Clarity", "Invocation", "Body To Mind"):
                    allowed = False
                # Body To Mind: запрет при MP > 30% или HP < 40%
                if name == "Body To Mind" and (u.mp / max(u.max_mp, 1.0) > 0.30 or u.hp / max(u.max_hp, 1.0) < 0.40):
                    allowed = False
                if name in ("Bandage", "Cure Bleeding", "Remove Bleed") and getattr(u, "bleed", 0) <= 0:
                    allowed = False
                if name in ("Cure Poison", "Antidote", "Poison Recovery") and getattr(u, "poison", 0) <= 0:
                    allowed = False
                if name == "Purify" and getattr(u, "bleed", 0) <= 0 and getattr(u, "poison", 0) <= 0 and getattr(u, "anchor", 0) <= 0 and getattr(u, "paralyze", 0) <= 0:
                    allowed = False
                if (cat in ("SelfBuff", "Buff") or "Song of " in name or "Dance of " in name or "Cubic" in name) and (name in u.active_buffs or name in u.active_cubics):
                    allowed = False
                # запрет повторного использования любого скилла/баффа/песни/танца/тоггла/кубика в подготовке
                if i in getattr(u, "_prep_used", set()) or name in u.active_toggles or name in u.active_buffs or name in u.active_cubics:
                    allowed = False
                is_rl_unit = (u is self.agent) or getattr(self, "use_self_play", False)
                if is_rl_unit and name in ("Zealot", "Frenzy", "Guts", "Angelic Icon") and u.hp > u.max_hp * 0.30:
                    allowed = False
                if is_damage_cat or is_ctrl or is_debuff or (name == "Curse Death Link" and u.hp > u.max_hp * 0.50):
                    allowed = False
                if target in ("ONE", "PARTY_MEMBER"):
                    if u.target not in ("SELF", "PET") or (u.target == "PET" and u.pet_hp <= 0):
                        allowed = False
                m[idx] = bool(allowed)
            # m[0]: ждать можно только когда все доступные скиллы подготовки прожены
            if any(m[10:]):
                m[0] = False
            else:
                m[0] = True
            return m
            for i, s in enumerate(u.skills[:MAX_SK]):
                idx = 10 + i
                if idx >= n:
                    break
                name = s.get("name", "")
                target = s.get("targetType")
                cat = s.get("category", "")
                fxn = {fx.get("name") for fx in (s.get("effects") or []) if isinstance(fx, dict)}
                is_damage_cat = cat in ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain")
                is_ctrl = bool(fxn & {"Stun","Sleep","Root","Fear","Paralyze","Confuse","Mute","PhysicalMute","Anchor","Silence","Slow","Gloom","Cancel","Dispel","Unsummon","Debuff"})
                is_debuff = cat == "Debuff" or "Debuff" in fxn
                is_summon = cat == "Summon" or "Cubic" in name
                is_charge = name in CHARGE_BUILD_SKILLS
                is_toggle = (s.get("operateType") == "T") or (cat == "Toggle")
                is_self_buff = (target == "SELF") and not is_damage_cat and not is_ctrl and not is_debuff
                allowed = is_summon or is_charge or is_toggle or is_self_buff or target in ("PET", "NONE")
                # при MP < 40% не тратить ману на платные селф-баффы (кроме Clarity, Invocation, Body To Mind)
                if allowed and u.mp < u.max_mp * 0.40 and (s.get("mp") or 0) > 0 and name not in ("Clarity", "Invocation", "Body To Mind"):
                    allowed = False
                # Body To Mind: запрет при MP > 30% или HP < 40%
                if name == "Body To Mind" and (u.mp / max(u.max_mp, 1.0) > 0.30 or u.hp / max(u.max_hp, 1.0) < 0.40):
                    allowed = False
                if name in ("Bandage", "Cure Bleeding", "Remove Bleed") and getattr(u, "bleed", 0) <= 0:
                    allowed = False
                if name in ("Sacrifice", "Relax"): allowed = False
                if name == "Polearm Accuracy" and u.name != "Dreadnought": allowed = False
                if name in ("Cure Poison", "Antidote", "Poison Recovery") and getattr(u, "poison", 0) <= 0:
                    allowed = False
                if name == "Purify" and getattr(u, "bleed", 0) <= 0 and getattr(u, "poison", 0) <= 0 and getattr(u, "anchor", 0) <= 0 and getattr(u, "paralyze", 0) <= 0:
                    allowed = False
                if (cat in ("SelfBuff", "Buff") or "Song of " in name or "Dance of " in name or "Cubic" in name) and (name in u.active_buffs or name in u.active_cubics):
                    allowed = False
                m[idx] = bool(allowed)
            return m
        m[0] = True
        if u.stun <= 0 and u.root <= 0: m[1:9] = True
        if u.stun <= 0 and getattr(u, "sleep", 0.0) <= 0 and getattr(u, "fear", 0.0) <= 0 and getattr(u, "anchor", 0.0) <= 0 and getattr(u, "paralyze", 0.0) <= 0 and u.auto_cd <= 0 and u.target == "ENEMY" and u.dist(e) <= u.auto_range and u.los(e): m[9] = True
        if u.stun <= 0:
            taunted = getattr(u, "taunt", 0.0) > 0
            m[TARGET_ACTION_OFFSET + 0] = (not taunted) and (u.target != "SELF")
            m[TARGET_ACTION_OFFSET + 1] = (not taunted) and ((u.pet_hp > 0 or getattr(e, "pet_hp", 0.0) > 0) and u.target != "PET")
            m[TARGET_ACTION_OFFSET + 2] = (u.target != "ENEMY")
        LIMIT_NAMES = ("Frenzy", "Zealot", "Guts", "Angelic Icon")
        BUFF_FLAG_MAP = {
            "Zealot": "zealot", "Frenzy": "frenzy", "Dash": "dash",
            "Mirage": "mirage", "Angelic Icon": "angelic", "Ultimate Evasion": "ue",
        }
        for i, s in enumerate(u.skills[:MAX_SK]):
            if self._ready(u, i):
                name = s.get("name", "")
                cat = s.get("category", "")
                is_toggle = (s.get("operateType") == "T" or s.get("category") == "Toggle")
                # --- общие 1x1 запреты (актуальны и в подготовке, и в бою) ---
                if name in ("Sacrifice", "Relax", "Balance Life", "Recharge", "Mass Recharge") or name.startswith("Mass Summon "):
                    m[10 + i] = False
                    continue
                if name == "Polearm Accuracy" and u.name != "Dreadnought":
                    m[10 + i] = False
                    continue
                if (is_toggle or name in TOGGLE_NAMES) and u.toggle_cd.get(name, 0.0) > 0.0:
                    m[10 + i] = False
                    continue
                if (is_toggle or name in TOGGLE_NAMES) and name in u.active_toggles:
                    m[10 + i] = False
                    continue
                if name in ("Mortal Blow", "Sting") and getattr(u, "auto_range", 200) != 80:
                    m[10 + i] = False
                    continue
                if name in CHARGE_BUILD_SKILLS and u.charges >= 7:
                    m[10 + i] = False
                    continue
                fxn = {fx.get("name") for fx in (s.get("effects") or []) if isinstance(fx, dict)}

                # запрет повторного вызова кубика в бою
                if "Cubic" in name and name in u.active_cubics:
                    m[10 + i] = False
                    continue
                # Relax и Curse Death Link только при HP <= 50%
                if name in ("Relax", "Curse Death Link") and u.hp > u.max_hp * 0.50:
                    m[10 + i] = False
                    continue

                # 1) если питомец уже жив — запретить призыв саммона (кроме кубиков)
                if u.pet_hp > 0 and s.get("category") == "Summon" and "Cubic" not in name:
                    m[10 + i] = False
                    continue

                # 1.5) все Servitor-скиллы требуют живого питомца
                if "Servitor" in name and u.pet_hp <= 0:
                    m[10 + i] = False
                    continue

                # 1.6) Servitor Heal лечит питомца, только если питомец жив и не на полный HP
                if name == "Servitor Heal" and u.pet_hp <= 0:
                    m[10 + i] = False
                    continue
                if name == "Servitor Heal" and u.pet_hp >= u.pet_max_hp * 0.50:
                    m[10 + i] = False
                    continue
                if name == "Servitor Recharge":
                    _p_obj = getattr(u, "pet", None)
                    _p_mp = getattr(_p_obj, "mp", 0.0) if _p_obj is not None else 0.0
                    _p_mmp = getattr(_p_obj, "max_mp", 1.0) if _p_obj is not None else 1.0
                    if _p_mp >= _p_mmp * 0.50 or u.mp < u.max_mp * 0.25:
                        m[10 + i] = False
                        continue

                # 2) Corpse Burst / Corpse Life Drain требуют трупа саммона
                if name in ("Corpse Burst", "Corpse Life Drain") and not (u.pet_corpse or e.pet_corpse):
                    m[10 + i] = False
                    continue
                if name == "Erase":
                    ep_hp = getattr(e, "pet_hp", 0.0)
                    ep_d = math.hypot(getattr(e, "pet_x", e.x) - u.x, getattr(e, "pet_y", e.y) - u.y)
                    if ep_hp <= 0.0 or u.pet_hp > 0.0 or u.target != "PET" or ep_d > 600.0 or not u.los(e):
                        m[10 + i] = False
                        continue
                    m[10 + i] = True
                    continue

                # 3) хил при HP >= 92% — запрет (кроме Balance Life)
                is_heal = (cat == "Heal") or ("Heal" in fxn) or ("RestoreHp" in fxn)
                if is_heal and name != "Balance Life" and u.hp >= u.max_hp * 0.92:
                    m[10 + i] = False
                    continue

                # Cure Bleeding — только если на кастере есть активное кровотечение
                if name == "Body To Mind" and (u.mp / max(u.max_mp, 1.0) > 0.30 or u.hp / max(u.max_hp, 1.0) < 0.40):
                    m[10 + i] = False
                    continue
                if name in ("Bandage", "Cure Bleeding", "Remove Bleed") and getattr(u, "bleed", 0) <= 0 and not any("Bleed" in dn for dn in u.active_debuffs):
                    m[10 + i] = False
                    continue
                # Poison Recovery — только если на кастере есть активный яд
                if name in ("Cure Poison", "Antidote", "Poison Recovery") and getattr(u, "poison", 0) <= 0 and not any("Poison" in dn for dn in u.active_debuffs):
                    m[10 + i] = False
                    continue
                # Purify / Vitalize — только если на кастере есть яд/кровотечение/якорь/паралич
                if name in ("Purify", "Vitalize") and getattr(u, "bleed", 0) <= 0 and getattr(u, "poison", 0) <= 0 and getattr(u, "anchor", 0) <= 0 and getattr(u, "paralyze", 0) <= 0 and not any(k in dn for dn in u.active_debuffs for k in ("Bleed", "Poison", "Anchor", "Paralyze")):
                    m[10 + i] = False
                    continue

                # --- общая проверка баффа: заблокировать перекаст, если бафф висит > 10 сек ---
                is_damage_cat = s.get("category") in ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain")
                is_ctrl = bool(fxn & {"Stun","Sleep","Root","Fear","Paralyze","Confuse","Mute","PhysicalMute","Anchor","Silence","Slow","Gloom","Cancel","Dispel","Unsummon","Debuff"})
                is_debuff = (s.get("category") == "Debuff" or "Debuff" in fxn) and name not in ("Purify", "Vitalize", "Cure Poison", "Cure Bleeding", "Poison Recovery")
                is_heal = (cat == "Heal") or ("Heal" in fxn) or ("RestoreHp" in fxn)
                is_song_dance = s.get("targetType") == "PARTY" or "Song of " in name or "Dance of " in name
                is_skill_buff = (
                    s.get("category") in ("Buff", "SelfBuff")
                    or (s.get("operateType") == "A2" and s.get("targetType") in ("SELF","ONE","PARTY_MEMBER","PARTY")
                        and not is_damage_cat and not is_ctrl and not is_heal)
                    or is_song_dance
                )
                buff_blocked = is_skill_buff and name in u.active_buffs and u.active_buffs[name] > 10000.0
                debuff_blocked = (is_ctrl or is_debuff) and name in e.active_debuffs and e.active_debuffs[name] > 1500.0
                # Sleep / Trance / Dryad Root / Anchor / Silence: нельзя накладывать, если уже висит > 1500 мс
                if name in ("Sleep", "Trance", "Dryad Root", "Anchor", "Silence") and name in e.active_debuffs and e.active_debuffs[name] > 1500.0:
                    debuff_blocked = True

                is_dmg = s.get("category") in ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain") or bool(fxn & {"PhysicalDamage", "MagicalDamage", "HpDrain", "FatalBlow"})
                _tt_s = s.get("targetType")
                is_pet_skill = (_tt_s in ("PET", "SERVITOR"))
                is_friendly_self = (not is_pet_skill) and (not is_dmg) and (
                    (_tt_s == "SELF")
                    or ((not is_ctrl) and (not is_debuff) and (_tt_s in ("PARTY", "PARTY_CLAN", "ONE", "PARTY_MEMBER", "CLAN", "ALLY")))
                )

                if is_pet_skill:
                    # PET-скилл: только если питомец жив, дистанция/ЛОС до врага не проверяются, никогда не кастуется на себя
                    allowed = u.pet_hp > 0
                    _base_b = name[9:] if name.startswith("Servitor ") else name
                    _p_obj = getattr(u, "pet", None)
                    _p_ab = getattr(_p_obj, "active_buffs", {}) if _p_obj is not None else {}
                    if buff_blocked or name in _p_ab or _base_b in _p_ab or _base_b in u.active_buffs:
                        allowed = False
                elif is_friendly_self:
                    # СеLF-таргетинг (хилы, клинсы, баффы, песни, танцы): на себя, без dist/los до врага
                    allowed = True
                    if s.get("name") in LIMIT_NAMES:
                        allowed = u.hp <= u.max_hp * 0.30
                    if allowed and name in ("Frenzy", "Guts") and (any(k in u.active_buffs for k in ("Frenzy", "Guts")) or getattr(u, "frenzy", 0) > 100):
                        allowed = False
                    if allowed:
                        flag_attr = None
                        for key, attr in BUFF_FLAG_MAP.items():
                            if key in name:
                                flag_attr = attr
                                break
                        if flag_attr is None:
                            if "UD" in fxn:
                                flag_attr = "ud"
                            if "TransferPain" in fxn or name == "Transfer Pain":
                                flag_attr = "tp"
                        if flag_attr and getattr(u, flag_attr, 0) > 100:
                            allowed = False
                    if buff_blocked:
                        allowed = False
                    # abnormalType: запрет перебаффа, если тот же abnormalType (или имя) висит > 15000 мс
                    ab_type = s.get("abnormalType", "")
                    if allowed and ab_type:
                        for old_name, old_rem in u.active_buffs.items():
                            if old_rem <= 10000.0:
                                continue
                            old_s = None
                            for cand in (u.skills or []):
                                if cand.get("name") == old_name and (cand.get("abnormalType", "") or "") == ab_type:
                                    old_s = cand
                                    break
                            if old_s is None:
                                for cand in OLY_BUFF_POOL.values():
                                    if cand.get("name") == old_name and (cand.get("abnormalType", "") or "") == ab_type:
                                        old_s = cand
                                        break
                            if old_s is not None or old_name == name:
                                allowed = False
                                break
                    # хил при HP >= 92% — запрет (кроме Balance Life) при таргете на себя
                    if is_heal and name != "Balance Life" and u.target != "PET" and u.hp >= u.max_hp * 0.92:
                        allowed = False
                    if _tt_s in ("ONE", "PARTY_MEMBER"):
                        if u.target not in ("SELF", "PET") or (u.target == "PET" and u.pet_hp <= 0):
                            allowed = False
                        elif u.target == "PET" and is_heal and u.pet_hp >= u.pet_max_hp * 0.92:
                            allowed = False
                else:
                    # Вражеские удары, дебаффы, контроль: дистанция и видимость до врага
                    rng = s.get("range")
                    if rng is None:
                        if _tt_s == "AURA":
                            rng = 150.0
                        elif _tt_s == "ONE":
                            rng = 600.0 if s.get("isMagic") else 150.0
                    allowed = (rng is not None and u.dist(e) <= rng and u.los(e))
                    if _tt_s in ("ONE", "PARTY_MEMBER") and u.target != "ENEMY":
                        allowed = False
                    if buff_blocked or debuff_blocked:
                        allowed = False
                m[10 + i] = allowed
        return m

    def _hit(self, u, tgt, dmg):
        if dmg <= 0:
            return 0.0
        if dmg >= 800.0:
            tgt._last_big_hit_t = self.t * DT
        if "Mirage" in (getattr(tgt, "active_buffs", {}) or {}) and self.rng.random() < 0.80:
            if getattr(u, "target", None) == "ENEMY":
                u.target = None
            u.auto_attacking = False
            u.cast = None
        # --- блок щитом (calcShldUse): 0=провал, 1=обычный блок (-shield_def), 2=идеальный блок (1 ед. урона) ---
        shld = self._calc_shld_use(u, tgt)
        if shld == 2:
            dmg = 1.0
        elif shld == 1:
            dmg = max(0.0, dmg - float(getattr(tgt, "shield_def", 0.0)))
        if dmg <= 0:
            return 0.0
        if getattr(tgt, "sleep", 0.0) > 0:
            tgt.sleep = 0.0
            tgt.active_debuffs.pop("Sleep", None)
            tgt.active_debuffs.pop("Trance", None)
        if getattr(tgt, "stun", 0.0) > 0 and self.rng.random() < 0.35:
            tgt.stun = 0.0
            for _sk in [k for k in tgt.active_debuffs if "Stun" in k or "Shock" in k or "Bash" in k or "Slam" in k]:
                tgt.active_debuffs.pop(_sk, None)
        # --- прерывание каста цели (calcAtkBreak) ---
        if self._calc_atk_break(tgt, dmg):
            tgt.cast = None
        if tgt.tp > 0 and tgt.pet_hp > 0:
            absorb = dmg * 0.40
            tgt.pet_hp = max(0.0, tgt.pet_hp - absorb)
            if getattr(tgt, "pet", None) is not None:
                tgt.pet.hp = tgt.pet_hp
            if tgt.pet_hp <= 0.0:
                tgt.pet_corpse = True
                if tgt.target == "PET": tgt.target = None
            dmg -= absorb
        hp_dmg = 0.0
        cp_take = 0.0
        if tgt.cp > 0:
            cp_take = min(tgt.cp, dmg)
            tgt.cp -= cp_take
            dmg -= cp_take
        if dmg > 0:
            if getattr(tgt, "sleep", 0) > 0:
                tgt.sleep = 0.0
                for _sn in ("Sleep", "Trance"):
                    tgt.active_debuffs.pop(_sn, None)
            tgt.hp -= dmg
            hp_dmg = dmg
            if tgt.hp <= 0:
                tgt.alive = False
        # --- отражение урона в ближнем бою обратно атакующему (calcDamageReflected) ---
        self._calc_damage_reflected(u, tgt, dmg)
        return cp_take + hp_dmg  # урон по CP + урон по HP

    # ---------------------- перенесённые формулы из Formulas.java ----------------------

    def _stat_bonus(self, val):
        """Базовый бонус характеристики (аналог BaseStat.*.calcBonus)."""
        return 1.0 + 0.02 * (float(val) - 1.0)

    def _calc_crit(self, u, tgt, skill=None):
        """calcCrit(attacker, target, skill) — возврат True при крите."""
        if skill is not None:
            base_crit = float(skill.get("baseCritRate", 0) or 0)
            rate = base_crit * 10.0 * self._stat_bonus(getattr(u, "str", 1))
        else:
            rate = float(getattr(u, "crit_rate", 0.0))

        def_crit = float(getattr(tgt, "def_crit_rate", 0.0))
        def_crit_add = float(getattr(tgt, "def_crit_rate_add", 0.0))
        return (def_crit + rate + def_crit_add) > self.rng.random() * 1000.0

    def _calc_mcrit(self, m_rate):
        """calcMCrit(mRate) — возврат True при маг. крите."""
        return m_rate > self.rng.random() * 1000.0

    def _calc_atk_break(self, tgt, dmg):
        """calcAtkBreak(target, dmg) — True если каст цели прерван."""
        if tgt.cast is None:
            return False

        init = 0.0
        if tgt.cast is not None:  # ALT_GAME_CANCEL_CAST + цель кастует
            init = 15.0

        if init <= 0:
            return False

        init += math.sqrt(13.0 * dmg)
        init -= ((self._stat_bonus(getattr(tgt, "men", 1)) * 100.0) - 100.0)

        rate = init  # calcStat(ATTACK_CANCEL, ...) без внешних модификаторов
        rate = max(1.0, min(99.0, rate))
        return self.rng.random() * 100.0 < rate

    def _calc_damage_reflected(self, u, tgt, dmg, skill=None, crit=False):
        """calcDamageReflected(attacker, target, skill, crit) — отражение физ. урона в ближнем бою обратно атакующему u."""
        if skill is not None:
            is_magic = bool(skill.get("isMagic", False))
            cast_range = skill.get("castRange", 0)
            if is_magic or (cast_range is not None and cast_range > 40):
                return
        chance = float(getattr(tgt, "vengeance_skill_physical_damage", 0.0))
        if self.rng.random() * 100.0 >= chance:
            return
        counterdmg = ((float(getattr(tgt, "p_atk", 0.0)) * 10.0) * 70.0) / max(float(u.eff_p_def()) if hasattr(u, "eff_p_def") else float(getattr(u, "p_def", 1.0)), 1.0)
        counterdmg = max(0.0, counterdmg)
        if counterdmg > 0:
            self._hit(tgt, u, counterdmg)
            if crit:
                self._hit(tgt, u, counterdmg)

    def _calc_buff_debuff_reflection(self, tgt, skill):
        """calcBuffDebuffReflection(target, skill) — True если дебафф отражается обратно кастеру."""
        is_debuff = bool(skill.get("isDebuff", False)) or "Debuff" in (skill.get("name") or "")
        activate_rate = skill.get("activateRate", -1)
        if not is_debuff or activate_rate == -1:
            return False
        stat_name = "reflect_skill_magic" if bool(skill.get("isMagic", False)) else "reflect_skill_physic"
        reflect_chance = float(getattr(tgt, stat_name, 0.0))
        return reflect_chance > self.rng.random() * 100.0

    def _calc_cancel_success(self, info, cancel_magic_lvl, rate, skill):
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
        return self.rng.random() * 100.0 < chance

    def _calc_steal_effects(self, tgt, amount):
        """calcStealEffects(target, amount) — список похищаемых баффов (в обратном порядке)."""
        canceled = []
        buffs = list(tgt.active_buffs.keys()) if getattr(tgt, "active_buffs", None) else []
        buffs += list(getattr(tgt, "drafted_buffs", []))
        for i in range(len(buffs) - 1, -1, -1):
            if len(canceled) >= amount:
                break
            canceled.append(buffs[i])
        return canceled

    def _calc_cancel_effects(self, u, tgt, s, slot, rate, max_):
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
                if not self._calc_cancel_success(info or {}, cancel_magic_lvl, int(final_rate), s):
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
                if self.rng.random() * 100.0 <= rate:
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

    def _calc_skill_mastery(self, u, s):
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
            chance = self._stat_bonus(int(getattr(u, "str", 1)))
        elif val == 4:
            chance = self._stat_bonus(int(getattr(u, "int", 1)))
        chance *= float(getattr(u, "skill_critical_probability", 1.0))
        return self.rng.random() * 100.0 < chance

    def _calc_hit_miss(self, u, tgt):
        """calcHitMiss(attacker, target) — True если автоатака промахивается."""
        chance = (80 + 2 * (float(getattr(u, "accuracy", 0)) - float(getattr(tgt, "evasion", 0)))) * 10
        chance = max(chance, 200)
        chance = min(chance, 980)
        return chance < self.rng.random() * 1000.0

    def _skill_val(self, s, key, default=0.0):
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

    def _calc_blow_success(self, u, tgt, s):
        """calcBlowSuccess(attacker, target, skill) — шанс попадания блоу-скилла."""
        dex_mod = self._stat_bonus(getattr(u, "dex", 1))
        blow_chance = self._skill_val(s, "blowChance", 40.0)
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
        return self.rng.random() * 100.0 < rate

    def _calc_phys_skill_evasion(self, u, tgt, s):
        if s.get("isMagic", False):
            return False
        _tb = getattr(tgt, "active_buffs", {}) or {}
        if "Dodge" in _tb:
            return True
        if "Ultimate Evasion" in _tb and self.rng.random() < 0.40:
            return True
        p_skill_evasion = float(getattr(tgt, "pSkillEvas", 0.0) or 0.0)
        if p_skill_evasion <= 0.0:
            return False
        return self.rng.random() * 100.0 < p_skill_evasion

    def _calc_magic_success(self, u, tgt, s):
        m_atk = max(float(getattr(u, "m_atk", 1.0)), 1.0)
        m_def = max(float(tgt.eff_m_def()), 1.0)
        lvl_diff = float(getattr(u, "level", 76)) - float(getattr(tgt, "level", 76))
        ratio = (math.sqrt(m_atk * 4.0) / m_def) * 11.0
        chance = min(0.99, max(0.05, 0.90 + 0.03 * lvl_diff + 0.05 * (ratio - 1.0)))
        return self.rng.random() < chance

    def _calc_effect_success(self, u, tgt, s):
        """calcEffectSuccess + calcLvlBonusMod — шанс прохождения дебаффа."""
        activate_rate = self._skill_val(s, "activateRate", 0.0)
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
        magic_level = self._skill_val(s, "magicLevel", -1.0)
        if magic_level <= -1.0:
            magic_level = float(getattr(tgt, "level", 76)) + 3.0
        attacker_lvl = magic_level if magic_level > 0 else float(getattr(u, "level", 76))
        lvl_mod = 1.0 + ((attacker_lvl - float(getattr(tgt, "level", 76))) / 100.0)
        skill_lvl_bonus_rate_mod = 1.0 + (self._skill_val(s, "lvlBonusRate", 0.0) / 100.0)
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
                      self._skill_val(s, "lvlBonusRate", 0.0)) + activate_rate) + 30.0) - target_base_stat
        element_mod = 1.0   # calcAttributeBonus — без атрибутов в арене
        trait_mod = 1.0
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
        min_chance = self._skill_val(s, "minChance", 0.0)
        max_chance = self._skill_val(s, "maxChance", 100.0)
        if trait_mod > 0:
            final_rate = max(min_chance, min(rate, max_chance))
        else:
            final_rate = 0.0
        return self.rng.random() * 100.0 < final_rate

    def _calc_shld_use(self, u, tgt, skill=None):
        """calcShldUse(attacker, target, skill) — 0/1/2."""
        if skill is not None and skill.get("ignoreShield", False):
            return 0

        if not getattr(tgt, "has_shield", False):
            return 0

        shld_rate = float(getattr(tgt, "shield_rate", 0.0)) * self._stat_bonus(getattr(tgt, "dex", 1))
        if shld_rate <= 1e-6:
            return 0

        degreeside = int(float(getattr(tgt, "shield_defence_angle", 0.0))) + 120
        if degreeside < 360:
            ang = abs((math.atan2(tgt.y - u.y, tgt.x - u.x) - tgt.facing + math.pi) % (2 * math.pi) - math.pi)
            if ang > math.radians(degreeside / 2):
                return 0

        if getattr(u, "auto_range", 200.0) > 300.0:  # лук (dальний бой)
            shld_rate *= 1.3

        if (shld_rate > 0) and ((100 - 0) < self.rng.random() * 100):  # ALT_PERFECT_SHLD_BLOCK = 0
            return 2
        elif shld_rate > self.rng.random() * 100:
            return 1
        return 0

    def _apply(self, u, s, tgt):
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
            if not (_is_ctrl or _is_dmg):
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
            hp_dmg += self._hit(u, tgt, 70.0 * u.p_atk / max(tgt.eff_p_def(), 1.0))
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
                        cur = getattr(u, stat, 0.0)
                        setattr(u, stat, cur - val)
                    elif op == "mul":
                        cur = getattr(u, stat, 1.0)
                        setattr(u, stat, cur / val if val != 0 else cur)
            else:
                # включить тоггл и применить стат-модификаторы из эффектов
                u.active_toggles.add(name)
                mods = []
                for fx in (s.get("effects") or []):
                    if not isinstance(fx, dict):
                        continue
                    stat = fx.get("stat"); op = fx.get("op"); val = float(fx.get("value", 0.0) or 0.0)
                    if not stat or not op or val == 0:
                        continue
                    stat = _STAT_ALIAS.get(stat, stat)
                    if op == "add":
                        cur = getattr(u, stat, 0.0)
                        setattr(u, stat, cur + val)
                    elif op == "mul":
                        cur = getattr(u, stat, 1.0)
                        setattr(u, stat, cur * val)
                    mods.append((stat, op, val))
                u.toggle_mods[name] = mods
            u.toggle_cd[name] = 60000.0
            if self.t * DT < PREP_MS:
                u.step_bonus += 0.12
            return 0.0

        # --- Mana Burn / Mana Dam: сжигает ману цели, наносит 0 HP-урона, кастеру микро-награда ---
        if "ManaBurn" in fx_names or "ManaDam" in fx_names or "Mana Burn" in name or "Mana Storm" in name:
            if tgt.active_buffs.get("Magical Mirror", 0) > 0 and self.rng.random() < 0.30:
                return 0.0
            if not self._calc_magic_success(u, tgt, s):
                return 0.0
            power = _resolve_power(s.get("power")) or 100.0
            m_atk = float(u.m_atk) * 4.0
            m_def = max(float(tgt.eff_m_def()), 1.0)
            burned = (float(tgt.max_mp) / 97.0) * power * math.sqrt(max(m_atk, 1.0)) / m_def
            m_rate = float(getattr(u, "mcrit_rate", 0.0))
            if self._calc_mcrit(m_rate):
                burned *= 2.0
            burned = min(float(tgt.mp), burned)
            if burned > 0.0:
                tgt.mp = max(0.0, float(tgt.mp) - burned)
                u.healed += 0.3 * burned / max(float(tgt.max_mp), 1.0)
            return 0.0
        power = _resolve_power(s.get("power"))
        if s.get("category") in ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain") and power <= 0:
            power = max(power, 50.0 + u.level * 0.5)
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
            if self.t * DT < PREP_MS:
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
            if heal and heal > 0:
                if s.get("category") == "HealPercent" or "HealPercent" in fx_names or "RestoreHp" in fx_names:
                    heal = u.pet_max_hp * (heal / 100.0)
                u.pet_hp = min(getattr(u, "pet_max_hp", 3500.0), u.pet_hp + heal)
                u.healed += heal
        elif "Heal" in fx_names or "HealPercent" in fx_names or "RestoreHp" in fx_names or s.get("category") == "Heal":
            heal = _resolve_power(s.get("power"))
            if heal and heal > 0:
                if s.get("category") == "HealPercent" or "HealPercent" in fx_names or "RestoreHp" in fx_names:
                    heal = u.max_hp * (heal / 100.0)
                else:
                    heal += math.sqrt(max(float(u.m_atk), 1.0) * 4.0)
            u.hp = min(u.max_hp, u.hp + heal)
            u.healed += heal
            if heal > 0:
                u.last_heals.append(f"{name} (+{int(heal)})")
                u.last_heals = u.last_heals[-4:]
        if s.get("category") == "Blow":
            if not self._calc_blow_success(u, tgt, s):
                pass  # блоу промахнулся (calcBlowSuccess)
            else:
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
                dmg = (base_mod * crit_mod * crit_mod_pos * crit_vuln_mod * proximity * pvp_bonus)
                dmg *= getattr(u, "weapon_trait_mod", 1.0)
                dmg *= getattr(u, "general_trait_mod", 1.0)
                dmg *= getattr(u, "attribute_mod", 1.0)
                dmg *= getattr(u, "weapon_mod", 1.0)
                _blow_crit_rate = min(80.0, max(10.0, (getattr(u, "dex", 30.0) - 20.0) * 1.5))
                if self.rng.random() * 100.0 < _blow_crit_rate:
                    dmg *= 2.0
                _tb_blow = getattr(tgt, "active_buffs", {}) or {}
                if "Dodge" in _tb_blow or ("Ultimate Evasion" in _tb_blow and self.rng.random() < 0.40):
                    pass
                elif name == "Backstab":
                    _saved_cp = tgt.cp
                    tgt.cp = 0.0
                    hp_dmg += self._hit(u, tgt, dmg)
                    tgt.cp = _saved_cp
                else:
                    hp_dmg += self._hit(u, tgt, dmg)
                if "Counterattack" in (getattr(tgt, "active_buffs", {}) or {}) and (s.get("range") or 40) <= 150:
                    self._hit(tgt, u, dmg)
        else:
            atk_boost = 1.30 if (u.zealot > 0 or u.frenzy > 0 or u.angelic > 0) else 1.0
            charge_mult = 1.0
            if name in CHARGE_STRIKE_SKILLS and u.charges > 0:
                spent = min(2, u.charges)
                u.charges = max(0, u.charges - spent)
                charge_mult = 1.0 + 0.15 * spent
            atk_boost *= charge_mult
            if "MagicalDamage" in fx_names or "HpDrain" in fx_names:
                if tgt.active_buffs.get("Magical Mirror", 0) > 0 and self.rng.random() < 0.30:
                    pass  # Magical Mirror: отражение/блокировка магии со шансом 30%, не 100%
                elif not self._calc_magic_success(u, tgt, s):
                    pass  # маг. фейл (calcMagicSuccess) — урон не наносится
                else:
                    mult = (1.0 + 1.2 * (1.0 - u.hp / u.max_hp)) if name == "Curse Death Link" else 1.0
                    m_atk = u.m_atk
                    m_def = tgt.eff_m_def()
                    bss = bool(s.get("bss"))
                    m_atk *= 4.0
                    dmg = (91.0 * math.sqrt(m_atk) / m_def) * power * mult * atk_boost
                    m_rate = float(getattr(u, "mcrit_rate", 0.0))
                    mcrit = self._calc_mcrit(m_rate)
                    if mcrit:
                        dmg *= 2.5 if (getattr(u, "is_player", False) and getattr(tgt, "is_player", False)) else 3.0
                        dmg *= getattr(u, "crit_dmg_mult", 1.0)
                    hp_dmg += self._hit(u, tgt, dmg)
                    if "HpDrain" in fx_names: u.hp = min(u.max_hp, u.hp + dmg * 0.60)
            if "PhysicalDamage" in fx_names or "FatalBlow" in fx_names:
                if name in ("Sonic Rage", "Raging Force"):
                    pass  # обычный урон с руки уже наложен выше
                elif self._calc_phys_skill_evasion(u, tgt, s):
                    pass  # уворот от физ. скилла (calcPhysicalSkillEvasion)
                else:
                    p_atk = u.p_atk
                    ss_boost = 2.0 if bool(s.get("ss")) else 1.0
                    dmg = (76.0 * ((p_atk * 2.0) + power) * atk_boost) / tgt.eff_p_def()
                    crit = bool(s.get("crit")) and self._calc_crit(u, tgt, s)
                    if crit:
                        dmg *= 2.0
                    hp_dmg += self._hit(u, tgt, dmg)
                    if "Counterattack" in (getattr(tgt, "active_buffs", {}) or {}) and not s.get("isMagic", False) and (s.get("range") or 40) <= 150:
                        self._hit(tgt, u, dmg)
        if "Gloom" in fx_names or "Surrender" in fx_names: tgt.gloom = 15000.0
        # срыв каста цели: Bluff / Switch / Trick (шанс 0.65)
        if ("Bluff" in fx_names or "Switch" in fx_names or "Trick" in fx_names or "TargetCancel" in fx_names):
            _is_script_u = (u is getattr(self, "enemy", None) and not getattr(self, "use_self_play", False))
            if _is_script_u or "Bluff" in fx_names or self.rng.random() < 0.70:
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
            if self._calc_effect_success(u, tgt, eff_s):
                resist = min(0.95, max(0.0, tgt.mentalRes / 100.0))
                if self.rng.random() >= resist:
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
        _db_abn = float(s.get("abnormalTime") or 0) * 1000.0
        for eff, attr, def_dur in (("Stun", "stun", 9000.0), ("Sleep", "sleep", 15000.0), ("Trance", "sleep", 15000.0), ("Root", "root", 15000.0), ("Silence", "silence", 15000.0),
                               ("Mute", "silence", 15000.0), ("PhysicalMute", "phys_silence", 15000.0),
                               ("Fear", "fear", 10000.0), ("Anchor", "anchor", 15000.0), ("Slow", "slow", 15000.0)):
            dur = _db_abn if _db_abn > 0 else def_dur
            if eff in fx_names and not ud_blocked:
                eff_s = dict(s)
                default_rate = 80 if name == "Trance" else (60 if name == "Song of Silence" else 30)
                eff_s["activateRate"] = eff_s.get("activateRate") or default_rate
                if not self._calc_effect_success(u, tgt, eff_s):
                    continue
                if eff in ("Root", "Fear", "Silence", "Mute", "PhysicalMute", "Sleep", "Trance"):
                    resist = min(0.95, max(0.0, tgt.mentalRes / 100.0))
                    if self.rng.random() < resist:
                        continue  # mentalRes блокирует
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
        if "Cancel" in fx_names or "Steal Divinity" in fx_names or "Warrior Bane" in fx_names or "Mage Bane" in fx_names:
            cancel_rate = int(s.get("activateRate", 30) or 30)
            canceled = self._calc_cancel_effects(u, tgt, s, "buff", cancel_rate, 3)
            for name in canceled:
                tgt.active_buffs.pop(name, None) if isinstance(tgt.active_buffs, dict) else None
                tgt.drafted_buffs = [b for b in getattr(tgt, "drafted_buffs", []) if b != name]
        # --- единый механизм баффов: навешиваем бафф на кастера u (или цель tgt для SELF) ---
        is_damage_cat = s.get("category") in ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain")
        is_ctrl = bool(fx_names & {"Stun","Sleep","Root","Fear","Paralyze","Confuse","Mute","PhysicalMute","Anchor","Silence","Slow","Gloom","Cancel","Dispel","Unsummon","Debuff"})
        is_heal = bool(fx_names & {"Heal","HealPercent","RestoreHp"}) or "Heal" in name
        is_song_dance = s.get("targetType") == "PARTY" or "Song of " in name or "Dance of " in name
        is_buff = (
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
            # abnormalType: запрет стака однотипных баффов/тотемов — снять старый бафф с таким же abnormalType
            ab_type = s.get("abnormalType", "")
            if ab_type:
                for old_name in list(buff_owner.active_buffs.keys()):
                    old_s = None
                    # ищем старый бафф по abnormalType в скиллах кастера или в пуле
                    for cand in (buff_owner.skills or []):
                        if cand.get("name") == old_name and (cand.get("abnormalType", "") or "") == ab_type:
                            old_s = cand
                            break
                    if old_s is None:
                        for cand in OLY_BUFF_POOL.values():
                            if cand.get("name") == old_name and (cand.get("abnormalType", "") or "") == ab_type:
                                old_s = cand
                                break
                    if old_s is not None:
                        if int(old_s.get("level") or 0) > int(s.get("level") or 0) and old_name != bname:
                            bname = ""; break
                        # снять старый бафф и откатить его стат-модификаторы
                        buff_owner.active_buffs.pop(old_name, None)
                        buff_owner.drafted_buffs = [b for b in getattr(buff_owner, "drafted_buffs", []) if b != old_name]
                        for stat, op, val in buff_owner.active_buff_mods.pop(old_name, []):
                            if op == "add":
                                cur = getattr(buff_owner, stat, 0.0)
                                setattr(buff_owner, stat, cur - val)
                            elif op == "mul":
                                cur = getattr(buff_owner, stat, 1.0)
                                setattr(buff_owner, stat, cur / val if val != 0 else cur)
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
                for fx in (s.get("effects") or []):
                    if not isinstance(fx, dict):
                        continue
                    stat = fx.get("stat"); op = fx.get("op"); val = float(fx.get("value", 0.0) or 0.0)
                    if not stat:
                        # вложенные форматы: {"add": {"stat": ..., "value": ...}} / {"mul": {"stat": ..., "value": ...}}
                        for _nested_op, _nested_key in (("add", "add"), ("mul", "mul")):
                            _nested = fx.get(_nested_key)
                            if isinstance(_nested, dict):
                                stat = _nested.get("stat")
                                _v = _nested.get("value", 0.0)
                                if isinstance(_v, (list, tuple)) and _v: _v = _v[-1]
                                if not isinstance(_v, (int, float, str)): continue
                                val = float(_v or 0.0)
                                op = _nested_op
                                break
                    if not stat or not op or val == 0:
                        continue
                    if op == "add":
                        cur = getattr(buff_owner, stat, 0.0)
                        setattr(buff_owner, stat, cur + val)
                    elif op == "mul":
                        cur = getattr(buff_owner, stat, 1.0)
                        setattr(buff_owner, stat, cur * val)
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
        if self.t * DT < PREP_MS and is_buff and not ("Summon" in fx_names or "Cubic" in name):
            u.step_bonus += 0.12
        return hp_dmg

    def _npc_pos(self, u):
        return NPC_POS_AGENT if u is self.agent else NPC_POS_ENEMY

    def _dist_npc(self, u):
        nx, ny = self._npc_pos(u)
        return math.hypot(u.x - nx, u.y - ny)

    def _step_unit(self, u, act, e):
        if getattr(u, 'taunt', 0.0) > 0: u.taunt = max(0.0, u.taunt - DT)
        if getattr(u, 'stun', 0.0) > 0 or getattr(u, 'sleep', 0.0) > 0 or getattr(u, 'fear', 0.0) > 0 or getattr(u, 'anchor', 0.0) > 0:
            u.cast = None
        # --- таймер регенерации HP/MP/CP (HP_REGENERATE_PERIOD = 3000 мс) ---
        u.regen_timer += DT
        u._moving = 1 <= act <= 8 and u.root <= 0 and getattr(u, "atk_cd", 0.0) <= 0
        if u.regen_timer >= HP_REGENERATE_PERIOD:
            u.regen_timer -= HP_REGENERATE_PERIOD
            hp_r = self._calc_regen(u, "hp")
            mp_r = self._calc_regen(u, "mp")
            cp_r = self._calc_regen(u, "cp")
            u.hp = min(u.max_hp, u.hp + hp_r)
            u.mp = min(u.max_mp, u.mp + mp_r)
            u.cp = min(u.max_cp, u.cp + cp_r)
        if u.cast:
            i, end = u.cast
            s = u.skills[i]
            _fxn = {fx.get("name") for fx in (s.get("effects") or []) if isinstance(fx, dict)}
            _is_ctrl = bool(_fxn & {"Stun","Sleep","Root","Fear","Paralyze","Confuse","Mute","PhysicalMute","Anchor","Silence","Slow","Gloom","Cancel","Dispel","Unsummon","Debuff","Bluff","TargetCancel","RandomizeHate","DeleteHateOfMe"})
            _is_dmg = s.get("category") in ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain") or bool(_fxn & {"PhysicalDamage", "MagicalDamage", "HpDrain", "FatalBlow"})
            _tt_c = s.get("targetType")
            _self_cast = (_tt_c in ("SELF", "PARTY", "ONE", "PARTY_MEMBER", "CLAN", "ALLY")) and not (_is_ctrl or _is_dmg)
            _bad_tgt = (_tt_c in ("ONE", "PARTY_MEMBER") and ((_self_cast and u.target not in ("SELF", "PET")) or (u.target == "PET" and u.pet_hp <= 0) or (not _self_cast and u.target != "ENEMY")))
            if _bad_tgt or (not _self_cast and not u.los(e)):
                u.cast = None  # срыв каста за колонной или потеря цели
                u.cd[i] = max(float(u.cd[i] or 0.0), 1500.0)
            elif self.t * DT >= end:
                tgt = u if _self_cast else e
                _eff_d = math.hypot(getattr(tgt, "pet_x", tgt.x) - u.x, getattr(tgt, "pet_y", tgt.y) - u.y) if s.get("targetType") == "ENEMY_SUMMON" else u.dist(tgt)
                _raw_rng = float(s.get("range") or float("inf"))
                _fin_rng = 95.0 if (0 < _raw_rng <= 60.0) else _raw_rng
                if _self_cast or (_eff_d <= _fin_rng and u.los(tgt)):
                    if tgt.mirage > 0 and self.rng.random() < 0.40:
                        pass  # Mirage: шанс сбить каст атакующего
                    else:
                        u.cast = None
                        u.cd[i] = 0.0 if s.get("operateType") == "T" else s.get("reuse_ms") or 0.0  # КД перед _apply() (у toggl нет навыкового КД)
                        if (s.get("name") or "") == "Stealth" and tgt is u:
                            _opp = self.enemy if u is self.agent else self.agent
                            if getattr(_opp, "target", None) == "ENEMY":
                                _opp.target = None
                            _opp.auto_attacking = False
                        elif (_is_dmg or _is_ctrl) and (s.get("name") or "") not in ("Dash", "Mirage", "Dodge", "Counterattack", "Ultimate Evasion") and "Stealth" in getattr(u, "active_buffs", {}):
                            u.active_buffs.pop("Stealth", None)
                            for st_n, op_n, val_n in u.active_buff_mods.pop("Stealth", []):
                                if op_n == "add":
                                    setattr(u, st_n, getattr(u, st_n, 0.0) - val_n)
                                elif op_n == "mul" and val_n != 0:
                                    setattr(u, st_n, getattr(u, st_n, 1.0) / val_n)
                        hp_dmg = self._apply(u, s, tgt)
                        u.damage_dealt += hp_dmg
                        # --- мгновенный откат скилла (calcSkillMastery) ---
                        if s.get("operateType") != "T" and self._calc_skill_mastery(u, s):
                            u.cd[i] = 0.0
                        u.skills_used += 1
                        if s.get("category") in ("PhysicalDamage", "Blow") and not s.get("isMagic", True):
                            u.auto_attacking = True  # после физ. скила продолжаем бить с руки (F1 зажата)
                u.cast = None  # гарантированный сброс каста
                if s.get("operateType") != "T" and u.cd[i] <= 0:
                    u.cd[i] = s.get("reuse_ms") or 0.0  # КД если цель недостижима / мирж блокировал (у toggl нет навыкового КД)
        elif u.stun <= 0 and getattr(u, "sleep", 0.0) <= 0 and getattr(u, "anchor", 0.0) <= 0 and getattr(u, "paralyze", 0.0) <= 0:
            if 1 <= act <= 8 and u.root <= 0 and u.ud <= 0 and getattr(u, "atk_cd", 0.0) <= 0:
                vx, vy = DIRS[act]
                u.facing = math.atan2(vy, vx)
                dx, dy = e.x - u.x, e.y - u.y
                d = math.hypot(dx, dy) or 1.0
                if vx * dx / d + vy * dy / d < -0.2:
                    u.auto_attacking = False  # отбегание/кайт прерывает зажатую F1
                u.x, u.y = move_vec(u.x, u.y, vx, vy, u.eff_speed() / 15.0, getattr(self, 'pillars', None))
            elif act == TARGET_ACTION_OFFSET + 0:
                u.target = "SELF"
            elif act == TARGET_ACTION_OFFSET + 1 and (u.pet_hp > 0 or getattr(e, "pet_hp", 0.0) > 0):
                u.target = "PET"
            elif act == TARGET_ACTION_OFFSET + 2 and self.t * DT >= PREP_MS:
                u.target = "ENEMY"
                if u.auto_range <= 80:
                    u.auto_attacking = True
            elif act == 9:
                u.auto_attacking = True  # зажата F1 — флаг защёлкивается независимо от дистанции/КД
                if not (DRAFT_MS <= self.t * DT < PREP_MS) and u.auto_cd <= 0 and u.dist(e) <= u.auto_range and u.los(e):
                    if "Stealth" in getattr(u, "active_buffs", {}):
                        u.active_buffs.pop("Stealth", None)
                        for st_n, op_n, val_n in u.active_buff_mods.pop("Stealth", []):
                            if op_n == "add":
                                setattr(u, st_n, getattr(u, st_n, 0.0) - val_n)
                            elif op_n == "mul" and val_n != 0:
                                setattr(u, st_n, getattr(u, st_n, 1.0) / val_n)
                    u.facing = math.atan2(e.y - u.y, e.x - u.x)
                    p_atk = u.p_atk
                    ss_boost = 2.0
                    dmg = (70.0 * (p_atk * ss_boost)) / e.eff_p_def()
                    if self._calc_hit_miss(u, e):
                        u.last_attacks.append("уворот")  # промах автоатакой (calcHitMiss)
                    else:
                        shld = self._calc_shld_use(u, e)
                        is_crit = self._calc_crit(u, e)  # calcCrit для автоатаки
                        if is_crit:
                            dmg *= 2.0
                        if shld == 2:
                            u.last_attacks.append("идеал. блок -1")
                        elif shld == 1:
                            u.last_attacks.append(f"блок -{int(dmg)}")
                        else:
                            u.last_attacks.append(f"крит {int(dmg)}!" if is_crit else f"{int(dmg)}")
                        hp_dmg = self._hit(u, e, dmg)
                        u.damage_dealt += hp_dmg
                    u.last_attacks = u.last_attacks[-4:]
                    u.auto_cd = (1017500.0 if u.auto_range >= 800 else 500000.0) / max(u.atk_spd, 1.0)
                    u.auto_cd_max = u.auto_cd
                    u.atk_cd = (u.auto_cd * 0.50) if u.auto_range >= 800 else min(250.0, u.auto_cd * 0.30)
            elif 10 <= act < 10 + len(u.skills) and self._ready(u, act - 10):
                s = u.skills[act - 10]; mp_cost = 10.0 if (s.get("name") == "Augment: Prominence" and u is getattr(self, "enemy", None) and not getattr(self, "use_self_play", False)) else float(s.get("mp") or 0); u.mp = max(0.0, u.mp - mp_cost); u.mp_spent += mp_cost
                u.facing = math.atan2(e.y - u.y, e.x - u.x)
                if s.get("operateType") == "T":
                    ticks = 0
                elif s.get("cast_ms") is None or s.get("cast_ms", 0) <= 0:
                    ticks = 1
                else:
                    ticks = max(1, round(s["cast_ms"] / 100.0))
                u.cast = (act - 10, self.t * DT + ticks * 100.0)
                if self.t * DT < PREP_MS:
                    u._prep_used.add(act - 10)
        if u.pet_hp > 0 and u.alive and u.pet_patk > 0 and self.t * DT >= PREP_MS:
            pd = math.hypot(e.x - u.pet_x, e.y - u.pet_y) or 1.0
            if pd > 45.0:
                u.pet_x, u.pet_y = move_vec(u.pet_x, u.pet_y, (e.x - u.pet_x)/pd, (e.y - u.pet_y)/pd, u.pet_spd / 15.0, getattr(self, 'pillars', None))
            elif u.pet_cd <= 0:
                e._pet_hit_t = self.t * DT
                dmg = 70.0 * u.pet_patk * 2.0 / e.eff_p_def()
                is_crit = self._calc_crit(u, e)
                if is_crit:
                    dmg *= 2.0
                if self._calc_hit_miss(u, e):
                    u.last_attacks.append("самон уворот")
                else:
                    shld = self._calc_shld_use(u, e)
                    if shld == 2:
                        u.last_attacks.append("самон идеал. блок -1")
                    elif shld == 1:
                        u.last_attacks.append(f"самон блок -{int(dmg)}")
                    else:
                        u.last_attacks.append(f"самон крит {int(dmg)}!" if is_crit else f"самон -{int(dmg)}")
                hp_dmg = self._hit(u, e, dmg)
                u.damage_dealt += hp_dmg
                u.last_attacks = u.last_attacks[-4:]
                u.pet_cd = u.pet_atk_cd if u.pet_atk_cd > 0 else 1200.0
        for j in range(len(u.cd)): u.cd[j] = max(0.0, (u.cd[j] or 0.0) - DT)
        for attr in ("auto_cd","atk_cd","stun","sleep","paralyze","root","silence","phys_silence","ud","gloom","slow","tp","pet_cd","fear","anchor","dash","ue","zealot","frenzy","angelic","mirage"):
            setattr(u, attr, max(0.0, getattr(u, attr, 0.0) - DT))
        # тик антиспам-паузы тогглов и списание маны за активные тогглы (~2.0 MP/тик на каждый)
        for name in list(u.toggle_cd.keys()):
            u.toggle_cd[name] = max(0.0, u.toggle_cd[name] - DT)
        if "Transfer Pain" in u.active_toggles:
            u.tp = 1000.0
        else:
            u.tp = 0.0
        if u.active_toggles:
            if u.mp / max(u.max_mp, 1.0) < 0.40:
                # маны мало — выключаем всех тогглы и откатываем их статы (как при u.mp <= 0.0)
                for name in list(u.active_toggles):
                    u.active_toggles.discard(name)
                    if name == "Transfer Pain": u.tp = 0.0
                    for stat, op, val in u.toggle_mods.pop(name, []):
                        if op == "add":
                            cur = getattr(u, stat, 0.0)
                            setattr(u, stat, cur - val)
                        elif op == "mul":
                            cur = getattr(u, stat, 1.0)
                            setattr(u, stat, cur / val if val != 0 else cur)
            else:
                for name in list(u.active_toggles):
                    s = next((sk for sk in u.skills if sk.get("name") == name), None)
                    mp_tick = max(0.05, float(s.get("mp") or 10.0) * 0.005)
                    u.mp = max(0.0, u.mp - mp_tick)
            if u.mp <= 0.0:
                # маны кончилась — автоматически выключаем все тогглы и откатываем их статы
                for name in list(u.active_toggles):
                    u.active_toggles.discard(name)
                    for stat, op, val in u.toggle_mods.pop(name, []):
                        if op == "add":
                            cur = getattr(u, stat, 0.0)
                            setattr(u, stat, cur - val)
                        elif op == "mul":
                            cur = getattr(u, stat, 1.0)
                            setattr(u, stat, cur / val if val != 0 else cur)
        # тик активных баффов (уменьшение времени и откат модов при спадании)
        for name in list(u.active_buffs.keys()):
            u.active_buffs[name] = max(0.0, u.active_buffs[name] - DT)
        for name in [n for n, r in u.active_buffs.items() if r <= 0]:
            for stat, op, val in u.active_buff_mods.pop(name, []):
                if op == "add":
                    cur = getattr(u, stat, 0.0)
                    setattr(u, stat, cur - val)
                elif op == "mul":
                    cur = getattr(u, stat, 1.0)
                    setattr(u, stat, cur / val if val != 0 else cur)
            u.active_buffs.pop(name, None)
        # тик активных дебаффов (уменьшение времени антиспам-таймера)
        for name in list(u.active_debuffs.keys()):
            u.active_debuffs[name] = max(0.0, u.active_debuffs[name] - DT)
        for name in [n for n, r in u.active_debuffs.items() if r <= 0]:
            u.active_debuffs.pop(name, None)
        self._tick_cubics(u, e)

    def _tick_cubics(self, u, e):
        if not u.alive:
            return
        if getattr(u, "active_dots", None):
            kept_dots = []
            for dot in u.active_dots:
                dot["rem_ms"] -= DT
                dot["tick_ms"] -= DT
                if dot["tick_ms"] <= 0.0:
                    dot["tick_ms"] += 3000.0
                    u.hp = max(0.0, u.hp - dot["dmg"])
                    if u.hp <= 0.0:
                        u.alive = False
                if dot["rem_ms"] > 0.0 and u.alive:
                    kept_dots.append(dot)
            u.active_dots = kept_dots
        if not getattr(u, "cubic_states", None):
            return
        for cname, st in list(u.cubic_states.items()):
            st["rem_ms"] -= DT
            if st["rem_ms"] <= 0.0 or st["max_count"] <= 0:
                u.cubic_states.pop(cname, None)
                u.active_cubics.discard(cname)
                continue
            st["timer_ms"] -= DT
            if st["timer_ms"] > 0.0:
                continue
            if self.t * DT < PREP_MS or not u.alive or not e.alive:
                st["timer_ms"] = 500.0
                continue
            cid = st["cid"]
            short_name = cname.replace("Mass Summon ", "").replace("Summon ", "")
            if cid == 3:
                if u.hp >= u.max_hp * 0.65:
                    st["timer_ms"] = 1000.0
                    continue
                st["timer_ms"] = st["delay_ms"]
                trig = (st["c1"] + st["c2"] + st["c3"]) * 0.65
                if self.rng.random() < trig:
                    st["max_count"] -= 1
                    heal = 350.0 + st["level"] * 75.0
                    u.hp = min(u.max_hp, u.hp + heal)
                    u.cubic_logs.append(f"{short_name}: +{int(heal)} HP")
                    u.cubic_logs = u.cubic_logs[-4:]
                continue
            if u.dist(e) > 900.0 or not u.los(e):
                st["timer_ms"] = 1000.0
                continue
            st["timer_ms"] = st["delay_ms"]
            if self.rng.random() >= st["chance"]:
                continue
            if cid == 1:
                st["max_count"] -= 1
                dmg = 91.0 * math.sqrt(st["power"]) * 108.0 / max(e.eff_m_def(), 1.0)
                hp_d = self._hit(u, e, dmg)
                u.damage_dealt += dmg
                u.cubic_logs.append(f"{short_name}: -{int(dmg)}")
            elif cid == 2:
                st["max_count"] -= 1
                dmg = 91.0 * math.sqrt(st["power"]) * 108.0 / max(e.eff_m_def(), 1.0)
                hp_d = self._hit(u, e, dmg)
                u.damage_dealt += dmg
                heal = dmg * 0.80
                u.hp = min(u.max_hp, u.hp + heal)
                u.cubic_logs.append(f"{short_name}: -{int(dmg)} / +{int(heal)} HP")
            elif cid == 4:
                if "Cubic Poison" not in e.active_debuffs:
                    st["max_count"] -= 1
                    e.active_debuffs["Cubic Poison"] = 30000.0
                    e.active_dots.append({"name": "Cubic Poison", "rem_ms": 30000.0, "tick_ms": 3000.0, "dmg": 120.0 + st["level"] * 15.0})
                    u.cubic_logs.append(f"{short_name}: Poison")
            elif cid == 5:
                opts = [
                    ("Cubic Hex", "p_def", 0.77, "-P.Def"),
                    ("Cubic Power Break", "p_atk", 0.77, "-P.Atk"),
                    ("Cubic Wind Shackle", "atk_spd", 0.80, "-Atk.Spd"),
                ]
                self.rng.shuffle(opts)
                for dname, stat, mult, label in opts:
                    if dname not in e.active_debuffs:
                        st["max_count"] -= 1
                        e.active_debuffs[dname] = 30000.0
                        e.active_buffs[dname] = 30000.0
                        setattr(e, stat, getattr(e, stat, 1.0) * mult)
                        e.active_buff_mods[dname] = [(stat, "mul", mult)]
                        u.cubic_logs.append(f"{short_name}: {label}")
                        break
            elif cid == 6:
                if "Cubic Root" not in e.active_debuffs and e.root <= 0:
                    st["max_count"] -= 1
                    e.root = 15000.0
                    e.active_debuffs["Cubic Root"] = 15000.0
                    u.cubic_logs.append(f"{short_name}: Root")
            elif cid == 7:
                if "Cubic Aqua DoT" not in e.active_debuffs:
                    st["max_count"] -= 1
                    e.active_debuffs["Cubic Aqua DoT"] = 30000.0
                    e.active_dots.append({"name": "Cubic Aqua DoT", "rem_ms": 30000.0, "tick_ms": 3000.0, "dmg": 110.0 + st["level"] * 12.0})
                    u.cubic_logs.append(f"{short_name}: Aqua DoT")
            elif cid == 8:
                if "Cubic Shock" not in e.active_debuffs and e.stun <= 0:
                    st["max_count"] -= 1
                    e.stun = 9000.0
                    e.cast = None
                    e.active_debuffs["Cubic Shock"] = 9000.0
                    u.cubic_logs.append(f"{short_name}: Stun")
            elif cid == 9:
                st["max_count"] -= 1
                roll = self.rng.random()
                if roll < 0.34:
                    e.target = "ENEMY"
                    u.cubic_logs.append(f"{short_name}: Aggro")
                elif roll < 0.67 and e.root <= 0:
                    e.root = 12000.0
                    e.active_debuffs["Cubic Hold"] = 12000.0
                    u.cubic_logs.append(f"{short_name}: Root")
                elif "Cubic Hex" not in e.active_debuffs:
                    e.active_debuffs["Cubic Hex"] = 20000.0
                    e.active_buffs["Cubic Hex"] = 20000.0
                    e.p_def *= 0.77
                    e.m_def *= 0.77
                    e.active_buff_mods["Cubic Hex"] = [("p_def", "mul", 0.77), ("m_def", "mul", 0.77)]
                    u.cubic_logs.append(f"{short_name}: -Def")
            u.cubic_logs = u.cubic_logs[-4:]

    def _draft_pick(self, u):
        is_script_bot = (u is self.enemy) and (not getattr(self, "use_self_play", False))
        if not is_script_bot:
            prio = ARCHETYPE_PRIO.get(u.archetype.split("_")[0], ARCHETYPE_PRIO["MAGE"])
            for b_idx in prio:
                if b_idx not in u.drafted_buffs:
                    return b_idx
            return None

        opp = self.agent if u is self.enemy else self.enemy
        ename = getattr(opp, "name", "")
        caster_set = {
            "Archmage", "Soultaker", "Mystic Muse", "Storm Screamer",
            "Cardinal", "Eva's Saint", "Shillien Saint", "Hierophant",
            "Dominator", "Doomcryer", "Arcana Lord", "Elemental Master", "Spectral Master",
        }
        is_caster_opp = ename in caster_set
        def_id = "1036" if is_caster_opp else "1040"
        uname = getattr(u, "name", "")

        if uname == "Cardinal":
            want = ["1085", "1059", "1048", "1078", def_id, "3153", "3141"]
        elif uname == "Eva's Saint":
            want = ["1085", "1059", "1036", "1048", "1045"]
        elif uname == "Shillien Saint":
            want = ["1085", "1036", "1045", "1048", "1040"]
        elif uname == "Hierophant":
            want = ["1059", "1085", "1036", "1045", "1040"]
        elif uname in ("Archmage", "Soultaker", "Mystic Muse", "Storm Screamer"):
            want = ["1085", "1059", "1204", "1045", def_id, "3153"]
        elif uname in ("Dominator", "Doomcryer", "Arcana Lord", "Elemental Master", "Spectral Master"):
            want = ["1085", "1059", "1204", "1036", "1040", "3141", "3153", "3140"]
        elif uname == "Spectral Dancer":
            want = ["1204", "1086", def_id, "1242", "1240", "3141", "3153", "3140"]
        elif uname == "Sword Muse":
            want = ["1204", "1086", def_id, "1242", "1085", "3141", "3153", "3140"]
        else:
            want = ["1242", "1086", "1204", "1068", def_id, "3141", "3153", "3140"]

        id_to_idx = {str(bid): idx for idx, bid in enumerate(BUFF_IDS)}
        for bid in want:
            b_idx = id_to_idx.get(bid)
            if b_idx is not None and b_idx not in u.drafted_buffs:
                return b_idx
        return None

    def _apply_buffs(self, u):
        old_hp, old_mp, old_cp = u.max_hp, u.max_mp, u.max_cp
        for b_idx in u.drafted_buffs:
            buff = OLY_BUFF_POOL[BUFF_IDS[b_idx]]
            bname = buff.get("name") or ""
            ab_type = buff.get("abnormalType", "") or ""
            if not ab_type:
                if bname == "Augment: Blessed Body":
                    ab_type = "MAX_HP_UP"
                elif bname == "Augment: Focus":
                    ab_type = "CRITICAL_PROB_UP"
                elif bname in ("Augment: Mental Shield", "SA: Mental Shield"):
                    ab_type = "DERANGEMENT_DOWN"
            # abnormalType: запрет стака — снять старый бафф драфта с таким же abnormalType
            if ab_type:
                for old_name in list(u.active_buffs.keys()):
                    old_s = None
                    for cand in (u.skills or []):
                        if cand.get("name") == old_name and (cand.get("abnormalType", "") or "") == ab_type:
                            old_s = cand
                            break
                    if old_s is None:
                        for cand in OLY_BUFF_POOL.values():
                            if cand.get("name") == old_name and (cand.get("abnormalType", "") or "") == ab_type:
                                old_s = cand
                                break
                    if old_s is not None:
                        if int(old_s.get("level") or 0) > int(buff.get("level") or 0) and old_name != bname:
                            bname = ""
                            break
                        u.active_buffs.pop(old_name, None)
                        u.drafted_buffs = [b for b in getattr(u, "drafted_buffs", []) if b != old_name]
                        for stat, op, val in u.active_buff_mods.pop(old_name, []):
                            if op == "add":
                                cur = getattr(u, stat, 0.0)
                                setattr(u, stat, cur - val)
                            elif op == "mul":
                                cur = getattr(u, stat, 1.0)
                                setattr(u, stat, cur / val if val != 0 else cur)
            if bname and bname not in u.active_buffs:
                u.active_buffs[bname] = float(buff.get("abnormalTime", 0) or 0) * 1000.0
                mods = []
                for eff in buff.get("effects", []):
                    stat = eff.get("stat"); op = eff.get("op"); val = float(eff.get("value", 0.0))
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
            spd = u.m_atk_spd if s.get("isMagic") else u.atk_spd
            base_spd = u.base_m_atk_spd if s.get("isMagic") else u.base_atk_spd
            if spd > 0 and base_spd > 0:
                r = base_spd / spd
                s["cast_ms"] = s["cast_ms"] * r
                s["reuse_ms"] = s["reuse_ms"] * r

    def _calc_regen(self, u, kind):
        """Реген HP/MP/CP за один период 3000 мс по формулам Formulas.java (calcHpRegen/calcMpRegen/calcCpRegen)."""
        lvl = u.level
        # Упрощённые бонусы уровня и статов (CON/MEN/WIT) как в L2 Interlude
        level_mod = 1.0 + max(0, lvl - 70) * 0.02
        stat_bonus = 1.0 + max(0, lvl - 70) * 0.03  # CON/MEN/WIT бонус к регену

        if kind == "hp":
            init = u.base_hp_regen * level_mod * stat_bonus  # CON бонус
        elif kind == "mp":
            init = u.base_mp_regen * level_mod * stat_bonus  # MEN бонус
        else:  # cp
            init = u.base_cp_regen * level_mod * stat_bonus  # CON бонус

        # Модификатор движения/состояния (аналог isSitting / isMoving / isRunning)
        if u.sitting:
            init *= 1.5  # сидение
        elif not u._moving:
            init *= 1.1  # стоянка на месте
        else:
            init *= 0.7  # бег

        # Relax бафф: ускоренная регенерация
        if u.active_buffs.get("Relax", 0) > 0:
            init *= 2.0

        return max(1.0, init)

    def _script_ai(self, u, e):
        from scripted_ai import choose_action
        return choose_action(self, u, e)

    def _raycast(self, u, n_rays=16, max_dist=250.0, step=20.0):
        out = []
        for k in range(n_rays):
            ang = k * 2.0 * math.pi / n_rays
            vx, vy = math.cos(ang), math.sin(ang)
            hit = 1.0
            d = step
            while d <= max_dist:
                px, py = u.x + vx * d, u.y + vy * d
                if abs(px) >= ARENA_W - u.rad or abs(py) >= ARENA_H - u.rad:
                    hit = d / max_dist
                    break
                blocked = False
                for cx, cy, cr in self.pillars:
                    if math.hypot(px - cx, py - cy) <= cr + u.rad:
                        blocked = True
                        break
                if blocked:
                    hit = d / max_dist
                    break
                d += step
            out.append(hit)
        return out

    def _random_pillars(self):
        return [(0.0, 0.0, 95.0)]

    def _get_obs(self, u=None, e=None):
        if u is None or e is None:
            u, e = self.agent, self.enemy
        if u is None or e is None:
            # среда ещё не сброшена — вернуть нулевой вектор правильной длины
            return np.zeros(self.observation_space.shape[0], dtype=np.float32)
        t_ms = self.t * DT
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
            ((NPC_POS_AGENT[0] - u.x) if u is self.agent else (NPC_POS_ENEMY[0] - u.x)) / R_A,
            ((NPC_POS_AGENT[1] - u.y) if u is self.agent else (NPC_POS_ENEMY[1] - u.y)) / R_A,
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
        base += self._raycast(u)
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

    def step(self, action):
        a, e = self.agent, self.enemy
        hp_dmg = 0.0
        e_hp_dmg = 0.0
        t_ms = self.t * DT
        # --- фаза подготовки у НПЦ: 0.0–30.0 сек, ворота закрыты ---
        if t_ms < PREP_MS:
            reward = 0.0
            prev_buffs = len(a.active_buffs) + len(a.active_cubics)
            prev_pet = (a.pet_hp > 0)
            act = int(action)
            # оба бойца полноценно шагают (_step_unit) с 0-й секунды: движение, скиллы, реген
            if a.alive:
                self._step_unit(a, act, e)
            e_act = self._script_ai(e, a) if not self.use_self_play else 0
            if e.alive:
                self._step_unit(e, e_act, a)
            if t_ms < 10000.0 and self.t >= self._next_draft_tick:
                # оба бойца берут баффы у своих НПЦ (авто-драфт, по 1 баффу каждые ~1.8 сек)
                any_drafted = False
                aug_ids = {"3141", "3140", "3153"}
                for u, is_agent in ((a, True), (e, False)):
                    npc_cnt = sum(1 for bi in u.drafted_buffs if str(BUFF_IDS[bi]) not in aug_ids)
                    if npc_cnt < NPC_BUFF_MAX or (not is_agent and len(u.drafted_buffs) < 8):
                        bidx = self._draft_pick(u)
                        if bidx is not None:
                            if str(BUFF_IDS[bidx]) in aug_ids or npc_cnt < NPC_BUFF_MAX:
                                u.drafted_buffs.append(bidx)
                                if is_agent:
                                    reward += NPC_BUFF_REWARD
                                self._apply_buffs(u)
                                any_drafted = True
                if any_drafted:
                    self._next_draft_tick += DRAFT_TICK_INTERVAL
            # авто-призыв саммона в подготовке, если питомец мёртв
            for u in (a, e):
                if u.alive and u.pet_hp <= 0.0:
                    for i, s in enumerate(u.skills[:MAX_SK]):
                        if s.get("category") == "Summon" and s.get("summon") and u.cd[i] <= 0 and u.mp >= (s.get("mp") or 0):
                            u.mp = max(0.0, u.mp - float(s.get("mp") or 0))
                            u.mp_spent += float(s.get("mp") or 0)
                            self._apply(u, s, u)
                            u.cd[i] = s.get("reuse_ms") or 0.0
                            break
            cur_buffs = len(a.active_buffs) + len(a.active_cubics)
            reward += 0.12 * max(0, cur_buffs - prev_buffs)
            if not prev_pet and a.pet_hp > 0:
                reward += 0.80
            self.t += 1
            if t_ms + DT >= PREP_MS:
                # ворота открываются — применяем все взятые у НПЦ баффы перед выходом на арену
                self._apply_buffs(a)
                self._apply_buffs(e)
            return self._get_obs(a, e), reward, False, False, {"winner": None}
        ha, he = a.hp, e.hp
        ca, ce = a.cp, e.cp
        prev_dist = a.dist(e)
        if self.use_self_play:
            e_act, _ = self.opp_model.predict(self._get_obs(e, a), action_masks=self.action_masks(e, a), deterministic=False)
        else:
            e_act = self._script_ai(e, a)
        prev_pet = (a.pet_hp > 0)
        prev_ctrl = sum(1 for v in (e.stun, getattr(e, "sleep", 0), e.root, e.silence, e.fear, e.anchor, getattr(e, "paralyze", 0)) if v > 0)
        if a.alive: self._step_unit(a, int(action), e)
        if e.alive: self._step_unit(e, int(e_act), a)
        if a.alive and e.alive:
            ddx, ddy = e.x - a.x, e.y - a.y
            dd = math.hypot(ddx, ddy)
            min_sep = 28.0
            if dd < min_sep:
                if dd < 1e-4:
                    nx_s, ny_s = 1.0, 0.0
                else:
                    nx_s, ny_s = ddx / dd, ddy / dd
                max_x, max_y = ARENA_W - 24.0, ARENA_H - 24.0
                a_wall = (abs(a.x) >= max_x - 3.0 or abs(a.y) >= max_y - 3.0)
                e_wall = (abs(e.x) >= max_x - 3.0 or abs(e.y) >= max_y - 3.0)
                if a_wall and getattr(a, '_moving', False):
                    tx_s, ty_s = -ny_s, nx_s
                    if tx_s * (-a.x) + ty_s * (-a.y) < 0:
                        tx_s, ty_s = -tx_s, -ty_s
                    a.x = max(-max_x, min(max_x, a.x + tx_s * 14.0))
                    a.y = max(-max_y, min(max_y, a.y + ty_s * 14.0))
                elif e_wall and getattr(e, '_moving', False):
                    tx_s, ty_s = -ny_s, nx_s
                    if tx_s * (-e.x) + ty_s * (-e.y) < 0:
                        tx_s, ty_s = -tx_s, -ty_s
                    e.x = max(-max_x, min(max_x, e.x + tx_s * 14.0))
                    e.y = max(-max_y, min(max_y, e.y + ty_s * 14.0))
                else:
                    push = 0.5 * (min_sep - dd)
                    a.x = max(-max_x, min(max_x, a.x - nx_s * push))
                    a.y = max(-max_y, min(max_y, a.y - ny_s * push))
                    e.x = max(-max_x, min(max_x, e.x + nx_s * push))
                    e.y = max(-max_y, min(max_y, e.y + ny_s * push))
        self.t += 1
        prep_phase = DRAFT_MS <= t_ms < PREP_MS
        # --- автоатака (зажатая F1) в конце тика для обоих бойцов ---
        for u, tgt in ((a, e), (e, a)):
            if not u.alive or not tgt.alive:
                continue
            if (u.auto_attacking and u.cast is None and not prep_phase
                    and u.stun <= 0 and getattr(u, "sleep", 0) <= 0
                    and u.fear <= 0 and u.anchor <= 0
                    and u.auto_cd <= 0
                    and u.dist(tgt) <= u.auto_range
                    and u.los(tgt)):
                u.facing = math.atan2(tgt.y - u.y, tgt.x - u.x)
                dmg = 70.0 * u.p_atk / tgt.eff_p_def()
                hp_dmg = 0.0
                if self._calc_hit_miss(u, tgt):
                    u.last_attacks.append("miss")
                else:
                    shld = self._calc_shld_use(u, tgt)
                    is_crit = self._calc_crit(u, tgt)
                    if is_crit:
                        dmg *= 2.0
                    if shld == 2:
                        u.last_attacks.append("perfect block -1")
                    elif shld == 1:
                        u.last_attacks.append(f"block -{int(dmg)}")
                    else:
                        u.last_attacks.append(f"crit {int(dmg)}!" if is_crit else f"{int(dmg)}")
                    hp_dmg = self._hit(u, tgt, dmg)
                    u.damage_dealt += hp_dmg
                u.last_attacks = u.last_attacks[-4:]
                if hp_dmg > 0 and self._first_blood is None:
                    self._first_blood = "agent" if u is a else "enemy"
                full_cd = (1017500.0 if u.auto_range >= 800 else 500000.0) / max(u.atk_spd, 100.0)
                u.auto_cd = full_cd
                u.auto_cd_max = full_cd
                u.atk_cd = (full_cd * 0.50) if u.auto_range >= 800 else min(250.0, full_cd * 0.30)
        dist = a.dist(e)
        dmg_a = (he - e.hp) + (ce - e.cp)
        dmg_e = (ha - a.hp) + (ca - a.cp)
        self._dmg_a_total += max(dmg_a, 0.0)
        self._dmg_e_total += max(dmg_e, 0.0)
        r = 0.0
        dmg_in = max(0.0, dmg_e)
        in_ratio = dmg_in / max(a.max_hp + a.max_cp, 1.0)
        if a.name in ("Cardinal", "Eva's Saint", "Shillien Saint", "Hierophant"):
            k_def = 1.8
        elif a.name in ("Archmage", "Soultaker", "Mystic Muse", "Storm Screamer", "Sagittarius", "Moonlight Sentinel", "Ghost Sentinel"):
            k_def = 1.5
        else:
            k_def = 1.0
        r -= k_def * in_ratio
        healed = max(0.0, a.hp - ha)
        k_heal = 1.2 if a.name in ("Cardinal", "Eva's Saint", "Shillien Saint", "Hierophant") else 0.6
        h_rew = min(k_heal * (healed / max(a.max_hp, 1.0)), max(0.0, 2.5 - self._heal_reward_total))
        self._heal_reward_total += h_rew
        r += h_rew
        if not prev_pet and a.pet_hp > 0:
            r += 0.30
        cur_ctrl = sum(1 for v in (e.stun, getattr(e, "sleep", 0), e.root, e.silence, e.fear, e.anchor, getattr(e, "paralyze", 0)) if v > 0)
        if cur_ctrl > prev_ctrl:
            r += 0.15 * (cur_ctrl - prev_ctrl)
        term = not a.alive or not e.alive
        trunc = self.t >= MAX_STEPS
        # урон по врагу: за 100% пула CP+HP ровно +1.0
        dmg_out = max(0.0, dmg_a)
        out_ratio = dmg_out / max(e.max_hp + e.max_cp, 1.0)
        r += 2.0 * out_ratio + 4.0 * (out_ratio ** 2)
        if a.auto_range <= 80 and dmg_out > 0 and dist <= 120:
            r += 0.03
        # стимул для милишников сжимать дистанцию до автоатаки; ренждеры держат дистанцию без штрафа
        if a.auto_range <= 80:
            if not a.los(e) or dist > a.auto_range:
                r += 0.025 * (prev_dist - dist) / 100.0
                # лёгкий штраф за стойбу на дистанции без сближения
                if dist > a.auto_range and dist >= prev_dist:
                    r -= 0.003
        else:
            if not a.los(e) or dist > a.best_atk_range():
                r += 0.012 * (prev_dist - dist) / 100.0
                if dist > a.best_atk_range() and dist >= prev_dist:
                    r -= 0.002
        # первый удар в бою: разово +0.5 тому, кто первым нанёс урон
        if dmg_a > 0 and self._first_blood is None:
            r += 0.5
            self._first_blood = "agent"
        elif dmg_e > 0 and self._first_blood is None:
            self._first_blood = "enemy"
        winner = None
        if not e.alive:
            # победа убийством
            r += 10.0
            winner = "agent"
        elif not a.alive:
            # проигрыш / смерть (урон уже учтён выше)
            r -= 10.0
            winner = "enemy"
        elif trunc:
            if self._dmg_a_total == 0 and self._dmg_e_total == 0:
                # ничья с 0 урона у обоих при таймауте
                r -= 12.0
                winner = "draw"
            elif self._dmg_a_total > self._dmg_e_total:
                # победа по урону при таймауте
                r += 4.0
                winner = "agent"
            elif self._dmg_e_total > self._dmg_a_total:
                r -= 4.0
                winner = "enemy"
            else:
                r -= 2.0
                winner = "draw"
        info = {"winner": winner,
                "last_attacks_a": a.last_attacks,
                "last_attacks_e": e.last_attacks,
                "last_heals_a": a.last_heals,
                "last_heals_e": e.last_heals,
                "active_toggles_a": list(a.active_toggles),
                "active_toggles_e": list(e.active_toggles),
                "active_debuffs_a": dict(a.active_debuffs),
                "active_debuffs_e": dict(e.active_debuffs)}
        if term or trunc:
            info["fight_summary"] = {
                "matchup": f"{a.name} vs {e.name}",
                "winner": winner,
                "duration_sec": self.t * DT / 1000.0,
                "dmg_a": self._dmg_a_total,
                "dmg_e": self._dmg_e_total,
                "mp_a": a.mp_spent,
                "mp_e": e.mp_spent,
                "heal_a": a.healed,
                "heal_e": e.healed,
                "skills_a": a.skills_used,
                "skills_e": e.skills_used,
            }
        return self._get_obs(a, e), float(r), bool(term), bool(trunc), info
