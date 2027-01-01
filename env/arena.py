import math, random, json, os
import torch
import numpy as np
import gymnasium as gym
from gymnasium import spaces
from sb3_contrib import MaskablePPO

from env.constants import *  # noqa: F401,F403


from env import formulas as _formulas
from env.formulas import _resolve_power
from env.unit import Unit
from env.geometry import move_vec, raycast, random_pillars
class OlympArenaEnv(gym.Env):
    def __init__(self, agent_class=None, enemy_class=None, seed=None, use_self_play=False):
        super().__init__()
        self.fixed_a, self.fixed_e = agent_class, enemy_class
        self.default_self_play = bool(use_self_play)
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
        opts = options or {}
        all_names = [c["name"] for c in OLY_CLASSES.values()]
        ac = opts.get("agent_class") or self.fixed_a or self.rng.choice(all_names)
        ec = opts.get("enemy_class") or self.fixed_e or self.rng.choice(all_names)
        # фиксированный спавн по краям круглой арены (дистанция 1000)
        self.agent = Unit(ac, SPAWN_POS_AGENT[0], SPAWN_POS_AGENT[1])   # (+500, 0)
        self.enemy = Unit(ec, SPAWN_POS_ENEMY[0], SPAWN_POS_ENEMY[1])   # (-500, 0)
        self.agent._prep_used = set(); self.enemy._prep_used = set()
        self.use_self_play = bool(opts.get("use_self_play", self.default_self_play))
        self.t = 0
        self._next_draft_tick = 0      # следующий тик, когда разрешён выбор баффа в драфте
        self._first_blood = None
        self._target_enemy_rewarded = False
        self._melee_engage_rewarded = False
        self._heal_reward_total = 0.0
        self._dmg_a_total = 0.0
        self._dmg_e_total = 0.0
        if self.rng.random() < 0.5:
            self.pillars = [(0.0, 0.0, 95.0)]
        else:
            self.pillars = self._random_pillars()
        # милишники начинают бой с зажатой автоатакой (F1), как в клиенте L2
        for u in (self.agent, self.enemy):
            if getattr(u, 'is_melee', u.auto_range <= 80):
                u.auto_attacking = True
        return self._get_obs(self.agent, self.enemy), {}

    def _ready(self, u, i):
        s = u.skills[i]
        _mp_req = 10.0 if (s.get("name") == "Augment: Prominence" and u is getattr(self, "enemy", None) and not getattr(self, "use_self_play", False)) else float(s.get("mp") or 0)
        _hp_req = float(s.get("hpConsume") or 0.0)
        if _hp_req > 0.0 and u.hp <= _hp_req: return False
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
                if is_rl_unit and name in ("Ultimate Defense", "Vengeance", "Touch of Life", "Celestial Shield", "Benediction", "Mirage", "Ultimate Evasion"):
                    allowed = False
                if is_damage_cat or is_ctrl or is_debuff or (name == "Curse Death Link" and u.hp > u.max_hp * 0.50):
                    allowed = False
                if target in ("ONE", "PARTY_MEMBER"):
                    if u.target not in ("SELF", "PET") or (u.target == "PET" and u.pet_hp <= 0):
                        allowed = False
                m[idx] = bool(allowed)
            # m[0]: ждать можно только когда все доступные скиллы подготовки прожены
            for _i, _s in enumerate(u.skills[:MAX_SK]):
                if _s.get("name") == "Transfer Pain" and (10 + _i) < n and m[10 + _i]:
                    m[:] = False
                    m[10 + _i] = True
                    return m
            if any(m[10:]):
                m[0] = False
            else:
                m[0] = True
            return m
        if u.stun <= 0 and u.root <= 0: m[1:9] = True
        if u.stun <= 0 and getattr(u, "sleep", 0.0) <= 0 and getattr(u, "fear", 0.0) <= 0 and getattr(u, "anchor", 0.0) <= 0 and getattr(u, "paralyze", 0.0) <= 0 and u.auto_cd <= 0 and u.target == "ENEMY" and u.dist(e) <= u.auto_range and u.los(e) and (getattr(u, 'is_melee', u.auto_range <= 80) or u.auto_range >= 800): m[9] = True
        if u.stun <= 0:
            taunted = getattr(u, "taunt", 0.0) > 0
            has_enemy_pet_skill = any(
                str(sk.get("name", "")) in ("Erase", "Betray") and u.cd[idx_s] <= 0
                for idx_s, sk in enumerate(u.skills[:MAX_SK])
            )
            has_cleansable = (
                getattr(u, "bleed", 0) > 0
                or getattr(u, "poison", 0) > 0
                or getattr(u, "anchor", 0) > 0
                or getattr(u, "paralyze", 0) > 0
                or any(k in dn for dn in getattr(u, "active_debuffs", {}) for k in ("Bleed", "Poison", "Anchor", "Paralyze"))
            )
            _heal_hp_lim = 0.45 if u.name == "Phoenix Knight" else (0.50 if u.name == "Soultaker" else 0.90)
            has_ready_self_heal = (u.hp < u.max_hp * _heal_hp_lim) and any(
                u.cd[idx_s] <= 0
                and u.mp >= float(sk.get("mp") or 0.0)
                and u.hp > float(sk.get("hpConsume") or 0.0)
                and (sk.get("category") == "Heal" or "Heal" in str(sk.get("name", "")) or str(sk.get("name", "")) in ("Touch of Life", "Holy Blessing", "Divine Heal"))
                and str(sk.get("name", "")) != "Servitor Heal"
                for idx_s, sk in enumerate(u.skills[:MAX_SK])
            )
            has_ready_cleanse = has_cleansable and any(
                u.cd[idx_s] <= 0
                and u.mp >= float(sk.get("mp") or 0.0)
                and str(sk.get("name", "")) in ("Cleanse", "Purify", "Vitalize", "Cure Poison", "Antidote", "Poison Recovery", "Bandage", "Cure Bleeding", "Remove Bleed", "Escape Shackle")
                for idx_s, sk in enumerate(u.skills[:MAX_SK])
            )
            need_self_now = has_ready_self_heal or has_ready_cleanse
            _tgt_cd_ok = ((self.t * DT) - getattr(u, "_last_tgt_switch_t", -99999.0)) >= 500.0
            m[TARGET_ACTION_OFFSET + 0] = _tgt_cd_ok and (not taunted) and need_self_now and (u.target != "SELF")
            m[TARGET_ACTION_OFFSET + 1] = _tgt_cd_ok and (not taunted) and ((u.pet_hp > 0 or (getattr(e, "pet_hp", 0.0) > 0 and has_enemy_pet_skill)) and u.target != "PET")
            m[TARGET_ACTION_OFFSET + 2] = _tgt_cd_ok and (u.target != "ENEMY")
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
                is_rl_unit = (u is self.agent) or getattr(self, "use_self_play", False)
                if is_rl_unit and (self.t * DT) >= PREP_MS and u.name == "Phoenix Knight":
                    if is_toggle or name in TOGGLE_NAMES or name in (
                        "Remedy", "Ultimate Defense", "Vengeance", "Aggression", "Aura of Hate",
                        "Deflect Arrow", "Aegis Stance", "Majesty", "Iron Will", "Physical Mirror",
                        "Holy Strike", "Drain Health", "Mass Shackling"
                    ):
                        m[10 + i] = False
                        continue
                    if name in ("Touch of Life", "Divine Heal", "Holy Blessing") and u.hp > u.max_hp * 0.45:
                        m[10 + i] = False
                        continue
                    if name == "Shield Stun" and getattr(e, "stun", 0.0) > 1500.0:
                        m[10 + i] = False
                        continue
                    if name == "Shackle":
                        _cur_ms = self.t * DT
                        if u.dist(e) <= 180.0 or (_cur_ms - getattr(u, "_last_shackle_try_t", -99999.0)) < 6000.0:
                            m[10 + i] = False
                            continue
                if is_rl_unit and (self.t * DT) >= PREP_MS and u.name == "Soultaker":
                    _necro_combat_pool = {
                        "Dark Vortex", "Death Spike", "Vampiric Claw", "Curse Death Link",
                        "Mass Warrior Bane", "Mass Mage Bane",
                        "Curse of Abyss", "Curse of Doom", "Silence", "Curse Fear", "Anchor",
                        "Curse Gloom", "Slow", "Curse: Weakness", "Curse: Poison",
                        "Servitor Heal", "Battle Heal", "Corpse Burst", "Corpse Life Drain",
                        "Summon Mew the Cat", "Body To Mind", "Transfer Pain",
                    }
                    if name not in _necro_combat_pool:
                        m[10 + i] = False
                        continue
                    if name == "Transfer Pain" and (name in u.active_toggles or u.pet_hp <= 0):
                        m[10 + i] = False
                        continue
                    if name in ("Battle Heal", "Curse Death Link") and u.hp > u.max_hp * 0.50:
                        m[10 + i] = False
                        continue
                    if name == "Curse Fear" and getattr(e, "fear", 0.0) > 1500.0:
                        m[10 + i] = False
                        continue
                    if name in ("Curse of Abyss", "Curse Gloom", "Curse of Doom", "Slow", "Curse: Weakness") and e.active_debuffs.get(name, 0.0) > 1500.0:
                        m[10 + i] = False
                        continue
                if name in ("Aggression", "Aura of Hate") and getattr(e, "cast", None) is None and getattr(e, "target", None) == "ENEMY":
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
                if s.get("category") == "Summon" and "Cubic" not in name:
                    if u.pet_hp > 0:
                        m[10 + i] = False
                        continue
                    if self.t * DT >= PREP_MS:
                        _cc_rem = max(
                            float(getattr(e, "fear", 0.0)),
                            float(getattr(e, "anchor", 0.0)),
                            float(getattr(e, "root", 0.0)),
                            float(getattr(e, "sleep", 0.0)),
                            float(getattr(e, "paralyze", 0.0)),
                        )
                        _safe_cc = _cc_rem >= 8000.0
                        _safe_slow = (float(getattr(e, "slow", 0.0)) >= 4000.0 and u.dist(e) >= 550.0)
                        _safe_los = (not u.los(e) and u.dist(e) >= 450.0)
                        if not (_safe_cc or _safe_slow or _safe_los):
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

                if name in ("Bandage", "Cure Bleeding", "Remove Bleed") and getattr(u, "bleed", 0) <= 0 and not any("Bleed" in dn for dn in u.active_debuffs):
                    m[10 + i] = False
                    continue
                # Poison Recovery — только если на кастере есть активный яд
                if name in ("Cure Poison", "Antidote", "Poison Recovery") and getattr(u, "poison", 0) <= 0 and not any("Poison" in dn for dn in u.active_debuffs):
                    m[10 + i] = False
                    continue
                # Purify / Vitalize — только если на кастере есть яд/кровотечение/якорь/паралич
                if name == "Body To Mind" and not (u.mp < 50.0 and u.hp >= 400.0):
                    m[10 + i] = False
                    continue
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
                if "Warrior Bane" in name and not any(b in getattr(e, "active_buffs", {}) for b in ("Haste", "Wind Walk", "Berserker Spirit")):
                    debuff_blocked = True
                if "Mage Bane" in name and not any(b in getattr(e, "active_buffs", {}) for b in ("Acumen", "Empower", "Berserker Spirit")):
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
                        if (not is_rl_unit) and s.get("name") == "Angelic Icon":
                            allowed = True
                        else:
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
                    if _tt_s in ("ONE", "PARTY_MEMBER") and name != "Servitor Heal":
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
                    _eff_rng = 250.0 if (getattr(u, 'is_melee', u.auto_range <= 80) and rng is not None and 0 < rng <= 60) else rng
                    allowed = (_eff_rng is not None and u.dist(e) <= _eff_rng and u.los(e))
                    if _tt_s in ("ONE", "PARTY_MEMBER") and u.target != "ENEMY":
                        allowed = False
                    if buff_blocked or debuff_blocked:
                        allowed = False
                m[10 + i] = allowed
        return m

    def _hit(self, u, tgt, dmg):
        if getattr(tgt, "invul_ms", 0.0) > 0:
            return 0.0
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
            _pd = max(float(tgt.eff_p_def()) if hasattr(tgt, 'eff_p_def') else float(getattr(tgt, 'p_def', 1.0)), 1.0)
            dmg *= _pd / (_pd + float(getattr(tgt, 'shield_def', 0.0)))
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
        _tp_active = ("Transfer Pain" in getattr(tgt, "active_toggles", set()) or tgt.tp > 0)
        _tp_in_range = math.hypot(tgt.x - getattr(tgt, "pet_x", tgt.x), tgt.y - getattr(tgt, "pet_y", tgt.y)) <= 1000.0
        if _tp_active and tgt.pet_hp > 0 and _tp_in_range:
            _tp_ratio = min(0.50, max(0.10, float(getattr(tgt, "transfer_pain_pct", 0.0) or 50.0) / 100.0))
            absorb = dmg * _tp_ratio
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

    def _stat_bonus(self, val, stat="STR"):
        return _formulas._stat_bonus(self, val, stat)

    def _calc_crit(self, u, tgt, skill=None):
        return _formulas._calc_crit(self, u, tgt, skill)

    def _calc_mcrit(self, m_rate):
        return _formulas._calc_mcrit(self, m_rate)

    def _calc_atk_break(self, tgt, dmg):
        return _formulas._calc_atk_break(self, tgt, dmg)

    def _calc_damage_reflected(self, u, tgt, dmg, skill=None, crit=False):
        return _formulas._calc_damage_reflected(self, u, tgt, dmg, skill, crit)

    def _calc_buff_debuff_reflection(self, tgt, skill):
        return _formulas._calc_buff_debuff_reflection(self, tgt, skill)

    def _calc_cancel_success(self, info, cancel_magic_lvl, rate, skill):
        return _formulas._calc_cancel_success(self, info, cancel_magic_lvl, rate, skill)

    def _calc_steal_effects(self, tgt, amount):
        return _formulas._calc_steal_effects(self, tgt, amount)

    def _calc_cancel_effects(self, u, tgt, s, slot, rate, max_):
        return _formulas._calc_cancel_effects(self, u, tgt, s, slot, rate, max_)

    def _calc_skill_mastery(self, u, s):
        return _formulas._calc_skill_mastery(self, u, s)

    def _calc_hit_miss(self, u, tgt):
        return _formulas._calc_hit_miss(self, u, tgt)

    def _skill_val(self, s, key, default=0.0):
        return _formulas._skill_val(self, s, key, default)

    def _calc_blow_success(self, u, tgt, s):
        return _formulas._calc_blow_success(self, u, tgt, s)

    def _calc_phys_skill_evasion(self, u, tgt, s):
        return _formulas._calc_phys_skill_evasion(self, u, tgt, s)

    def _calc_magic_success(self, u, tgt, s):
        return _formulas._calc_magic_success(self, u, tgt, s)

    def _calc_effect_success(self, u, tgt, s):
        return _formulas._calc_effect_success(self, u, tgt, s)

    def _calc_shld_use(self, u, tgt, skill=None):
        return _formulas._calc_shld_use(self, u, tgt, skill)

    def _apply(self, u, s, tgt):
        from env.effects import _apply
        return _apply(self, u, s, tgt)

    def _npc_pos(self, u):
        return NPC_POS_AGENT if u is self.agent else NPC_POS_ENEMY

    def _dist_npc(self, u):
        nx, ny = self._npc_pos(u)
        if is_rl_unit and (self.t * DT) >= PREP_MS and u.name == "Soultaker" and u.stun <= 0 and getattr(u, "silence", 0.0) <= 0 and getattr(u, "fear", 0.0) <= 0 and getattr(u, "sleep", 0.0) <= 0 and getattr(u, "anchor", 0.0) <= 0 and getattr(u, "paralyze", 0.0) <= 0:
            if any(b in getattr(e, "active_buffs", {}) for b in ("Haste", "Wind Walk", "Berserker Spirit")):
                for _bi, _bs in enumerate(u.skills[:MAX_SK]):
                    if _bs.get("name") == "Mass Warrior Bane" and (10 + _bi) < n and m[10 + _bi]:
                        m[:] = False
                        m[10 + _bi] = True
                        return m
        if is_rl_unit and (self.t * DT) >= PREP_MS and not getattr(u, "is_melee", u.auto_range <= 80):
            if getattr(u, "cast", None) is None and (m[1:9].any() or m[10:].any()):
                m[0] = False
        return math.hypot(u.x - nx, u.y - ny)

    def _step_unit(self, u, act, e):
        _sm_reset = False
        if getattr(u, 'taunt', 0.0) > 0: u.taunt = max(0.0, u.taunt - DT)
        if getattr(u, 'stun', 0.0) > 0 or getattr(u, 'sleep', 0.0) > 0 or getattr(u, 'fear', 0.0) > 0 or getattr(u, 'anchor', 0.0) > 0:
            u.cast = None
        if (
            self.t * DT >= PREP_MS
            and getattr(u, 'fear', 0.0) > 0
            and u.stun <= 0
            and getattr(u, 'sleep', 0.0) <= 0
            and getattr(u, 'anchor', 0.0) <= 0
            and getattr(u, 'paralyze', 0.0) <= 0
            and u.root <= 0
            and u.ud <= 0
        ):
            _fdx, _fdy = u.x - e.x, u.y - e.y
            _fd = math.hypot(_fdx, _fdy) or 1.0
            u.facing = math.atan2(_fdy, _fdx)
            u.auto_attacking = False
            u.x, u.y = move_vec(u.x, u.y, _fdx / _fd, _fdy / _fd, u.eff_speed() / 15.0, getattr(self, 'pillars', None))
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
                        rem_mp = float(getattr(u, "_pending_mp_cost", 0.0) or 0.0)
                        u._pending_mp_cost = 0.0
                        if rem_mp > 0.0:
                            u.mp = max(0.0, u.mp - rem_mp)
                            u.mp_spent += rem_mp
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
                            u.cd[i] = 0.0; _sm_reset = True
                        u.skills_used += 1
                        if s.get("category") in ("PhysicalDamage", "Blow") and not s.get("isMagic", True):
                            u.auto_attacking = True  # после физ. скила продолжаем бить с руки (F1 зажата)
                u.cast = None  # гарантированный сброс каста
                if s.get("operateType") != "T" and u.cd[i] <= 0 and not _sm_reset:
                    u.cd[i] = s.get("reuse_ms") or 0.0  # КД если цель недостижима / мирж блокировал (у toggl нет навыкового КД)
        elif u.stun <= 0 and getattr(u, "sleep", 0.0) <= 0 and getattr(u, "anchor", 0.0) <= 0 and getattr(u, "paralyze", 0.0) <= 0:
            _q_sk = getattr(u, "_queued_skill", None)
            if _q_sk is not None and act == 0 and self._ready(u, _q_sk) and getattr(u, "target", None) == "ENEMY":
                _qs = u.skills[_q_sk]
                _qrng = float(_qs.get("range") or 40.0)
                if u.dist(e) <= _qrng and u.los(e):
                    act = 10 + _q_sk
                    u._queued_skill = None
            if 1 <= act <= 8 and u.root <= 0 and u.ud <= 0 and getattr(u, "atk_cd", 0.0) <= 0:
                u._queued_skill = None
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
                if getattr(u, 'is_melee', u.auto_range <= 80):
                    u.auto_attacking = True
            elif act == 9:
                if getattr(u, "is_melee", u.auto_range <= 80) or u.auto_range >= 800:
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
                        if shld == 1:
                            dmg = (70.0 * (p_atk * ss_boost)) / max(e.eff_p_def() + float(getattr(e, 's_def', 0.0)), 1.0)
                        is_crit = self._calc_crit(u, e)
                        if is_crit:
                            dmg = dmg * 2.0 * float(getattr(u, 'crit_dmg_mult', 1.0)) + float(getattr(u, 'crit_dmg_add', 0.0))
                        if shld == 2:
                            dmg = 1.0
                            u.last_attacks.append("идеал. блок -1")
                        elif shld == 1:
                            u.last_attacks.append(f'блок -{int(dmg)}')
                        else:
                            u.last_attacks.append(f'крит {int(dmg)}!' if is_crit else f'{int(dmg)}')
                        hp_dmg = self._hit(u, e, dmg)
                        u.damage_dealt += hp_dmg
                    u.last_attacks = u.last_attacks[-4:]
                    u.auto_cd = (1017500.0 if u.auto_range >= 800 else 500000.0) / max(u.atk_spd, 1.0)
                    u.auto_cd_max = u.auto_cd
                    u.atk_cd = (u.auto_cd * 0.50) if u.auto_range >= 800 else min(250.0, u.auto_cd * 0.30)
            elif 10 <= act < 10 + len(u.skills) and getattr(u, "atk_cd", 0.0) <= 0 and self._ready(u, act - 10):
                s = u.skills[act - 10]
                _s_rng = s.get("range")
                _s_tt = (s.get("targetType") or "ONE").upper()
                if getattr(u, 'is_melee', u.auto_range <= 80) and _s_tt in ("ONE", "PARTY_MEMBER") and getattr(u, "target", None) == "ENEMY" and _s_rng is not None and 0 < float(_s_rng) <= 60.0 and u.dist(e) > float(_s_rng):
                    u._queued_skill = act - 10
                    u.auto_attacking = True
                    s = None
                if s is not None:
                    u._queued_skill = None
                    mp_cost = 10.0 if (s.get("name") == "Augment: Prominence" and u is getattr(self, "enemy", None) and not getattr(self, "use_self_play", False)) else float(s.get("mp") or 0)
                    if s.get("isMagic"):
                        mp_cost *= float(getattr(u, "magic_mp_mult", 1.0))
                    elif str(s.get("name", "")).startswith(("Dance of", "Song of", "Demonic Blade Dance")):
                        mp_cost *= float(getattr(u, "dance_mp_mult", 1.0))
                    if s.get("isMagic") and s.get("operateType") != "T" and mp_cost > 0.0:
                        init_mp = mp_cost * 0.20
                        u._pending_mp_cost = mp_cost - init_mp
                        u.mp = max(0.0, u.mp - init_mp)
                        u.mp_spent += init_mp
                    else:
                        u._pending_mp_cost = 0.0
                        u.mp = max(0.0, u.mp - mp_cost)
                        u.mp_spent += mp_cost
                    hp_cost = float(s.get("hpConsume") or 0.0)
                    if hp_cost > 0.0:
                        u.hp = max(1.0, u.hp - hp_cost)
                    u.facing = math.atan2(e.y - u.y, e.x - u.x)
                    if s.get("operateType") == "T":
                        ticks = 0
                    elif s.get("cast_ms") is None or s.get("cast_ms", 0) <= 0:
                        ticks = 1
                    else:
                        _tot_ms = float(s["cast_ms"])
                        _fx_c = {fx.get("name") for fx in (s.get("effects") or []) if isinstance(fx, dict)}
                        _phys_anim = (not s.get("isMagic", True)) and (
                            s.get("category") in ("PhysicalDamage", "Blow", "HpDrain")
                            or bool(_fx_c & {"PhysicalDamage", "FatalBlow", "Stun", "Bluff", "PhysicalMute", "Disarm"})
                        )
                        if _phys_anim:
                            _cool_ms = float(s.get("cool_ms") or s.get("coolTime") or 650.0) * (float(getattr(u, "base_atk_spd", 500.0)) / max(float(getattr(u, "atk_spd", 500.0)), 100.0))
                            _tot_ms += max(200.0, _cool_ms)
                        ticks = max(1, round(_tot_ms / 100.0))
                    u.cast_dur_ms = max(100.0, ticks * 100.0)
                    if u.skills[act - 10].get("name") == "Shackle":
                        u._last_shackle_try_t = self.t * DT
                    u.cast = (act - 10, self.t * DT + ticks * 100.0)
                    if self.t * DT < PREP_MS:
                        u._prep_used.add(act - 10)
        if (
            self.t * DT >= PREP_MS
            and getattr(u, "is_melee", getattr(u, "auto_range", 200) <= 80)
            and u.cast is None
            and getattr(u, "auto_attacking", False)
            and getattr(u, "target", None) == "ENEMY"
            and u.stun <= 0
            and getattr(u, "sleep", 0.0) <= 0
            and getattr(u, "anchor", 0.0) <= 0
            and getattr(u, "paralyze", 0.0) <= 0
            and u.root <= 0
            and u.ud <= 0
            and getattr(u, "atk_cd", 0.0) <= 0
            and not (1 <= act <= 8)
            and (u.dist(e) > u.auto_range or not u.los(e))
        ):
            _adx, _ady = e.x - u.x, e.y - u.y
            _ad = math.hypot(_adx, _ady) or 1.0
            u.facing = math.atan2(_ady, _adx)
            u.x, u.y = move_vec(u.x, u.y, _adx / _ad, _ady / _ad, u.eff_speed() / 15.0, getattr(self, 'pillars', None))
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
                for name in list(u.active_toggles):
                    if name in ("Transfer Pain", "Arcane Power"):
                        continue
                    u.active_toggles.discard(name)
                    for stat, op, val in u.toggle_mods.pop(name, []):
                        if op == "add":
                            cur = getattr(u, stat, 0.0)
                            setattr(u, stat, cur - val)
                        elif op == "mul":
                            cur = getattr(u, stat, 1.0)
                            setattr(u, stat, cur / val if val != 0 else cur)
            for name in list(u.active_toggles):
                s = next((sk for sk in u.skills if sk.get("name") == name), None)
                mp_tick = max(0.05, float((s.get("mp") if s else None) or 10.0) * 0.005)
                u.mp = max(0.0, u.mp - mp_tick)
                if s is not None:
                    for _tfx in (s.get("effects") or []):
                        if isinstance(_tfx, dict) and _tfx.get("name") == "DamOverTime":
                            _dot_p = float(_tfx.get("power") or s.get("power") or 50.0)
                            u.hp = max(1.0, u.hp - _dot_p * (DT / 3000.0))
                    if u.hp <= 1.0:
                        u.active_toggles.discard(name)
                        for stat, op, val in u.toggle_mods.pop(name, []):
                            if op == "add":
                                setattr(u, stat, getattr(u, stat, 0.0) - val)
                            elif op == "mul" and val != 0:
                                setattr(u, stat, getattr(u, stat, 1.0) / val)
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
            for _dst, _dop, _dval in getattr(u, "active_debuff_mods", {}).pop(name, []):
                if _dop == "add":
                    setattr(u, _dst, getattr(u, _dst, 0.0) - _dval)
                elif _dop == "mul" and _dval != 0:
                    setattr(u, _dst, getattr(u, _dst, 1.0) / _dval)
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
        from env.draft import draft_pick
        return draft_pick(self, u)

    def _apply_buffs(self, u):
        from env.effects import _apply_buffs
        return _apply_buffs(self, u)

    def _calc_regen(self, u, kind):
        return _formulas._calc_regen(self, u, kind)

    def _script_ai(self, u, e):
        from scripted_ai import choose_action
        return choose_action(self, u, e)

    def _raycast(self, u, n_rays=16, max_dist=250.0, step=20.0):
        return raycast(self, u, n_rays=n_rays, max_dist=max_dist, step=step)

    def _random_pillars(self):
        return random_pillars()

    def _get_obs(self, u=None, e=None):
        from env.observation import get_obs
        return get_obs(self, u=u, e=e)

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
            if self.use_self_play and self.opp_model is not None:
                e_act, _ = self.opp_model.predict(self._get_obs(e, a), action_masks=self.action_masks(e, a), deterministic=False)
            else:
                e_act = self._script_ai(e, a)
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
                if u.alive and u.pet_hp <= 0.0 and u.name not in ("Archmage", "Mystic Muse", "Storm Screamer"):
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
                for _uu in (a, e):
                    if getattr(_uu, "target", None) in (None, "SELF"):
                        _uu.target = "ENEMY"
                        if getattr(_uu, "is_melee", getattr(_uu, "auto_range", 200) <= 80):
                            _uu.auto_attacking = True
            return self._get_obs(a, e), reward, False, False, {"winner": None}
        ha, he = a.hp, e.hp
        ca, ce = a.cp, e.cp
        prev_dmg_dealt_a = float(getattr(a, "damage_dealt", 0.0))
        prev_dist = a.dist(e)
        if self.use_self_play and self.opp_model is not None:
            e_act, _ = self.opp_model.predict(self._get_obs(e, a), action_masks=self.action_masks(e, a), deterministic=False)
        else:
            e_act = self._script_ai(e, a)
        prev_pet = (a.pet_hp > 0)
        prev_skills_a = getattr(a, "skills_used", 0)
        prev_debuffs_e = len(getattr(e, "active_debuffs", {}) or {})
        prev_e_cast = getattr(e, "cast", None)
        prev_ctrl = sum(1 for v in (e.stun, getattr(e, "sleep", 0), e.root, e.silence, e.fear, e.anchor, getattr(e, "paralyze", 0)) if v > 0)
        if a.alive: self._step_unit(a, int(action), e)
        cast_interrupted = (prev_e_cast is not None and prev_e_cast[1] > (self.t + 1) * DT and getattr(e, "cast", None) is None)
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
                ss_boost = 2.0 if getattr(u, "archetype", "") not in ("MAGE_ROBE", "HEALER_ROBE", "SUMMONER_ROBE") else 1.0
                _t_pdef = max(float(tgt.eff_p_def()), 1.0)
                dmg = (76.0 * (u.p_atk * ss_boost)) / _t_pdef
                hp_dmg = 0.0
                if self._calc_hit_miss(u, tgt):
                    u.last_attacks.append("miss")
                else:
                    shld = self._calc_shld_use(u, tgt)
                    is_crit = self._calc_crit(u, tgt)
                    if is_crit:
                        dmg = dmg * 2.0 * float(getattr(u, "crit_dmg_mult", 1.0)) + (float(getattr(u, "crit_dmg_add", 0.0)) * 77.0) / _t_pdef
                    if shld == 2:
                        dmg = 1.0
                        u.last_attacks.append("perfect block -1")
                    elif shld == 1:
                        u.last_attacks.append(f"block -{int(dmg)}")
                    else:
                        u.last_attacks.append(f"crit {int(dmg)}!" if is_crit else f"{int(dmg)}")
                    hp_dmg = self._hit(u, tgt, dmg)
                    u.damage_dealt += hp_dmg
                u.last_attacks = u.last_attacks[-4:]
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
            k_def = 2.0
        elif a.name in ("Archmage", "Soultaker", "Mystic Muse", "Storm Screamer", "Sagittarius", "Moonlight Sentinel", "Ghost Sentinel"):
            k_def = 1.8
        elif getattr(a, 'is_melee', a.auto_range <= 80):
            k_def = 0.0 if dist <= 40.0 else (1.0 if dist > 250.0 else 0.60)
        else:
            k_def = 1.4
        r -= k_def * in_ratio
        healed = max(0.0, a.hp - ha)
        _is_healer = a.name in ("Cardinal", "Eva's Saint", "Shillien Saint", "Hierophant")
        k_heal = 1.2 if _is_healer else 0.0
        _heal_cap = 2.5 if _is_healer else 0.0
        h_rew = min(k_heal * (healed / max(a.max_hp, 1.0)), max(0.0, _heal_cap - self._heal_reward_total))
        self._heal_reward_total += h_rew
        r += h_rew
        if not prev_pet and a.pet_hp > 0:
            r += 0.30
        if self.t * DT >= PREP_MS and a.name in ("Soultaker", "Arcana Lord", "Elemental Master", "Spectral Master") and a.pet_hp <= 0:
            r -= 0.012
        # ????????????? ??????? ?? ???????? ??????: ?????? ???? ???????? ?? ???????? ????????? ?????
        # debuff reward disabled
        if cast_interrupted:
            r += 0.35
        term = not a.alive or not e.alive
        trunc = self.t >= MAX_STEPS
        # урон по врагу: за 100% пула CP+HP ровно +1.0
        dmg_out = max(0.0, float(getattr(a, "damage_dealt", 0.0)) - prev_dmg_dealt_a)
        out_ratio = dmg_out / max(e.max_hp + e.max_cp, 1.0)
        if getattr(a, 'is_melee', a.auto_range <= 80) and dist <= 40.0:
            r += 3.5 * out_ratio + 6.0 * (out_ratio ** 2)
            if dmg_out > 0:
                r += 0.18
                if getattr(a, "skills_used", 0) > prev_skills_a:
                    r += 0.30
        else:
            r += 2.0 * out_ratio + 4.0 * (out_ratio ** 2)
        # стимул для милишников сжимать дистанцию до автоатаки; ренждеры держат дистанцию без штрафа
        if not getattr(self, "_target_enemy_rewarded", False) and a.target == "ENEMY":
            r += 0.15
            self._target_enemy_rewarded = True
        has_los = a.los(e)
        if getattr(a, 'is_melee', a.auto_range <= 80):
            if a.target == "ENEMY" and getattr(a, "fear", 0.0) <= 0:
                a.auto_attacking = True
            if has_los and dist <= 65.0 and not getattr(self, "_melee_engage_rewarded", False):
                r += 0.40
                self._melee_engage_rewarded = True
            if not has_los:
                if prev_dist > dist:
                    r += 0.015 * (prev_dist - dist) / 100.0
            if dist <= 38.0:
                self._melee_out_ticks = 0
            elif dist > 38.0:
                _act_i = int(action)
                _chasing = False
                _retreating = False
                if 1 <= _act_i <= 8:
                    _vx, _vy = DIRS[_act_i]
                    _ddx, _ddy = e.x - a.x, e.y - a.y
                    _ddl = math.hypot(_ddx, _ddy) or 1.0
                    _dot = (_vx * _ddx + _vy * _ddy) / _ddl
                    _chasing = (_dot > 0.2)
                    _retreating = (_dot < -0.2)
                if prev_dist <= 38.0 and _retreating:
                    r -= 0.08
                if prev_dist > dist:
                    r += 0.045 * (prev_dist - dist) / 100.0
                if getattr(a, "cast", None) is None and not _chasing:
                    if _retreating:
                        self._melee_out_ticks = getattr(self, "_melee_out_ticks", 0) + 1
                        r -= 0.060 * max(0.0, dist - prev_dist) / 100.0 + 0.025 + min(0.040, 0.0008 * self._melee_out_ticks)
                    elif _act_i == 0:
                        self._melee_out_ticks = getattr(self, "_melee_out_ticks", 0) + 1
                        r -= 0.004 + min(0.015, 0.0003 * self._melee_out_ticks)
        else:
            if not has_los:
                if prev_dist > dist:
                    r += 0.010 * (prev_dist - dist) / 100.0
            elif dist > a.best_atk_range():
                r += 0.012 * (prev_dist - dist) / 100.0
                if dist >= prev_dist:
                    r -= 0.002
            elif getattr(e, "is_melee", getattr(e, "auto_range", 200) <= 80) and dist < 580.0 and getattr(a, "cast", None) is None:
                if dist > prev_dist:
                    r += 0.140 * (dist - prev_dist) / 100.0
                elif dist <= 140.0:
                    r -= 0.055
                elif dist < 350.0:
                    r -= 0.025
        # первый удар в бою: разово +0.5 тому, кто первым нанёс урон
        if dmg_a > 0 and self._first_blood is None:
            r += 0.5
            self._first_blood = "agent"
        elif dmg_e > 0 and self._first_blood is None:
            self._first_blood = "enemy"
        winner = None
        if not e.alive:
            # победа убийством
            _combat_steps = max(1.0, float(MAX_STEPS - int(PREP_MS / DT)))
            _rem_frac = max(0.0, min(1.0, float(MAX_STEPS - self.t) / _combat_steps))
            r += 10.0 + 15.0 * (_rem_frac ** 1.5)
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
