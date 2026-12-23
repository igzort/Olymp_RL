import os, re, json, xml.etree.ElementTree as ET

ROOT = r"C:\L2SinglePlayer\server\game\data\stats"
OUT = r"c:\python projects\olymp_rl\interlude_db.json"


def num(v):
    try:
        return int(v)
    except Exception:
        try:
            return float(v)
        except Exception:
            return v


def tbl(text):
    return [num(x) for x in (text or "").split() if x]


# ---------- 1. players/templates/**/*.xml ----------
templates = {}
for dp, _, fs in os.walk(os.path.join(ROOT, "players", "templates")):
    for f in fs:
        if not f.endswith(".xml"):
            continue
        r = ET.parse(os.path.join(dp, f)).getroot()
        cid = None
        base = {}
        hpmp = []
        for c in r:
            if c.tag == "classId":
                cid = int(c.text.strip())
            elif c.tag == "staticData":
                for sd in c:
                    if list(sd):
                        base[sd.tag] = {ch.tag: num(ch.text.strip() if ch.text else None) for ch in sd}
                    elif sd.text:
                        base[sd.tag] = num(sd.text.strip())
            elif c.tag == "lvlUpgainData":
                for lv in c:
                    row = {"level": int(lv.attrib.get("val", 0))}
                    row.update({ch.tag: num(ch.text.strip() if ch.text else None) for ch in lv})
                    hpmp.append(row)

        if cid is not None:
            templates[cid] = {"base": base, "hpmp": hpmp}


# ---------- 2. players/skillTrees/**/*.xml ----------
stree = {}
for dp, _, fs in os.walk(os.path.join(ROOT, "players", "skillTrees")):
    for f in fs:
        if not f.endswith(".xml"):
            continue
        path = os.path.join(dp, f)
        with open(path, encoding="utf-8") as fh:
            content = fh.read()
        r = ET.fromstring(content)
        name = None
        m = re.search(r"<!--\s*([^\-]+?)\s*-->", content)
        if m:
            name = m.group(1).strip()
        for st in r.findall("skillTree"):
            if "classId" not in st.attrib:
                continue
            cid = int(st.attrib["classId"])
            pid = int(st.attrib["parentClassId"]) if "parentClassId" in st.attrib else None
            skills = [(int(s.attrib["skillId"]), int(s.attrib["skillLevel"]), int(s.attrib["getLevel"]))
                      for s in st.findall("skill")]
            stree[cid] = {"name": name, "parentClassId": pid, "skills": skills}


# classList.xml fallback for name / parentClassId
cl = ET.parse(os.path.join(ROOT, "players", "classList.xml")).getroot()
classInfo = {}
for c in cl.findall("class"):
    cid = int(c.attrib["classId"])
    classInfo[cid] = {"name": c.attrib.get("name"),
                      "parentClassId": int(c.attrib["parentClassId"]) if "parentClassId" in c.attrib else None}

for cid, info in stree.items():
    if not info["name"] and cid in classInfo:
        info["name"] = classInfo[cid]["name"]
    if info["parentClassId"] is None and cid in classInfo:
        info["parentClassId"] = classInfo[cid]["parentClassId"]


# ---------- 3. merge full skill tree by parentClassId chain ----------
def full_tree(cid):
    out, seen, cur = [], set(), cid
    while cur is not None:
        node = stree.get(cur)
        if node:
            for s in node["skills"]:
                if s not in seen:
                    seen.add(s)
                    out.append(s)
            cur = node["parentClassId"]
        else:
            break
    return out


classes = {}
for cid in stree:
    t = templates.get(cid, {"base": {}, "hpmp": []})
    info = stree[cid]
    classes[str(cid)] = {
        "classId": cid,
        "name": info["name"],
        "parentClassId": info["parentClassId"],
        "base": t["base"],
        "hpmp": t["hpmp"],
        "skills": [{"skillId": a, "skillLevel": b, "getLevel": c} for a, b, c in full_tree(cid)],
    }


