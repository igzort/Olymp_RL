import json

DB_PATH = r'c:\python projects\olymp_rl\interlude_db.json'
OUT_PATH = r'c:\python projects\olymp_rl\olymp_full.json'
LEVEL = 78
MAX_SK = 20  # максимальный слот скиллов на класс в пуле Олимпиады

# skillId -> бафф-уровень менеджера Олимпиады (Interlude)
BUFFS = [('1204', 2), ('1040', 3), ('1036', 2), ('1045', 6), ('1048', 6), ('1086', 2),
         ('1085', 3), ('1059', 3), ('1068', 3), ('1240', 3), ('1077', 3), ('1242', 3), ('1078', 6)]

CLASS_ARCHETYPE = {
    88: 'WARRIOR_HEAVY', 89: 'WARRIOR_HEAVY', 90: 'TANK_HEAVY', 91: 'TANK_HEAVY', 92: 'ARCHER_LIGHT',
    93: 'DAGGER_LIGHT', 94: 'MAGE_ROBE', 95: 'MAGE_ROBE', 96: 'MAGE_ROBE', 97: 'HEALER_ROBE',
    98: 'HEALER_ROBE', 99: 'TANK_HEAVY', 100: 'WARRIOR_HEAVY', 101: 'DAGGER_LIGHT', 102: 'ARCHER_LIGHT',
    103: 'MAGE_ROBE', 104: 'MAGE_ROBE', 105: 'HEALER_ROBE', 106: 'TANK_HEAVY', 107: 'WARRIOR_HEAVY',
    108: 'DAGGER_LIGHT', 109: 'ARCHER_LIGHT', 110: 'MAGE_ROBE', 111: 'MAGE_ROBE', 112: 'HEALER_ROBE',
    113: 'WARRIOR_HEAVY', 114: 'WARRIOR_HEAVY', 115: 'WARRIOR_HEAVY', 116: 'MAGE_ROBE', 117: 'WARRIOR_HEAVY',
    118: 'WARRIOR_HEAVY',
}

# мирные/ремесленные скиллы, исключаемые из олимпийского пула скиллов
PEACEFUL_SKILLS = {
    'Spoil', 'Sweeper', 'Create Item', 'Crystallize', 'Fishing',
    'Pumping', 'Reeling', 'Common Craft', 'Dwarven Craft',
}
# профильное оружие скилла (using.kind) -> classId, которым разрешено брать скилл в пул
WEAPON_KIND_CLASS_IDS = {
    'BOW': (92, 102, 109),
    'DAGGER': (93, 101, 108),
    'DUAL': (88, 107),
    'POLE': (89, 113, 117),
    'DUALFIST': (114),
}

# тату +4 основной стат / -4 дамп-стат
TATTOO = {
    'MAGE_ROBE': [('add', 'WIT', 4), ('add', 'MEN', -4), ('add', 'INT', 4), ('add', 'MEN', -4)],
    'HEALER_ROBE': [('add', 'WIT', 4), ('add', 'INT', -4), ('add', 'MEN', 4), ('add', 'INT', -4)],
    'ARCHER_LIGHT': [('add', 'DEX', 4), ('add', 'STR', -4)],
    'DAGGER_LIGHT': [('add', 'DEX', 4), ('add', 'STR', -4)],
    'WARRIOR_HEAVY': [('add', 'STR', 4), ('add', 'CON', -4)],
    'TANK_HEAVY': [('add', 'CON', 4), ('add', 'STR', -4)],
    'SUMMONER_ROBE': [('add', 'WIT', 4), ('add', 'INT', -4), ('add', 'MEN', 4), ('add', 'INT', -4)],
}

# базовый weapon_atk_spd Interlude по профильному оружию класса (classId 88..118)
WEAPON_ATK_SPD = {
    # Dagger: 433
    93: 433, 101: 433, 108: 433,
    # Bow: 293
    92: 293, 102: 293, 109: 293,
    # Dual / Big Sword / Pole / Fist: 325
    88: 325, 89: 325, 107: 325, 113: 325, 114: 325, 117: 325,
    # One-Handed Sword / Blunt / Magic Sword: 379
    90: 379, 91: 379, 94: 379, 95: 379, 96: 379, 97: 379, 98: 379, 99: 379, 100: 379,
    103: 379, 104: 379, 105: 379, 106: 379, 110: 379, 111: 379, 112: 379, 115: 379, 116: 379, 118: 379,
}

