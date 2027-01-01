import os, json

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(_HERE, "olymp_full.json"), encoding="utf-8") as _f:
    _OLYMP_DB = json.load(_f)
OLY_CLASSES = _OLYMP_DB["classes"]
OLY_BUFF_POOL = _OLYMP_DB["oly_buff_pool"]
BUFF_IDS = list(OLY_BUFF_POOL.keys())

MAX_SK, R_A, DT, MAX_STEPS = 64, 620.0, 100.0, 1800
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
    "DAGGER":  [5, 8, 0, 4, 11, 10],     # Haste, Might, Wind Walk, Blessed Soul, Death Whisper, Focus
    "MAGE":    [6, 7, 2, 4, 0, 10],      # Acumen, Empower, Magic Barrier, Blessed Soul, Wind Walk, Focus
}

COLS = [(0.0, 0.0)]
R_COL = 95.0
DIRS = [(0,0),(0,1),(0.707,0.707),(1,0),(0.707,-0.707),(0,-1),(-0.707,-0.707),(-1,0),(-0.707,0.707)]

TOGGLE_NAMES = ("Arcane Wisdom", "Arcane Power", "Vicious Stance", "Transfer Pain", "Parry Stance", "Fortitude", "Defense Aura", "Guard Stance", "Riposte Stance", "Focus Skill Mastery", "Accuracy", "Soul Guard", "War Frenzy", "Fist Fury", "Polearm Accuracy", "Holy Blade", "Shield Fortress", "Holy Armor", "Dark Weapon")
