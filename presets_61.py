"""Предустановки для дуэля 61 уровня: Necromancer (агр) vs Paladin (танк)."""

SELF = "SELF"

# Базовые характеристики на 61 уровне (A-grade +3, СА, тату, базовый баф, соски).
STATS_61 = {
    "Necromancer": dict(hp=3600, mp=4200, p_atk=320, m_atk=1650, p_def=620,
                        m_def=740, speed=162, atk_spd=340, auto_range=55),
    "Paladin": dict(hp=5800, mp=1650, p_atk=1150, m_atk=410, p_def=1380,
                    m_def=920, speed=155, atk_spd=640, auto_range=55),
}

# Приоритетные боевые скиллы (до 16 на класс). Параметры симуляции.
SKILLS_61 = {
    "Necromancer": [
        {"name": "Death Spike", "magic": 1, "target": "ONE", "mp": 50, "range": 850,
         "reuse_ms": 6000, "cast_ms": 2400, "power": 620, "effects": ["MagicalDamage"]},
        {"name": "Vampiric Claw", "magic": 1, "target": "ONE", "mp": 70, "range": 800,
         "reuse_ms": 9000, "cast_ms": 2200, "power": 540, "effects": ["MagicalDamage", "HpDrain"]},
        {"name": "Curse Death Link", "magic": 1, "target": "ONE", "mp": 65, "range": 850,
         "reuse_ms": 9000, "cast_ms": 2600, "power": 410, "effects": ["MagicalDamage"]},
        {"name": "Curse Gloom", "magic": 1, "target": "ONE", "mp": 60, "range": 750,
         "reuse_ms": 11000, "cast_ms": 1800, "power": 0, "effects": ["Gloom"]},
        {"name": "Anchor", "magic": 1, "target": "ONE", "mp": 55, "range": 550,
         "reuse_ms": 15000, "cast_ms": 1600, "power": 0, "effects": ["Root"]},
        {"name": "Curse Fear", "magic": 1, "target": "ONE", "mp": 60, "range": 700,
         "reuse_ms": 14000, "cast_ms": 2000, "power": 0, "effects": ["Stun"]},
        {"name": "Silence", "magic": 1, "target": "ONE", "mp": 55, "range": 800,
         "reuse_ms": 12000, "cast_ms": 2000, "power": 0, "effects": ["Silence"]},
        {"name": "Slow", "magic": 1, "target": "ONE", "mp": 55, "range": 750,
         "reuse_ms": 9000, "cast_ms": 1800, "power": 0, "effects": ["Slow"]},
        {"name": "Aura Burn", "magic": 1, "target": "ONE", "mp": 35, "range": 550,
         "reuse_ms": 4500, "cast_ms": 1300, "power": 320, "effects": ["MagicalDamage"]},
        {"name": "Transfer Pain", "magic": 0, "target": SELF, "mp": 0, "range": 0,
         "reuse_ms": 30000, "cast_ms": 1000, "power": 650, "effects": ["Heal"]},
        {"name": "Summon Cursed Man", "magic": 0, "target": SELF, "mp": 120, "range": 0,
         "reuse_ms": 30000, "cast_ms": 2000, "power": 0, "effects": ["Summon"]},
    ],
    "Paladin": [
        {"name": "Power Strike", "magic": 0, "target": "ONE", "mp": 20, "range": 55,
         "reuse_ms": 9000, "cast_ms": 1100, "power": 300, "effects": ["PhysicalDamage"]},
        {"name": "Mortal Blow", "magic": 0, "target": "ONE", "mp": 35, "range": 55,
         "reuse_ms": 11000, "cast_ms": 1100, "power": 950, "effects": ["PhysicalDamage"]},
        {"name": "Holy Strike", "magic": 1, "target": "ONE", "mp": 30, "range": 450,
         "reuse_ms": 5000, "cast_ms": 1400, "power": 260, "effects": ["MagicalDamage"]},
        {"name": "Shield Stun", "magic": 0, "target": "ONE", "mp": 40, "range": 55,
         "reuse_ms": 11000, "cast_ms": 1200, "power": 0, "effects": ["Stun"]},
        {"name": "Tribunal", "magic": 0, "target": "ONE", "mp": 70, "range": 55,
         "reuse_ms": 12000, "cast_ms": 1300, "power": 600, "effects": ["PhysicalDamage"]},
        {"name": "Shackle", "magic": 0, "target": "ONE", "mp": 35, "range": 650,
         "reuse_ms": 9000, "cast_ms": 1800, "power": 0, "effects": ["Root"]},
        {"name": "Self Heal", "magic": 1, "target": SELF, "mp": 95, "range": 0,
         "reuse_ms": 6000, "cast_ms": 1500, "power": 950, "effects": ["Heal"]},
        {"name": "Ultimate Defense", "magic": 0, "target": SELF, "mp": 50, "range": 0,
         "reuse_ms": 45000, "cast_ms": 500, "power": 1800, "effects": ["UD"]},
    ],
}

def skill_names(cls): return [s["name"] for s in SKILLS_61[cls]]