# архетип: броня, оружие, SA, бонусы сета/оружия (op, stat, val)
# weapon_patk / weapon_matk / armor_pdef / armor_mdef — сумма С-сета + S-бижутерии + оружие с СА
# cast_spd_mult / atk_spd_mult уже включают бонус smart-abilitи武器
PRESETS = {
    'MAGE_ROBE': dict(armor='ROBE', weapon='DC Robe + Arcana Mace [SA: Acumen]', weaponKind='BLUNT',
                      weaponKinds=['BLUNT', 'MAGIC'], shield=False,
                      weapon_patk=225, weapon_matk=175,
                      armor_pdef=320, armor_mdef=420,
                      cast_spd_mult=1.32, atk_spd_mult=1.00, speed_add=7,
                      mods=[], sa=None),
    'HEALER_ROBE': dict(armor='ROBE', weapon='DC Robe + Arcana Mace [SA: Acumen]', weaponKind='BLUNT',
                        weaponKinds=['BLUNT', 'MAGIC'], shield=False,
                        weapon_patk=225, weapon_matk=175,
                        armor_pdef=320, armor_mdef=420,
                        cast_spd_mult=1.32, atk_spd_mult=1.00, speed_add=7,
                        mods=[], sa=None),
    'SUMMONER_ROBE': dict(armor='ROBE', weapon='DC Robe + Arcana Mace [SA: Acumen]', weaponKind='BLUNT',
                          weaponKinds=['BLUNT', 'MAGIC'], shield=False,
                          weapon_patk=225, weapon_matk=175,
                          armor_pdef=320, armor_mdef=420,
                          cast_spd_mult=1.32, atk_spd_mult=1.00, speed_add=7,
                          mods=[], sa=None),
    'ARCHER_LIGHT': dict(armor='LIGHT', weapon='Draconic Light + Draconic Bow [SA: Focus]', weaponKind='BOW',
                         weaponKinds=['BOW'], shield=False,
                         weapon_patk=581, weapon_matk=132,
                         armor_pdef=480, armor_mdef=420,
                         cast_spd_mult=1.00, atk_spd_mult=1.04, speed_add=7,
                         mods=[('add', 'MOVESP', 15), ('add', 'PATKSPD', 6)], sa=('add', 'CRITRATE', 3)),
    'DAGGER_LIGHT': dict(armor='LIGHT', weapon='Draconic Light + Angel Slayer [SA: Focus]', weaponKind='DAGGER',
                         weaponKinds=['DAGGER'], shield=False,
                         weapon_patk=246, weapon_matk=132,
                         armor_pdef=480, armor_mdef=420,
                         cast_spd_mult=1.00, atk_spd_mult=1.04, speed_add=7,
                         mods=[('add', 'MOVESP', 15), ('add', 'PATKSPD', 4)], sa=('add', 'CRITRATE', 3)),
    'WARRIOR_HEAVY': dict(armor='HEAVY', weapon='Tallum Heavy + Forgotten Blade [Focus] / Heavens Divider', weaponKind='SWORD',
                          weaponKinds=['SWORD', 'BLUNT', 'POLE', 'DUAL', 'DUALFIST', 'FIST'],
                          shield=False, weapon_patk=310, weapon_matk=132,
                          armor_pdef=620, armor_mdef=420,
                          cast_spd_mult=1.00, atk_spd_mult=1.08, speed_add=0,
                          mods=[], sa=None),
    'TANK_HEAVY': dict(armor='HEAVY', weapon='Imperial Crusader + Shield + Forgotten Blade [Focus]', weaponKind='SWORD',
                       weaponKinds=['SWORD', 'BLUNT'], shield=True,
                       weapon_patk=281, weapon_matk=132,
                       armor_pdef=760, armor_mdef=420,
                       cast_spd_mult=1.00, atk_spd_mult=1.00, speed_add=0,
                       mods=[('add', 'HP', 445)], sa=None),
}
JEWELRY = []  # бонусы S-бижутерии уже включены в PRESETS (сет + бижутерия + оружие)

STAT_KEYS = ['STR', 'DEX', 'CON', 'INT', 'WIT', 'MEN']
STAT_MAP = {'RUNSPD': 'MOVESP'}

# бонусы CON/MEN к HP/MP/CP (Interlude)
def stat_bonus(value):
    idx = max(0, min(39, int(value) - 1))
    return 0.88 + idx * 0.02