# ---------- 4. skills/*.xml ----------
skills = {}
summon_npcs = set()
for dp, _, fs in os.walk(os.path.join(ROOT, "skills")):
    for f in fs:
        if not f.endswith(".xml"):
            continue
        r = ET.parse(os.path.join(dp, f)).getroot()

        for sk in r.findall("skill"):
            sid = int(sk.attrib["id"])
            levels = int(sk.attrib["levels"])
            name = sk.attrib.get("name", "")

            tables = {}
            for tb in sk.findall("table"):
                tables[tb.attrib["name"].lstrip("#")] = tbl(tb.text)

            def resolve(val):
                if isinstance(val, str):
                    s = val.strip()
                    if s.startswith("#"):
                        return tables.get(s.lstrip("#"), [])
                    return num(s) if s else None
                return val

            effs = []
            ef = sk.find("effects")
            if ef is not None:
                for e in ef.findall("effect"):
                    eobj = {"name": e.attrib.get("name")}
                    for ch in e:
                        if list(ch):
                            entry = dict(ch.attrib)
                            for sub in ch:
                                entry[sub.tag] = {"value": resolve(sub.text.strip() if sub.text else None), **sub.attrib}
                            eobj[ch.tag] = entry
                        else:
                            v = ch.text.strip() if ch.text else None
                            val = resolve(v) if (isinstance(v, str) and v.startswith("#")) else num(v)
                            if ch.attrib:
                                eobj[ch.tag] = {**ch.attrib, "value": val}
                            else:
                                eobj[ch.tag] = val
                    if eobj["name"] == "Summon":
                        for key in ("npcId", "npcIds", "enchNpcIds"):
                            val = eobj.get(key)
                            if isinstance(val, int):
                                summon_npcs.add(val)
                            elif isinstance(val, list):
                                summon_npcs.update(int(x) for x in val)
                    effs.append(eobj)

            sk_power = resolve(sk.findtext("power"))
            if sk_power is None or sk_power == []:
                for eobj in effs:
                    if isinstance(eobj.get("power"), (int, float, list)) and eobj.get("power") != []:
                        sk_power = eobj["power"]
                        break

            skills[str(sid)] = {
                "id": sid, "name": name, "levels": levels,
                "operateType": (sk.findtext("operateType") or "").strip() or None,
                "targetType": (sk.findtext("targetType") or "").strip() or None,
                "isMagic": (sk.findtext("isMagic") or "0") == "1",
                "castRange": num(sk.findtext("castRange")) if sk.findtext("castRange") else None,
                "hitTime": num(sk.findtext("hitTime")) if sk.findtext("hitTime") else None,
                "reuseDelay": num(sk.findtext("reuseDelay")) if sk.findtext("reuseDelay") else None,
                "abnormalTime": num(sk.findtext("abnormalTime")) if sk.findtext("abnormalTime") else None,
                "abnormalType": (sk.findtext("abnormalType") or "").strip() or None,
                "power": sk_power,
                "tables": tables,
                "effects": effs,
                "mpConsume": resolve(sk.findtext("mpConsume")),
                "mpInitialConsume": resolve(sk.findtext("mpInitialConsume")),
                "magicLevel": resolve(sk.findtext("magicLevel")),
            }


# ---------- 5. npcs/*.xml (only Summon-referenced) ----------
summons = {}
for dp, _, fs in os.walk(os.path.join(ROOT, "npcs")):
    for f in fs:
        if not f.endswith(".xml"):
            continue
        r = ET.parse(os.path.join(dp, f)).getroot()
        for npc in r.findall("npc"):
            nid = int(npc.attrib["id"])
            if nid not in summon_npcs:
                continue
            st = npc.find("stats")
            if st is None:
                continue
            vitals = st.find("vitals")
            attack = st.find("attack")
            defence = st.find("defence")
            speed = st.find("speed")
            run = speed.find("run") if speed is not None else None
            summons[str(nid)] = {
                "id": nid, "name": npc.attrib.get("name"),
                "level": int(npc.attrib.get("level", 0)),
                "hp": num(vitals.attrib.get("hp")) if vitals is not None else None,
                "mp": num(vitals.attrib.get("mp")) if vitals is not None else None,
                "pAtk": num(attack.attrib.get("physical")) if attack is not None else None,
                "mAtk": num(attack.attrib.get("magical")) if attack is not None else None,
                "pDef": num(defence.attrib.get("physical")) if defence is not None else None,
                "mDef": num(defence.attrib.get("magical")) if defence is not None else None,
                "atkSpd": num(attack.attrib.get("attackSpeed")) if attack is not None else None,
                "runSpd": num(run.attrib.get("ground")) if run is not None else None,
                "skills": [
                    {"id": int(s.attrib["id"]), "level": int(s.attrib["level"])}
                    for container in (npc.find("skillList"), npc.find("parameters"))
                    if container is not None
                    for s in container.findall("skill")
                ],
            }


db = {"classes": classes, "skills": skills, "summons": summons}
with open(OUT, "w", encoding="utf-8") as fh:
    json.dump(db, fh, ensure_ascii=False, indent=1)

print(f"classes={len(classes)} skills={len(skills)} summons={len(summons)}")
print(f"triple_slash_power={skills.get('1', {}).get('power')}")
print(f"prominence_power={skills.get('1230', {}).get('power')}")
print(f"gbh_power={skills.get('1218', {}).get('power')}")
