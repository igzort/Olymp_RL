from env.constants import ARCHETYPE_PRIO, BUFF_IDS, NPC_BUFF_MAX

def draft_pick(env, u):
        is_script_bot = (u is env.enemy) and (not getattr(env, "use_self_play", False))
        if not is_script_bot:
            prio = ARCHETYPE_PRIO.get(u.archetype.split("_")[0], ARCHETYPE_PRIO["MAGE"])
            for b_idx in prio:
                if b_idx not in u.drafted_buffs:
                    return b_idx
            return None

        opp = env.agent if u is env.enemy else env.enemy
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
            want = ["1085", "1059", "1048", "1078", def_id]
        elif uname == "Eva's Saint":
            want = ["1085", "1059", "1036", "1048", "1045"]
        elif uname == "Shillien Saint":
            want = ["1085", "1036", "1045", "1048", "1040"]
        elif uname == "Hierophant":
            want = ["1059", "1085", "1036", "1045", "1040"]
        elif uname in ("Archmage", "Soultaker", "Mystic Muse", "Storm Screamer"):
            want = ["1085", "1059", "1204", "1048", def_id]
        elif uname in ("Dominator", "Doomcryer", "Arcana Lord", "Elemental Master", "Spectral Master"):
            want = ["1085", "1059", "1204", "1036", "1040"]
        elif uname == "Spectral Dancer":
            want = ["1204", "1086", def_id, "1242", "1240"]
        elif uname == "Sword Muse":
            want = ["1204", "1086", def_id, "1242", "1085"]
        elif uname in ("Adventurer", "Wind Rider", "Ghost Hunter"):
            want = ["1242", "1086", "1204", "1068", "1048"]
        else:
            want = ["1242", "1086", "1204", "1068", def_id]

        id_to_idx = {str(bid): idx for idx, bid in enumerate(BUFF_IDS)}
        for bid in want:
            b_idx = id_to_idx.get(bid)
            if b_idx is not None and b_idx not in u.drafted_buffs:
                return b_idx
        return None