def con_bonus(con):
    return 1.03 ** (float(con) - 35.0)


def men_bonus(men):
    return 1.03 ** (float(men) - 35.0)


def _num(x):
    """Разворачивает вложенные {'value': ...}/списки модификатора в скаляр."""
    if isinstance(x, dict):
        for k in ('value', 'val'):
            if k in x:
                return _num(x[k])
        return 0.0
    if isinstance(x, list):
        return float(x[0]) if x else 0.0
    return float(x or 0.0)  # имена статов из БД -> наши ключи


def val_of(spec, lvl):
    """Скаляр модификатора уровня lvl (1-индекс) из массива/скаляра БД."""
    if isinstance(spec, dict) and 'value' in spec:
        arr = spec['value']
        while isinstance(arr, dict):
            arr = arr.get('value', 0)
        if not isinstance(arr, list):
            return float(arr)
        return float(arr[min(lvl - 1, len(arr) - 1)]) if arr else 0.0
    return float(spec)


def usable(using, preset):
    """Проверка using (тип оружия/брони) против пресета экипировки."""
    if not using:
        return True
    kind = using.get('kind')
    if kind is None:
        return True
    for k in str(kind).split(','):
        k = k.strip()
        if k == 'SHIELD' and preset['shield']:
            return True
        if k == preset['armor']:
            return True
        if k in preset['weaponKinds']:
            return True
def build_class(cid, cls, skills, preset):
    base = cls['base']
    hp78 = [h for h in cls.get('hpmp', []) if h['level'] <= LEVEL]
    hp78 = hp78[-1] if hp78 else cls['hpmp'][0]

    lvl_mod = (LEVEL + 89) / 100.0  # Interlude level modifier (78+89)/100 = 1.67

    st = {k: float(base.get('base' + k, 0.0)) for k in STAT_KEYS}
    st['PATK'] = (float(base.get('basePAtk', 0)) + preset['weapon_patk']) * stat_bonus(st['STR']) * lvl_mod
    st['MATK'] = (float(base.get('baseMAtk', 0)) + preset['weapon_matk']) * (stat_bonus(st['INT']) ** 2) * (lvl_mod ** 2)
    st['PDEF'] = (sum(float(x) for x in base.get('basePDef', {}).values()) + preset['armor_pdef']) * lvl_mod
    st['MDEF'] = (sum(float(x) for x in base.get('baseMDef', {}).values()) + preset['armor_mdef']) * stat_bonus(st['MEN']) * lvl_mod
    weapon_atk_spd = WEAPON_ATK_SPD[cid]
    st['PATKSPD'] = weapon_atk_spd * stat_bonus(st['DEX']) * preset['atk_spd_mult']
    st['MATKSPD'] = 333.0 * stat_bonus(st['WIT']) * preset['cast_spd_mult']
    st['MOVESP'] = float(base.get('baseMoveSpd', {}).get('run', 0)) or 168.0
    st['CRITRATE'] = float(base.get('baseCritRate', 0))
    st['HP'] = float(hp78['hp']) * con_bonus(st['CON'])
    st['MP'] = float(hp78['mp']) * men_bonus(st['MEN'])
    st['CP'] = float(hp78['cp']) * con_bonus(st['CON'])
    for k in ('CRITDMGADD', 'ACCCOMBAT', 'REVAS', 'RSHLD'):
        st.setdefault(k, 0.0)

    mods = {k: [] for k in st}

    def add_mod(stat, op, val):
        key = STAT_MAP.get(stat.upper(), stat.upper())
        mods.setdefault(key, []).append((op, val))

    # экипировка: сет, пушка с СА, S-бижутерия, тату
    for op, stat, val in preset['mods']:
        add_mod(stat, op, val)
    add_mod('MOVESP', 'add', preset['speed_add'])  # бонус к скорости бега от экипировки
    if preset['sa']:
        op, stat, val = preset['sa']
        add_mod(stat, op, val)
    for op, stat, val in JEWELRY + TATTOO[CLASS_ARCHETYPE[cid]]:
        add_mod(stat, op, val)

    # пассивные скиллы класса (максимальный доступный уровень на 78 лвл, с проверкой using)
    applied = []
    seen_skills = set()
    for sk in cls.get('skills', []):
        sid = str(sk['skillId'])
        if sid in seen_skills:
            continue
        seen_skills.add(sid)
        s = skills.get(sid)
        if not s or s.get('operateType') != 'P':
            continue
        ents = [e for e in cls.get('skills', []) if str(e['skillId']) == sid
                and e.get('getLevel', 999) <= LEVEL]
        if not ents:
            continue
        lvl = max(e['skillLevel'] for e in ents)
        for eff in s.get('effects') or []:
            op = None
            spec = None
            # структура эффекта: {'stat':..., 'op': 'add'|'mul'|...} или {op: {'stat':..., 'val':...}}
            if isinstance(eff, dict) and 'stat' in eff and ('op' in eff or any(k in eff for k in ('add', 'mul', 'sub', 'basemul'))):
                op = eff.get('op')
                spec = eff
            else:
                for candidate in ('basemul', 'mul', 'add', 'sub'):
                    if candidate in eff:
                        op = candidate
                        spec = eff[candidate]
                        break
            if not op or not spec:
                continue
            stat = spec.get('stat') if isinstance(spec, dict) else None
            val = _num(spec.get('val', spec.get('value', 0))) if isinstance(spec, dict) else 0.0
            # не применяем штрафы/дебаффы: sub и мультипликаторы < 1.0 (штрафы брони не своего типа, проклятия и т.п.)
            if op == 'sub' or (op == 'mul' and val < 1.0):
                continue
            if stat and usable(eff.get('using'), preset):
                add_mod(stat, op, val_of(spec, lvl))
        applied.append({'skillId': int(sid), 'name': s.get('name'), 'level': lvl})

    if cid in (90, 91, 99, 106) and not any(a['skillId'] == 211 for a in applied):
        add_mod('HP', 'add', 290.0)
        applied.append({'skillId': 211, 'name': 'Boost HP', 'level': 10})

    final_con = apply_all(st['CON'], mods.get('CON', []))
    final_men = apply_all(st['MEN'], mods.get('MEN', []))
    st['HP'] = float(hp78['hp']) * con_bonus(final_con) * 1.32
    st['MP'] = float(hp78['mp']) * men_bonus(final_men)
    st['CP'] = float(hp78['cp']) * con_bonus(final_con) * 1.32

    unbuffed = {}
    for k, v in st.items():
        fv = apply_all(v, mods.get(k, []))
        unbuffed[k] = int(round(fv)) if k in STAT_KEYS + ['CRITDMGADD', 'ACCCOMBAT', 'REVAS', 'RSHLD'] else round(fv, 2)

    return {
        'classId': cid, 'name': cls.get('name'), 'archetype': CLASS_ARCHETYPE[cid],
        'equipment': {'armor': preset['armor'], 'weapon': preset['weapon'],
                      'weaponKind': preset['weaponKind'], 'shield': preset['shield'],
                      'weaponPAtk': preset['weapon_patk']},
        'hpmp78': {'level': hp78['level'], 'hp': hp78['hp'], 'mp': hp78['mp'], 'cp': hp78['cp']},
        'unbuffed_stats': unbuffed, 'passives': applied,
    }


def export_buff(sid, lvl, skills):
    s = skills[sid]
    effs = []
    for e in s.get('effects') or []:
        for op in ('add', 'mul', 'basemul', 'sub'):
            if op in e:
                effs.append({'name': e.get('name'), 'op': op, 'stat': e[op].get('stat'),
                             'value': val_of(e[op], lvl), 'using': e.get('using')})
    tables = {}
    for k, arr in (s.get('tables') or {}).items():
        if isinstance(arr, list) and arr and len(arr) >= lvl:
            tables[k] = arr[lvl - 1]
    return {'id': int(sid), 'name': s.get('name'), 'level': lvl,
            'operateType': s.get('operateType'), 'abnormalType': s.get('abnormalType'),
            'abnormalTime': s.get('abnormalTime'), 'effects': effs, 'tables': tables}


ACTIVE_OP = ('A1', 'A2', 'A3', 'T')
DEBUFF_EFFECTS = {'Stun', 'Sleep', 'Root', 'Fear', 'Paralyze', 'RunAway', 'Confuse', 'Mute',
                  'PhysicalMute', 'Debuff', 'DamOverTime', 'ManaDamOverTime', 'Bluff', 'Anchor',
                  'Distrust', 'Petrification', 'TargetCancel', 'Cancel',
                  'DispelBySlot', 'DispelBySlotProbability', 'DispelRandom', 'DispelAll', 'DispelByCategory'}
SUMMON_EFFECTS = {'Summon', 'SummonNpc', 'SummonPet'}
DAMAGE_MAGIC_EFFECTS = {'MagicalDamage', 'MagicalDamageMp', 'StaticDamage', 'EnergyDamage'}


def _clean_num(v):
    return v if isinstance(v, (int, float)) else None


def _num_val(spec, lvl):
    if spec is None:
        return None
    if isinstance(spec, list):
        return float(spec[min(lvl - 1, len(spec) - 1)]) if spec else 0.0
    return val_of(spec, lvl)


def _power_val(spec, lvl):
    if spec is None:
        return None
    return _num_val(spec, lvl)


def _skill_category(effects, operate_type, is_magic, name=''):
    names = set()
    for e in (effects or []):
        if isinstance(e, dict) and e.get('name'):
            names.add(e['name'])
    if ('blow' in (name or '').lower()) or (names & {'Blow', 'FatalBlow', 'Lethal'}) or 'Backstab' in names:
        return 'Blow', 'Backstab' in names
    if names & SUMMON_EFFECTS:
        return 'Summon', False
    if 'PhysicalDamage' in names:
        return 'PhysicalDamage', False
    if is_magic and names & DAMAGE_MAGIC_EFFECTS:
        return 'MagicalDamage', False
    if 'HpDrain' in names:
        return 'HpDrain', False
    if 'Heal' in names:
        return 'Heal', False
    if operate_type == 'T':
        return 'Toggle', False
    if 'Buff' in names:
        return 'SelfBuff', False
    if names & DEBUFF_EFFECTS:
        return 'Debuff', False
    return 'SelfBuff', False


def _tier(get_level, category):
    if get_level and get_level >= 76:
        return 0
    if category in ('Blow', 'PhysicalDamage', 'MagicalDamage', 'HpDrain'):
        return 1
    if category == 'Debuff':
        return 2
    if category in ('Heal', 'Summon'):
        return 3
    return 4


def _resolve_summon(s, lvl, skills_db, summons_db):
    npc_id = None
    count = 1
    for e in (s.get('effects') or []):
        if not isinstance(e, dict):
            continue
        nm = e.get('name')
        if nm == 'Summon':
            nid = e.get('npcId')
            if isinstance(nid, list):
                nid = nid[min(lvl - 1, len(nid) - 1)] if nid else None
            npc_id = nid
        elif nm in ('SummonNpc', 'SummonPet'):
            npc_id = e.get('npcId')
            count = e.get('npcCount', 1)
    if not npc_id:
        return None
    cands = [n for n in summons_db.values() if n.get('id') == npc_id]
    if not cands:
        return None
    exact = [n for n in cands if n.get('level') == lvl]
    pick = exact[0] if exact else min(cands, key=lambda n: abs(int(n.get('level', 0)) - int(lvl)))
    npc_skills = []
    for sk in (pick.get('skills') or []):
        sname = skills_db.get(str(sk.get('id')), {}).get('name')
        npc_skills.append({'id': sk.get('id'), 'level': sk.get('level'), 'name': sname})
    return {'npcId': pick.get('id'), 'name': pick.get('name'), 'level': pick.get('level'),
            'hp': pick.get('hp'), 'mp': pick.get('mp'), 'pAtk': pick.get('pAtk'),
            'mAtk': pick.get('mAtk'), 'pDef': pick.get('pDef'), 'mDef': pick.get('mDef'),
            'atkSpd': pick.get('atkSpd'), 'runSpd': pick.get('runSpd'),
            'skills': npc_skills, 'count': count}


def build_skills(cid, cls, skills_db, summons_db, stats):
    patkspd = float(stats.get('PATKSPD') or 1.0)
    matkspd = float(stats.get('MATKSPD') or 1.0)
    patkspd = patkspd if patkspd > 0 else 1.0
    matkspd = matkspd if matkspd > 0 else 1.0
    best_lvl = {}
    best_getlvl = {}
    for sk in cls.get('skills', []):
        if sk.get('getLevel', 999) > 80:
            continue
        sid = str(sk['skillId'])
        s = skills_db.get(sid)
        if not s or s.get('operateType') not in ACTIVE_OP:
            continue
        lvl = sk['skillLevel']
        if sid not in best_lvl or lvl > best_lvl[sid]:
            best_lvl[sid] = lvl
            best_getlvl[sid] = sk.get('getLevel')
    order_list = []
    for sk in cls.get('skills', []):
        sid = str(sk['skillId'])
        if sid in best_lvl and sid not in order_list:
            order_list.append(sid)
    pool = []
    order = 0
    for sid in order_list:
        lvl = best_lvl[sid]
        s = skills_db[sid]
        name = s.get('name')
        if name in PEACEFUL_SKILLS:
            continue
        # исключить купола, комбо-скиллы, анти-нежить и мусор из пула Олимпиады
        skip_substrings = (
            'Inferno', 'Aura Symphony', 'Elemental Assault', 'Blizzard', 'Demon Wind',
            'Star Fall', 'Symbol of', 'Purification Field', 'Day of Doom', 'Gehenna',
            'Volcano', 'Raging Waves', 'Cyclone', 'Anti-Magic Armor', 'Force of Nature',
            'Magic Impulse', 'Might of Heaven', 'Turn Undead', 'Disrupt Undead',
            'Requiem', 'Quiver of', 'Summon Cursed Bones', 'Party Recall', 'Return',
            'Detect ', 'Summon Treasure Key', 'Salvation', 'Resurrection', 'Decrease Weight',
            'Fake Death', 'Field', 'Elemental Storm',
            'Siege Golem', 'Wild Hog Cannon', 'Swoop Cannon',
        )
        if any(sub in name for sub in skip_substrings):
            continue
        # оставить родные баффы классов (закрывают бафф-слоты от кансела);
        # из пула только мирное крафт/спойл/рыбалку, Power Shot не для луков и Kat только для WC
        if name == "Power Shot" and cid not in (92, 102, 109):
            continue
        if name == "Summon Kat the Cat" and cid != 96:
            continue
        using = s.get('using')
        if isinstance(using, dict):
            for k in str(using.get('kind') or '').split(','):
                k = k.strip()
                if k in WEAPON_KIND_CLASS_IDS and cid not in WEAPON_KIND_CLASS_IDS[k]:
                    continue
        effects = s.get('effects') or []
        category, back_only = _skill_category(effects, s.get('operateType'),
                                              bool(s.get('isMagic')), name)
        is_magic = bool(s.get('isMagic'))
        scale = 333.0 / (matkspd if is_magic else patkspd)
        hit = _clean_num(s.get('hitTime'))
        reuse = _clean_num(s.get('reuseDelay'))
        static_hit = _clean_num(s.get('staticHitTime'))
        static_reuse = _clean_num(s.get('staticReuse'))
        base_cast_ms = hit
        base_reuse_ms = reuse
        cast_ms = static_hit if static_hit is not None else (hit * scale if hit is not None else None)
        reuse_ms = static_reuse if static_reuse is not None else (reuse * scale if reuse is not None else None)
        mp = 0.0
        for spec in (s.get('mpConsume'), s.get('mpInitialConsume')):
            v = _num_val(spec, lvl)
            if v is not None:
                mp += v
        entry = {
            'id': int(sid), 'name': s.get('name'), 'level': lvl,
            'operateType': s.get('operateType'), 'targetType': s.get('targetType'),
            'isMagic': is_magic, 'mp': mp,
            'range': _clean_num(s.get('castRange')),
            'base_cast_ms': base_cast_ms, 'base_reuse_ms': base_reuse_ms,
            'abnormalTime': _clean_num(s.get('abnormalTime')),
            'abnormalType': resolve_abnormal(s.get("name"), s.get("abnormalType", "")),
            'power': _power_val(s.get('power'), lvl),
            'effects': effects,
            'category': category, 'back_only': back_only,
            'summon': _resolve_summon(s, lvl, skills_db, summons_db),
            'cast_ms': cast_ms, 'reuse_ms': reuse_ms,
            '_tier': _tier(best_getlvl[sid], category), '_order': order,
        }
        order += 1
        pool.append(entry)
    # боевой ЛС-нюк для хилов/саппортов с пересчётом каста/реюза от MATKSPD
    if cid in (97, 98, 105, 112):
        matkspd = float(stats.get('MATKSPD') or 333.0)
        if matkspd <= 0:
            matkspd = 333.0
        scale = 333.0 / matkspd
        pool.append({
            'id': 3132, 'name': 'Augment: Prominence', 'level': 10,
            'operateType': 'A1', 'targetType': 'ONE', 'isMagic': True, 'mp': 65,
            'range': 900, 'base_cast_ms': 4000, 'base_reuse_ms': 6000,
            'abnormalTime': 0, 'power': 110.0, 'category': 'MagicalDamage',
            'effects': [{'name': 'MagicalDamage', 'power': 110.0}],
            'cast_ms': 4000.0 * scale, 'reuse_ms': 6000.0 * scale,
            '_tier': 1, '_order': order,
        })
        order += 1
    pool.sort(key=lambda e: (e['_tier'], e['_order']))
    result = []
    for e in pool:
        e.pop('_tier', None)
        e.pop('_order', None)
        result.append(e)
    return result


def resolve_abnormal(name, raw_ab):
    """Единый abnormalType для баффов НПЦ, ЛС и селф-баффов, чтобы они заменяли друг друга."""
    if name is None:
        return (raw_ab or "").upper()
    n = str(name)
    # базовые баффы (все в верхнем регистре для совпадения с БД)
    if n == "Wind Walk":
        return "SPEED_UP"
    if n == "Haste":
        return "ATTACK_TIME_DOWN"
    if n == "Acumen":
        return "CASTING_TIME_DOWN"
    if n == "Empower":
        return "MA_UP"
    if n in ("Shield", "Greater Shield"):
        return "PD_UP"
    if n in ("Might", "Greater Might"):
        return "PA_UP"
    if n in ("Bless the Body", "Item Skill: Blessed Body"):
        return "MAX_HP_UP"
    if n in ("Bless the Soul", "Item Skill: Blessed Soul"):
        return "MAX_MP_UP"
    if n in ("Focus", "Item Skill: Focus"):
        return "CRITICAL_PROB_UP"
    if n == "Death Whisper":
        return "CRITICAL_DMG_UP"
    if n in ("Guidance", "Item Skill: Guidance"):
        return "HIT_UP"
    if n in ("Agility", "Item Skill: Agility"):
        return "AVOID_UP"
    if n == "Magic Barrier":
        return "MD_UP"
    if n == "Mental Shield":
        return "DERANGEMENT_DOWN"
    if n == "Concentration":
        return "CANCEL_PROB_DOWN"
    if n in ("Wild Magic", "Item Skill: Wild Magic"):
        return "MAGIC_CRITICAL_UP"
    if n == "Berserker Spirit":
        return "BERSERKER"
    if n in ("Prophecy of Water", "Prophecy of Fire", "Prophecy of Wind",
             "Chant of Victory", "Magnus' Chant"):
        return "COV_POF"
    if "Totem Spirit" in n:
        return "TOTEM"
    return (raw_ab or "").upper()


def main():
    db = json.load(open(DB_PATH, encoding='utf-8'))
    classes, skills, summons = db['classes'], db['skills'], db['summons']
    out = {'LEVEL': LEVEL, 'classes': {}, 'oly_buff_pool': {}}
    for cid in range(88, 119):
        cls = classes[str(cid)]
        preset = PRESETS[CLASS_ARCHETYPE[cid]]
        profile = build_class(cid, cls, skills, preset)
        profile['skills'] = build_skills(cid, cls, skills, summons, profile['unbuffed_stats'])
        out['classes'][str(cid)] = profile
    for sid, lvl in BUFFS:
        out['oly_buff_pool'][sid] = export_buff(sid, lvl, skills)
    # ЛС-баффы с посохов (доступны всем классам на пре-баффе)
    _LS_BUFFS = {
        '3141': ('Augment: Blessed Body', [{'name': 'Buff', 'op': 'mul', 'stat': 'maxHp', 'value': 1.35}]),
        '3140': ('Augment: Focus', [{'name': 'Buff', 'op': 'mul', 'stat': 'critRate', 'value': 1.30}]),
        '3153': ('Augment: Mental Shield', [{'name': 'Buff', 'op': 'add', 'stat': 'mentalRes', 'value': 50.0}]),
    }
    for _sid, (_name, _effs) in _LS_BUFFS.items():
        out['oly_buff_pool'][_sid] = {
            'id': int(_sid), 'name': _name, 'level': 1,
            'operateType': 'A1', 'abnormalType': resolve_abnormal(_name, None), 'abnormalTime': 0,
            'effects': _effs, 'tables': {},
        }

    sa_sticks = [{'id': 9001, 'name': 'SA: Bless the Body', 'level': 5, 'operateType': 'A2', 'targetType': 'SELF', 'isMagic': True, 'mp': 30.0, 'range': None, 'base_cast_ms': 1500, 'base_reuse_ms': 6000, 'abnormalTime': 1200, 'abnormalType': 'MAX_HP_UP', 'power': None, 'effects': [{'name': 'Buff', 'stat': 'max_hp', 'op': 'mul', 'value': 1.35}], 'category': 'Buff', 'back_only': False, 'summon': None, 'cast_ms': 1000.0, 'reuse_ms': 4000.0}, {'id': 9002, 'name': 'SA: Mental Shield', 'level': 4, 'operateType': 'A2', 'targetType': 'SELF', 'isMagic': True, 'mp': 30.0, 'range': None, 'base_cast_ms': 1500, 'base_reuse_ms': 6000, 'abnormalTime': 1200, 'abnormalType': 'DERANGEMENT_DOWN', 'power': None, 'effects': [{'name': 'Buff', 'stat': 'mentalRes', 'op': 'add', 'value': 50.0}], 'category': 'Buff', 'back_only': False, 'summon': None, 'cast_ms': 1000.0, 'reuse_ms': 4000.0}, {'id': 9003, 'name': 'SA: Focus', 'level': 3, 'operateType': 'A2', 'targetType': 'SELF', 'isMagic': True, 'mp': 30.0, 'range': None, 'base_cast_ms': 1500, 'base_reuse_ms': 6000, 'abnormalTime': 1200, 'abnormalType': 'CRITICAL_PROB_UP', 'power': None, 'effects': [{'name': 'Buff', 'stat': 'crit_rate', 'op': 'mul', 'value': 1.3}], 'category': 'Buff', 'back_only': False, 'summon': None, 'cast_ms': 1000.0, 'reuse_ms': 4000.0}]
    for cdata in out['classes'].values():
        ex = {str(s.get('name', '')) for s in cdata['skills']}
        for st_sk in sa_sticks:
            if st_sk['name'] not in ex:
                cdata['skills'].append(dict(st_sk))
    with open(OUT_PATH, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print('saved %s | classes: %d | buffs: %d' % (OUT_PATH, len(out['classes']),
                                                    len(out['oly_buff_pool'])))

    # консоль: статистика всех 31 классов из olymp_full.json (одна строка на класс)
    with open(OUT_PATH, encoding='utf-8') as f:
        saved = json.load(f)['classes']

    def _fmt(v):
        if isinstance(v, float) and v == int(v):
            return str(int(v))
        return str(v) if not isinstance(v, float) else format(round(v, 2), '.2f').rstrip('0').rstrip('.')

    max_sk = 0
    for cid in range(88, 119):
        c = saved[str(cid)]
        s = c['unbuffed_stats']
        nsk = len(c.get('skills', []))
        max_sk = max(max_sk, nsk)
        print(cid, c['name'], 'skills', nsk, 'HP', _fmt(s['HP']), 'CP', _fmt(s['CP']), 'MP', _fmt(s['MP']),
              'PATK', _fmt(s['PATK']), 'MATK', _fmt(s['MATK']),
              'PDEF', _fmt(s['PDEF']), 'MDEF', _fmt(s['MDEF']),
              'PATKSPD', _fmt(s['PATKSPD']), 'MATKSPD', _fmt(s['MATKSPD']), 'MOVESP', _fmt(s['MOVESP']))
    print('MAX_SKILLS', max_sk)

    for cid in (95, 93, 113):
        c = saved[str(cid)]
        print('=== class %s %s | skills: %d' % (cid, c['name'], len(c['skills'])))
        for sk in c['skills']:
            tag = sk['category'] + (' (back)' if sk.get('back_only') else '')
            print('  %-26s cast_ms=%s reuse_ms=%s type=%s lvl=%s' % (
                sk['name'], _fmt(sk.get('cast_ms')), _fmt(sk.get('reuse_ms')), tag, sk['level']))


    for cid in (99, 105):
        c = saved[str(cid)]
        print('=== class %s %s | skills:' % (cid, c['name']))
        for sk in c.get('skills', []):
            print('  %s (lvl %s)' % (sk['name'], sk['level']))

def apply_all(base, mods):
    v = base
    for op, val in mods:
        if op in ('mul', 'basemul'):
            v *= val
    for op, val in mods:
        if op == 'add':
            v += val
    for op, val in mods:
        if op == 'sub':
            v -= val
    return v

if __name__ == '__main__':
    main()
