import argparse, json, math, os, tempfile
import torch
os.chdir(os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pygame
from arena_env import OlympArenaEnv, OLY_CLASSES, COLS, R_COL, R_A, ARENA_W, ARENA_H
from env.formulas import _calc_regen, _stat_bonus
from sb3_contrib import MaskablePPO

pygame.init()
W, H = 1320, 820            # ширина окна увеличена под две боковые панели
cx_offset = 270             # ширина каждой боковой колонки (левая и правая)
screen = pygame.display.set_mode((W, H))
pygame.display.set_caption("Olymp Arena — Self-Play RL")
font = pygame.font.SysFont("consolas", 17)
small = pygame.font.SysFont("consolas", 14)
SCALE = 0.55                # фиксированный масштаб: круг арены R_A=600 между панелями
CX, CY = W // 2, H // 2     # арена по центру экрана, по 270 px колонок по бокам


def to_scr(x, y):
    return int(CX + x * SCALE), int(CY - y * SCALE)


def bar(sx, sy, pct, color, dy=0, w=44, h=6):
    x0 = sx - w // 2
    pygame.draw.rect(screen, (35, 35, 45), (x0, sy + dy, w, h))
    pygame.draw.rect(screen, color, (x0, sy + dy, max(0, int(w * pct)), h))


EFFECTS = ("stun", "root", "silence", "ud", "gloom", "slow", "tp",
           "fear", "anchor", "dash", "ue", "zealot", "frenzy", "angelic", "mirage")

POSITIVE = {"ud", "ue", "zealot", "frenzy", "dash", "mirage", "tp", "angelic"}
NEGATIVE = {"sleep", "root", "stun", "silence", "fear", "anchor", "paralyze", "mute", "confuse", "bleed", "poison"}
EFF_SQ = 14
EFF_PAD = 4
EFF_COLS = 10
EFF_CELL = EFF_SQ + EFF_PAD
EFF_GREEN = (50, 200, 90)
EFF_RED = (220, 60, 60)
EFF_SONG_DANCE = (230, 195, 45)

# отслеживание последних скиллов в watch.py (сбрасывается при новом раунде в main)
RECENT_SKILLS = {}   # id(u) -> list[str]
PREV_STATE = {}      # id(u) -> (cast, tuple(cd))
PREV_DMG = {}        # id(u) -> damage_dealt на момент старта каста


def _buff_name(b_idx):
    """Название баффа по индексу из u.drafted_buffs (OLY_BUFF_POOL / BUFF_IDS)."""
    try:
        import arena_env as _ae
        ids = getattr(_ae, "BUFF_IDS", None)
        pool = getattr(_ae, "OLY_BUFF_POOL", None)
        if ids and pool and 0 <= b_idx < len(ids):
            return pool[ids[b_idx]].get("name", f"buff{b_idx}")
    except Exception:
        pass
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "olymp_full.json")
        with open(path, encoding="utf-8") as f:
            db = json.load(f)
        pool = db.get("oly_buff_pool", {})
        ids = list(pool.keys())
        if 0 <= b_idx < len(ids):
            return pool[ids[b_idx]].get("name", f"buff{b_idx}")
    except Exception:
        pass
    return f"buff{b_idx}"


def draw_tooltip(tx, ty, name, seconds):
    """Всплывающая подсказку поверх всего с тёмным фоном и рамкой."""
    if seconds is None:
        label = f"{name} (permanent)"
    else:
        label = f"{name} — {seconds:.1f}s"
    surf = small.render(label, True, (240, 240, 240))
    tw, th = surf.get_width() + 10, surf.get_height() + 8
    x = min(max(tx + 12, 10), W - tw - 10)
    y = min(max(ty + 12, 10), H - th - 10)
    pygame.draw.rect(screen, (25, 28, 38), (x, y, tw, th))
    pygame.draw.rect(screen, (180, 180, 190), (x, y, tw, th), 2)
    screen.blit(surf, (x + 5, y + 4))


def _skill_name(u, i):
    skills = getattr(u, "skills", [])
    if 0 <= i < len(skills):
        return skills[i].get("name", f"SK{i}")
    return f"SK{i}"

def draw_stats_drawer(rect, u, border_col):
    bg = pygame.Surface((rect.w, rect.h), pygame.SRCALPHA)
    bg.fill((22, 26, 34, 244))
    screen.blit(bg, (rect.x, rect.y))
    pygame.draw.rect(screen, border_col, rect, 2)

    title = f"{u.name} [{u.archetype}]  Lvl {getattr(u, 'level', 80)}"
    screen.blit(font.render(title, True, border_col), (rect.x + 10, rect.y + 7))
    pygame.draw.line(screen, (60, 68, 84), (rect.x + 8, rect.y + 28), (rect.right - 8, rect.y + 28), 1)

    st_raw = OLY_CLASSES.get(str(getattr(u, "cid", "")), {}).get("unbuffed_stats", {})
    s_str = int(getattr(u, "str", st_raw.get("STR", 0)))
    s_dex = int(getattr(u, "dex", st_raw.get("DEX", 0)))
    s_con = int(getattr(u, "con", st_raw.get("CON", 0)))
    s_int = int(getattr(u, "int", st_raw.get("INT", 0)))
    s_wit = int(getattr(u, "wit", st_raw.get("WIT", 0)))
    s_men = int(getattr(u, "men", st_raw.get("MEN", 0)))

    sh_rate = (float(getattr(u, "shield_rate", 0.0)) * _stat_bonus(None, s_dex, "DEX")) if getattr(u, "has_shield", False) else 0.0
    sh_def = int(getattr(u, "shield_def", 0)) if getattr(u, "has_shield", False) else 0
    _pt = getattr(u, "passive_traits", {}) or {}
    _bt = getattr(u, "buff_traits", {}) or {}
    _m_res = (1.0 - (1.0 - _pt.get("DERANGEMENT", 0.0) / 100.0) * (1.0 - _bt.get("DERANGEMENT", 0.0) / 100.0) * (1.0 - getattr(u, "mentalRes", 0.0) / 100.0)) * 100.0
    _s_res = (1.0 - (1.0 - _pt.get("SHOCK", 0.0) / 100.0) * (1.0 - _bt.get("SHOCK", 0.0) / 100.0)) * 100.0
    _cd_mult = float(getattr(u, "crit_dmg_mult", 1.0))
    _cd_add = float(getattr(u, "crit_dmg_add", 0.0))
    _vamp = float(getattr(u, "vampiric_pct", 0.0))
    _refl = float(getattr(u, "reflect_pct", 0.0))

    left_rows = [
        ("P.Atk", f"{u.eff_p_atk():.0f}"),
        ("M.Atk", f"{u.m_atk:.0f}"),
        ("P.Def", f"{u.eff_p_def():.0f}"),
        ("M.Def", f"{u.eff_m_def():.0f}"),
        ("Atk.Spd", f"{u.atk_spd:.0f}"),
        ("Cast.Spd", f"{u.m_atk_spd:.0f}"),
        ("Speed", f"{u.eff_speed():.0f}"),
        ("Range", f"{u.auto_range:.0f}"),
        ("Crit.Rate", f"{min(500.0, getattr(u, 'crit_rate', 0.0)):.0f}"),
        ("Crit.Dmg", f"x{_cd_mult:.2f} +{_cd_add:.0f}"),
        ("Vamp/Refl", f"{_vamp:.0f}% / {_refl:.0f}%"),
    ]
    right_rows = [
        ("M.Crit", f"{getattr(u, 'mcrit_rate', 0.0) / 10.0:.1f}%"),
        ("Accuracy", f"{getattr(u, 'accuracy', 0.0):.0f}"),
        ("Evasion", f"{u.eff_evasion():.0f}"),
        ("Shld.Rate", f"{sh_rate:.0f}%" if sh_rate > 0 else "-"),
        ("Shld.Def", f"{sh_def}" if sh_def > 0 else "-"),
        ("Mental Res", f"{_m_res:.0f}%"),
        ("Stun Res", f"{_s_res:.0f}%"),
        ("STR/DEX/CON", f"{s_str}/{s_dex}/{s_con}"),
        ("INT/WIT/MEN", f"{s_int}/{s_wit}/{s_men}"),
        ("Regen H/M/C", f"{_calc_regen(None, u, 'HP') / 3.0:.1f}/{_calc_regen(None, u, 'MP') / 3.0:.1f}/{_calc_regen(None, u, 'CP') / 3.0:.1f}"),
    ]

    col_w = (rect.w - 24) // 2
    for idx, (k, v) in enumerate(left_rows):
        ry = rect.y + 34 + idx * 21
        screen.blit(small.render(f"{k}:", True, (165, 175, 195)), (rect.x + 10, ry))
        vt = small.render(v, True, (240, 244, 250))
        screen.blit(vt, (rect.x + 10 + col_w - 8 - vt.get_width(), ry))

    rx0 = rect.x + 14 + col_w
    pygame.draw.line(screen, (50, 56, 70), (rx0 - 6, rect.y + 32), (rx0 - 6, rect.bottom - 8), 1)
    for idx, (k, v) in enumerate(right_rows):
        ry = rect.y + 34 + idx * 21
        screen.blit(small.render(f"{k}:", True, (165, 175, 195)), (rx0, ry))
        vt = small.render(v, True, (240, 244, 250))
        screen.blit(vt, (rect.right - 10 - vt.get_width(), ry))


def draw_panel(x0, u, other, color, wins, timer_left, t_ms, hover_sink=None, env=None):
    """Боковая информационная панель для одного бойца."""
    pw = 270
    xc = x0 + pw // 2
    # фон колонки
    pygame.draw.rect(screen, (30, 34, 44), (x0, 0, pw, H))
    pygame.draw.rect(screen, (60, 66, 82), (x0, 0, pw, H), 2)

    def text(s, yy, f=small, c=(235, 235, 235)):
        surf = f.render(s, True, c)
        screen.blit(surf, (xc - surf.get_width() // 2, yy))
        return surf.get_height()

    def eff_grid(yy, items, label=True):
        """Сетка цветных квадратиков эффектов (и подпись 'Эффекты:')."""
        mx, my = pygame.mouse.get_pos()
        if items and label:
            text("Эффекты:", yy, small, (200, 200, 100)); yy += 14
        rows = (len(items) + EFF_COLS - 1) // EFF_COLS
        for idx, (colr, nm, secs) in enumerate(items):
            r = idx // EFF_COLS
            c = idx % EFF_COLS
            sx2 = x0 + EFF_PAD + c * EFF_CELL
            sy2 = yy + r * EFF_CELL
            rect = pygame.Rect(sx2, sy2, EFF_SQ, EFF_SQ)
            hovered = rect.collidepoint(mx, my)
            pygame.draw.rect(screen, colr, rect)
            if hovered:
                pygame.draw.rect(screen, (255, 255, 255), rect, 2)
                if hover_sink is not None:
                    disp = nm
                    lv = next((s.get("level") for s in getattr(u, "skills", []) if s.get("name") == nm), None)
                    if lv is None:
                        pool = getattr(__import__("sys").modules.get("arena_env"), "OLY_BUFF_POOL", {})
                        lv = next((v.get("level") for v in pool.values() if isinstance(v, dict) and v.get("name") == nm), None)
                    if lv is not None:
                        disp = f"{nm} {lv}"
                    hover_sink.append((sx2 + EFF_SQ // 2, sy2 + EFF_SQ // 2, disp, secs))
        if items:
            yy += rows * EFF_CELL + 6
        else:
            yy += 6
        return yy

    # безопасное получение полей Unit через getattr
    name = getattr(u, "name", "?")
    archetype = getattr(u, "archetype", "")
    hp = getattr(u, "hp", 0.0); max_hp = getattr(u, "max_hp", 1.0)
    mp = getattr(u, "mp", 0.0); max_mp = getattr(u, "max_mp", 1.0)
    cp = getattr(u, "cp", 0.0); max_cp = getattr(u, "max_cp", 1.0)
    dmg_dealt = getattr(u, "damage_dealt", 0.0)
    dmg_taken = getattr(other, "damage_dealt", 0.0)
    cast = getattr(u, "cast", None)
    cd = getattr(u, "cd", [])
    skills = getattr(u, "skills", [])
    drafted = getattr(u, "drafted_buffs", [])
    buffs = getattr(u, "buffs", [])
    debuffs = getattr(u, "debuffs", [])

    yy = 14
    text(f"{name}", yy, font, color); yy += 22
    if archetype:
        text(f"[{archetype}]", yy, small, (180, 180, 180)); yy += 16
    text(f"Побед: {wins}", yy); yy += 18
    if x0 == 0:
        text("[RL]", yy, small, (110, 220, 255))
    else:
        text("[SELF-PLAY]" if getattr(env, "use_self_play", False) else "[SCRIPT AI]", yy, small, (255, 200, 100))
    yy += 18
    _tgt = getattr(u, "target", None)
    _t_map = {None: ("Таргет: —", (150, 150, 150)), "SELF": ("Таргет: Себя", (120, 220, 120)), "PET": ("Таргет: Саммон", (190, 130, 255)), "ENEMY": ("Таргет: Враг", (240, 120, 120))}
    _t_lbl, _t_col = _t_map.get(_tgt, (f"Таргет: {_tgt}", (200, 200, 200)))
    text(_t_lbl, yy, small, _t_col); yy += 18
    text(f"Осталось сек: {max(0.0, timer_left):.1f}", yy, small, (255, 220, 120)); yy += 22
    acd = getattr(u, "auto_cd", 0.0)
    if getattr(u, "auto_range", 0) >= 800 and acd > 0:
        acd_max = max(float(getattr(u, "auto_cd_max", 1000.0)), 1.0)
        bp = max(0.0, min(1.0, acd / acd_max))
        bx = xc - 60
        pygame.draw.rect(screen, (45, 25, 25), (bx, yy, 120, 6))
        pygame.draw.rect(screen, (230, 65, 65), (bx, yy, int(120 * bp), 6))
        yy += 11
    text("---", yy, small, (120, 120, 120)); yy += 16

    # CP / HP / MP — широкие цветные полоски (w=240, h=18) с белым текстом по центру внутри
    bar(xc, yy, min(1.0, cp / max(max_cp, 0.001)), (240, 220, 60), w=240, h=18)
    _lbl = small.render(f"CP: {cp:.0f}/{max_cp:.0f}", True, (255, 255, 255))
    screen.blit(_lbl, (xc - _lbl.get_width() // 2, yy + 2))
    yy += 24
    bar(xc, yy, min(1.0, hp / max(max_hp, 0.001)), (220, 90, 90), w=240, h=18)
    _lbl = small.render(f"HP: {hp:.0f}/{max_hp:.0f}", True, (255, 255, 255))
    screen.blit(_lbl, (xc - _lbl.get_width() // 2, yy + 2))
    yy += 24
    bar(xc, yy, min(1.0, mp / max(max_mp, 0.001)), (110, 130, 255), w=240, h=18)
    _lbl = small.render(f"MP: {mp:.0f}/{max_mp:.0f}", True, (255, 255, 255))
    screen.blit(_lbl, (xc - _lbl.get_width() // 2, yy + 2))
    yy += 24

    # --- Эффекты персонажа сразу под MP ---
    eff_items = []  # (color, name, seconds|None)
    # 1) Обычные активные баффы — зелёные (без песен/танцев)
    for k in EFFECTS:
        t = getattr(u, k, 0)
        if t > 0 and k in POSITIVE:
            eff_items.append((EFF_GREEN, k, t / 1000.0))
    deb_keys = getattr(u, "active_debuffs", {})
    for nm, rem_ms in getattr(u, "active_buffs", {}).items():
        if rem_ms > 0 and "Song of " not in nm and "Dance of " not in nm and nm not in deb_keys:
            eff_items.append((EFF_GREEN, nm, rem_ms / 1000.0))
    # 2) Активные песни и танцы — жёлтые
    for nm, rem_ms in getattr(u, "active_buffs", {}).items():
        if rem_ms > 0 and ("Song of " in nm or "Dance of " in nm):
            eff_items.append((EFF_SONG_DANCE, nm, rem_ms / 1000.0))
    # 3) Активные дебаффы — красные
    for k in EFFECTS:
        t = getattr(u, k, 0)
        if t > 0 and k in NEGATIVE:
            eff_items.append((EFF_RED, k, t / 1000.0))
    for nm, rem_ms in getattr(u, "active_debuffs", {}).items():
        if rem_ms > 0:
            eff_items.append((EFF_RED, nm, rem_ms / 1000.0))
    # 4) Тогглы — синие, строго в самом конце
    cstates = getattr(u, "cubic_states", {})
    for nm in getattr(u, "active_cubics", set()):
        st = cstates.get(nm)
        sec = (st["rem_ms"] / 1000.0) if st else None
        eff_items.append(((185, 85, 245), nm, sec))
    for nm in getattr(u, "active_toggles", set()):
        eff_items.append(((60, 140, 255), nm, None))
    yy = eff_grid(yy, eff_items)

    # Полоска HP саммона и его эффекты
    pet_hp = getattr(u, "pet_hp", 0)
    pet_max_hp = getattr(u, "pet_max_hp", 1.0)
    if pet_hp > 0:
        bar(xc, yy, pet_hp / max(pet_max_hp, 0.001), (180, 90, 240), w=240, h=18)
        pet_name = getattr(u, "pet_name", None) or getattr(getattr(u, "pet", None), "name", "Саммон")
        if isinstance(pet_name, str):
            if pet_name.startswith("Summon "):
                pet_name = pet_name[7:]
            pet_name = pet_name[:16]
        _lbl = small.render(f"{pet_name}: {int(pet_hp)}/{int(pet_max_hp)}", True, (255, 255, 255))
        screen.blit(_lbl, (xc - _lbl.get_width() // 2, yy + 2))
        yy += 24
        # Эффекты саммона: баффы пета (или баффы хозяина, если продублированы) + дебаффы пета
        pet = getattr(u, "pet", None)
        pet_buffs = getattr(pet, "active_buffs", None) if pet is not None else None
        if pet_buffs is None:
            pet_buffs = {}
        pet_debuffs = getattr(pet, "active_debuffs", None) if pet is not None else None
        if pet_debuffs is None:
            pet_debuffs = {}
        peff = []
        for nm, rem_ms in pet_buffs.items():
            if rem_ms <= 0:
                continue
            if "Song of " in nm or "Dance of " in nm:
                peff.append((EFF_SONG_DANCE, nm, rem_ms / 1000.0))
            else:
                peff.append((EFF_GREEN, nm, rem_ms / 1000.0))
        for nm, rem_ms in pet_debuffs.items():
            if rem_ms > 0:
                peff.append((EFF_RED, nm, rem_ms / 1000.0))
        yy = eff_grid(yy, peff, label=False)

    text(f"Нанесено: {int(round(u.damage_dealt))}", yy, small, (120, 220, 120)); yy += 15
    text(f"Получено: {int(round(other.damage_dealt))}", yy, small, (220, 120, 120)); yy += 22

    text("---", yy, small, (120, 120, 120)); yy += 16

    # текущий каст
    if cast:
        i, end = cast
        cname = _skill_name(u, i)
        cast_ms = getattr(u, "cast_dur_ms", 0) or (skills[i].get("cast_ms", 1) if 0 <= i < len(skills) else 1)
        p = 1.0 - max(0.0, end - t_ms) / max(cast_ms or 100, 1)
        p = max(0.0, min(1.0, p))
        text(f"Каст: {cname}", yy, small, (240, 220, 90)); yy += 15
        # прогресс-бар каста
        bx = xc - 60
        pygame.draw.rect(screen, (35, 35, 45), (bx, yy, 120, 7))
        pygame.draw.rect(screen, (240, 220, 90), (bx, yy, int(120 * p), 7))
        yy += 20
    else:
        text("Каст: —", yy, small, (150, 150, 150)); yy += 18
    text("---", yy, small, (120, 120, 120)); yy += 16

    # кулдауны (до 3 строк)
    cd_list = []
    for idx, c in enumerate(cd):
        if c > 0:
            cd_list.append((_skill_name(u, idx), c / 1000.0))
    if cd_list:
        text("Кулдауны:", yy, small, (110, 200, 245)); yy += 14
        for nm, rem in cd_list[:3]:
            text(f"  {nm}: {rem:.1f}s", yy, small, (110, 200, 245)); yy += 14
    else:
        text("Кулдаунов нет", yy, small, (150, 150, 150)); yy += 14

    # автоатаки (последние 4)
    attacks = getattr(u, "last_attacks", [])
    text("Автоатаки (4):", yy, small, (180, 220, 180)); yy += 14
    if attacks:
        for atk in attacks[-4:]:
            text(f"  {atk}", yy, small, (200, 200, 200)); yy += 14
    else:
        text("  —", yy, small, (150, 150, 150)); yy += 14

    # хилы (последние 4)
    heals = getattr(u, "last_heals", [])
    text("Хилы (4):", yy, small, (120, 220, 120)); yy += 14
    if heals:
        for h in heals[-4:]:
            text(f"  {h}", yy, small, (180, 240, 180)); yy += 14
    else:
        text("  —", yy, small, (150, 150, 150)); yy += 14
    yy += 6

    clogs = getattr(u, "cubic_logs", [])
    text("Кубики (3):", yy, small, (195, 110, 255)); yy += 14
    if clogs:
        for cl in clogs[-3:]:
            text(f"  {cl}", yy, small, (220, 175, 255)); yy += 14
    else:
        text("  -", yy, small, (150, 150, 150)); yy += 14
    yy += 6

    # --- блок "Последние 10 скиллов" в нижней части панели ---
    skill_y = H - 185
    if yy < skill_y:
        yy = skill_y
    names = RECENT_SKILLS.get(id(u), [])
    text("Последние 10 скиллов:", yy, small, (200, 200, 120)); yy += 16
    if names:
        for entry in names[-10:]:
            nm = entry[0] if isinstance(entry, (list, tuple)) else entry
            dmg = entry[1] if isinstance(entry, (list, tuple)) and len(entry) > 1 else None
            outc = entry[2] if isinstance(entry, (list, tuple)) and len(entry) > 2 else None
            if outc == "fail":
                text(f"  {nm} (fail)", yy, small, (235, 85, 85)); yy += 15
            elif outc == "ok":
                lbl = f"  {nm} (-{dmg})" if (dmg and dmg > 0) else f"  {nm}"
                text(lbl, yy, small, (90, 225, 110)); yy += 15
            elif dmg and dmg > 0:
                text(f"  {nm} (-{dmg})", yy, small, (220, 220, 220)); yy += 15
            else:
                text(f"  {nm}", yy, small, (220, 220, 220)); yy += 15
    else:
        text("  —", yy, small, (150, 150, 150)); yy += 15


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="olymp_bot.zip")
    ap.add_argument("--classes", default="")
    args = ap.parse_args()

    env = OlympArenaEnv(seed=3)

    # Безопасная загрузка модели: при несовпадении размерности — случайные валидные действия
    model = None
    opp_path = None
    try:
        model = MaskablePPO.load(args.model)
        env.opp_model = model
        pygame.display.set_caption(f"Olymp Arena - {args.model}")
        print(f"Модель {args.model} загружена.")
    except Exception as e:
        print(f"Не удалось загрузить {args.model} ({e}); использую случайные валидные действия.")

    from arena_env import OLY_CLASSES
    all_class_names = sorted(c["name"] for c in OLY_CLASSES.values())
    allowed_classes = [x.strip() for x in args.classes.split(",") if x.strip() in all_class_names]
    if allowed_classes:
        class_choices = [None] + sorted(allowed_classes)
    else:
        class_choices = [None] + all_class_names
    sel_a = None
    sel_e = None
    open_menu = None
    btn_sel_a_rect = pygame.Rect(280, 36, 215, 24)
    btn_pause_rect = pygame.Rect(505, 36, 145, 24)
    btn_speed_rect = pygame.Rect(658, 36, 185, 24)
    btn_start_rect = pygame.Rect(851, 36, 85, 24)
    btn_sel_e_rect = pygame.Rect(W - 280 - 215, 36, 215, 24)
    show_stats_a = False
    show_stats_e = False
    btn_stats_a_rect = pygame.Rect(198, 28, 66, 20)
    btn_stats_e_rect = pygame.Rect(W - 264, 28, 66, 20)
    drawer_a_rect = pygame.Rect(272, 6, 386, 274)
    drawer_e_rect = pygame.Rect(662, 6, 386, 274)

    def _pick_pair():
        if len(allowed_classes) == 2 and sel_a is None and sel_e is None:
            if env.rng.random() < 0.5:
                return allowed_classes[0], allowed_classes[1]
            return allowed_classes[1], allowed_classes[0]
        fa = sel_a if sel_a is not None else (env.rng.choice(allowed_classes) if allowed_classes else None)
        fe = sel_e if sel_e is not None else (env.rng.choice(allowed_classes) if allowed_classes else None)
        return fa, fe

    _loaded_model_path = None
    _class_model_map = {
        "Phoenix Knight": os.path.join("models_1x1", "pal", "olymp_bot.zip"),
        "Soultaker": os.path.join("models_1x1", "necro", "olymp_bot.zip"),
    }

    def _sync_class_model(cls_name):
        nonlocal model, _loaded_model_path
        mp = _class_model_map.get(cls_name)
        if mp and os.path.exists(mp) and mp != _loaded_model_path and MaskablePPO is not None:
            try:
                model = MaskablePPO.load(mp, device="cpu")
                _loaded_model_path = mp
                pygame.display.set_caption(f"Olymp Arena - {mp}")
            except Exception as ex:
                print(f"Model switch error ({mp}): {ex}")

    def restart_match(unpause=False):
        nonlocal obs, paused, term, trunc, info
        env.fixed_a, env.fixed_e = _pick_pair()
        _sync_class_model(env.fixed_a)
        RECENT_SKILLS.clear()
        PREV_STATE.clear()
        obs, _ = env.reset()
        term = False
        trunc = False
        info = {"winner": None}
        if unpause:
            paused = False

    env.fixed_a, env.fixed_e = _pick_pair()
    _sync_class_model(env.fixed_a)
    obs, _ = env.reset()
    clock = pygame.time.Clock()
    hover_sink = []
    running = True
    paused = False
    speed_mult = 1
    det_mode = True
    btn_det_rect = pygame.Rect(510, 64, 145, 22)

    agent_wins = 0
    enemy_wins = 0

    while running:
        # размеры кнопок верхней панели (определяются заранее для обработки кликов)
        btn_pause_rect = pygame.Rect(510, 36, 145, 24)
        btn_speed_rect = pygame.Rect(665, 36, 195, 24)

        for ev in pygame.event.get():
            if ev.type == pygame.QUIT or (ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE):
                running = False
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_SPACE:
                paused = not paused
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_TAB:
                speed_mult = 3 if speed_mult == 1 else 1
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_d:
                det_mode = not det_mode
            if ev.type == pygame.KEYDOWN and (ev.key == pygame.K_BACKQUOTE or getattr(ev, "unicode", "") in ("?", "?", "`", "~")):
                RECENT_SKILLS.clear()
                PREV_STATE.clear()
                obs, _ = env.reset()
            if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                mx, my = ev.pos
                handled_menu = False
                if open_menu in ("a", "e"):
                    menu_x = 280 if open_menu == "a" else (W - 280 - 380)
                    menu_y = 64
                    col_w, row_h = 188, 22
                    for idx_c, cname in enumerate(class_choices):
                        col = idx_c % 2
                        row = idx_c // 2
                        r_item = pygame.Rect(menu_x + col * col_w, menu_y + row * row_h, col_w - 2, row_h - 1)
                        if r_item.collidepoint((mx, my)):
                            if open_menu == "a":
                                sel_a = cname
                            else:
                                sel_e = cname
                            open_menu = None
                            restart_match(unpause=False)
                            handled_menu = True
                            break
                    if not handled_menu and not btn_sel_a_rect.collidepoint((mx, my)) and not btn_sel_e_rect.collidepoint((mx, my)):
                        open_menu = None
                        handled_menu = True
                if not handled_menu:
                    if btn_stats_a_rect.collidepoint((mx, my)):
                        show_stats_a = not show_stats_a
                        handled_menu = True
                    elif btn_stats_e_rect.collidepoint((mx, my)):
                        show_stats_e = not show_stats_e
                        handled_menu = True
                    elif (show_stats_a and drawer_a_rect.collidepoint((mx, my))) or (show_stats_e and drawer_e_rect.collidepoint((mx, my))):
                        handled_menu = True
                if not handled_menu:
                    if btn_sel_a_rect.collidepoint((mx, my)):
                        open_menu = None if open_menu == "a" else "a"
                    elif btn_sel_e_rect.collidepoint((mx, my)):
                        open_menu = None if open_menu == "e" else "e"
                    elif btn_start_rect.collidepoint((mx, my)):
                        open_menu = None
                        restart_match(unpause=True)
                    elif btn_pause_rect.collidepoint((mx, my)):
                        paused = not paused
                    elif btn_speed_rect.collidepoint((mx, my)):
                        speed_mult = 3 if speed_mult == 1 else 1
                    elif btn_det_rect.collidepoint((mx, my)):
                        det_mode = not det_mode

        masks = env.action_masks()
        if model is not None:
            try:
                action, _ = model.predict(obs, action_masks=masks, deterministic=det_mode)
            except Exception:
                valid = np.nonzero(masks)[0]
                action = int(np.random.choice(valid)) if valid.size else 0
        else:
            valid = np.nonzero(masks)[0]
            action = int(np.random.choice(valid)) if valid.size else 0

        if not paused:
            for _ in range(1):
                try:
                    obs, reward, term, trunc, info = env.step(action)
                except Exception as e:
                    print(f"env.step ошибка: {e}")
                    term = trunc = False
                    break
                if term or trunc:
                    break

        # подсчёт побед
        if term or trunc:
            w = info.get("winner")
            if w == "agent":
                agent_wins += 1
            elif w == "enemy":
                enemy_wins += 1

        t_ms = env.t * 100.0
        if t_ms < 30000.0:
            timer_text = f"Подготовка: {max(0.0, 30.0 - t_ms / 1000.0):.1f}s"
        else:
            timer_text = f"Бой: {max(0.0, 180.0 - t_ms / 1000.0):.1f}s"
        timer_left = max(0.0, 180.0 - env.t * 0.1)

        # отслеживание последних использованных скиллов (watch.py)
        for uu in (env.agent, env.enemy):
            key = id(uu)
            cast = getattr(uu, "cast", None)
            cd = getattr(uu, "cd", [])
            prev = PREV_STATE.get(key)
            names = RECENT_SKILLS.setdefault(key, [])
            dmg_dealt = getattr(uu, "damage_dealt", 0.0)
            if cast is not None and (prev is None or prev[0] is None):
                i, _ = cast
                cname = _skill_name(uu, i)
                sk_obj = uu.skills[i] if 0 <= i < len(getattr(uu, "skills", [])) else {}
                fx_n = {fx.get("name") for fx in (sk_obj.get("effects") or []) if isinstance(fx, dict)}
                is_atk_sk = sk_obj.get("category") in ("PhysicalDamage", "MagicalDamage", "Blow", "HpDrain") or bool(fx_n & {"PhysicalDamage", "MagicalDamage", "HpDrain", "FatalBlow"})
                PREV_DMG[key] = dmg_dealt if is_atk_sk else None
                uu.last_skill_outcome = None
                names.append([cname, 0, None])
            if prev is not None and prev[0] is not None and cast is None:
                if PREV_DMG.get(key) is not None:
                    delta = int(round(dmg_dealt - PREV_DMG[key]))
                    if delta > 0 and names:
                        names[-1][1] = delta
                outc = getattr(uu, "last_skill_outcome", None)
                if outc and names:
                    names[-1][2] = outc
                PREV_DMG[key] = None
            PREV_STATE[key] = (cast, list(cd))
            if len(names) > 10:
                del names[:-10]

        screen.fill((24, 28, 36))
        pygame.draw.rect(screen, (55, 62, 76), pygame.Rect(int(CX - ARENA_W * SCALE), int(CY - ARENA_H * SCALE), int(2 * ARENA_W * SCALE), int(2 * ARENA_H * SCALE)), 2)
        for cx, cy, cr in getattr(env, "pillars", []):
            pygame.draw.circle(screen, (105, 105, 105), to_scr(cx, cy), max(1, int(cr * SCALE)))

        # 16 тонких серых лучей raycast вокруг агента
        try:
            rays = env._raycast(env.agent)
            ax, ay = to_scr(env.agent.x, env.agent.y)
            for i, r in enumerate(rays):
                if i >= 16:
                    break
                if isinstance(r, (tuple, list)) and len(r) >= 2:
                    rx, ry = to_scr(float(r[0]), float(r[1]))
                elif isinstance(r, (int, float)):
                    ang = math.radians(getattr(env.agent, "angle", 0.0) + i * 22.5)
                    rx, ry = to_scr(env.agent.x + float(r) * math.cos(ang),
                                    env.agent.y + float(r) * math.sin(ang))
                else:
                    continue
                pygame.draw.line(screen, (90, 100, 115), (ax, ay), (rx, ry), 1)
        except Exception:
            pass

        for u, col in ((env.agent, (70, 210, 130)), (env.enemy, (220, 70, 70))):
            sx, sy = to_scr(u.x, u.y)
            pygame.draw.circle(screen, col, (sx, sy), 13)
            bar(sx, sy - 36, u.cp / max(u.max_cp, 1), (240, 220, 60))   # CP
            bar(sx, sy - 26, u.hp / u.max_hp, col)
            bar(sx, sy - 16, u.mp / u.max_mp, (110, 130, 255))
            if u.pet_hp > 0:
                px, py = to_scr(u.pet_x, u.pet_y)
                pygame.draw.circle(screen, (180, 90, 240), (px, py), 8)
                bar(px, py - 14, u.pet_hp / 2600.0, (180, 90, 240), w=28, h=4)
                bar(sx, sy + 24, u.pet_hp / max(1.0, u.pet_max_hp), (160, 100, 255), w=40, h=4)
            if u.cast:
                i, end = u.cast
                p = 1.0 - max(0.0, end - env.t * 100.0) / max((getattr(u, "cast_dur_ms", 0) or u.skills[i].get("cast_ms") or 100), 1)
                pygame.draw.circle(screen, (240, 220, 90), (sx, sy), int(18 * p), 2)
            fx = [("Snipe" if (k == "ud" and "Snipe" in getattr(u, "active_buffs", {})) else k) for k in ("ud","gloom","slow","stun","root","silence","tp") if getattr(u, k) > 0]
            nm = font.render(f"{u.name} {' '.join(fx)}", True, (235, 235, 235))
            screen.blit(nm, (sx - nm.get_width() // 2, sy - 52))
            hp_t = small.render(f"HP {u.hp:.0f}/{u.max_hp:.0f}", True, (200, 200, 200))
            screen.blit(hp_t, (sx - hp_t.get_width() // 2, sy + 16))

        blocked = not env.agent.los(env.enemy)
        pygame.draw.line(screen, (220, 90, 90) if blocked else (110, 210, 110),
                         to_scr(env.agent.x, env.agent.y), to_scr(env.enemy.x, env.enemy.y), 2)

        # --- верхняя панель: кнопки паузы и скорости ---
        mx, my = pygame.mouse.get_pos()
        btn_sel_e_rect.x = W - 280 - 215
        lbl_a = f"RL: {sel_a or 'ALL (Random)'}"
        pygame.draw.rect(screen, (45, 85, 70) if not btn_sel_a_rect.collidepoint(mx, my) else (65, 120, 95), btn_sel_a_rect)
        pygame.draw.rect(screen, (110, 220, 160), btn_sel_a_rect, 2)
        screen.blit(small.render(lbl_a, True, (235, 250, 240)), (btn_sel_a_rect.x + 6, btn_sel_a_rect.y + 4))

        pause_label = "Пауза" if not paused else "Плэй"
        pygame.draw.rect(screen, (70, 70, 90) if not btn_pause_rect.collidepoint(mx, my) else (110, 110, 140), btn_pause_rect)
        pygame.draw.rect(screen, (200, 200, 220), btn_pause_rect, 2)
        t_pause = font.render(f"[{pause_label}] (Space)", True, (235, 235, 235))
        screen.blit(t_pause, (btn_pause_rect.x + 6, btn_pause_rect.y + 3))

        speed_label = f"x{speed_mult}"
        pygame.draw.rect(screen, (70, 70, 90) if not btn_speed_rect.collidepoint(mx, my) else (110, 110, 140), btn_speed_rect)
        pygame.draw.rect(screen, (200, 200, 220), btn_speed_rect, 2)
        t_speed = font.render(f"[Скорость: {speed_label}] (Tab)", True, (235, 235, 235))
        screen.blit(t_speed, (btn_speed_rect.x + 6, btn_speed_rect.y + 3))

        pygame.draw.rect(screen, (50, 110, 60) if not btn_start_rect.collidepoint(mx, my) else (75, 155, 85), btn_start_rect)
        det_bg = (45, 95, 145) if det_mode else (130, 75, 45)
        det_hl = (65, 125, 185) if det_mode else (165, 95, 60)
        pygame.draw.rect(screen, det_bg if not btn_det_rect.collidepoint(mx, my) else det_hl, btn_det_rect)
        pygame.draw.rect(screen, (190, 220, 255) if det_mode else (255, 200, 160), btn_det_rect, 2)
        screen.blit(font.render(f"[DET: {'ON' if det_mode else 'OFF'}] (D)", True, (240, 245, 255)), (btn_det_rect.x + 8, btn_det_rect.y + 3))

        pygame.draw.rect(screen, (150, 240, 160), btn_start_rect, 2)
        screen.blit(font.render("[Старт]", True, (240, 255, 240)), (btn_start_rect.x + 12, btn_start_rect.y + 3))

        lbl_e = f"BOT: {sel_e or 'ALL (Random)'}"
        pygame.draw.rect(screen, (95, 50, 55) if not btn_sel_e_rect.collidepoint(mx, my) else (135, 70, 75), btn_sel_e_rect)
        pygame.draw.rect(screen, (230, 110, 110), btn_sel_e_rect, 2)
        screen.blit(small.render(lbl_e, True, (250, 235, 235)), (btn_sel_e_rect.x + 6, btn_sel_e_rect.y + 4))

        # таймер отдельно — правее, чтобы не обрезалось левой панелью
        screen.blit(font.render(timer_text, True, (235, 235, 235)), (520, 10))
        hud = font.render(f"winner={info.get('winner')} r={reward:+.1f} ", True, (235, 235, 235))
        screen.blit(hud, (12, 10))

        # боковые панели (слева — агент/синий, справа — враг/красный)
        hover_sink.clear()
        draw_panel(0, env.agent, env.enemy, (70, 210, 130), agent_wins, timer_left, t_ms, hover_sink, env)
        draw_panel(W - 270, env.enemy, env.agent, (220, 70, 70), enemy_wins, timer_left, t_ms, hover_sink, env)
        btn_stats_e_rect.x = W - 264
        btn_stats_e_rect.y = 28
        pygame.draw.rect(screen, (45, 85, 70) if not btn_stats_a_rect.collidepoint(mx, my) else (65, 120, 95), btn_stats_a_rect)
        pygame.draw.rect(screen, (110, 220, 160), btn_stats_a_rect, 1)
        screen.blit(small.render('Stats <' if show_stats_a else 'Stats >', True, (235, 250, 240)), (btn_stats_a_rect.x + 5, btn_stats_a_rect.y + 2))
        pygame.draw.rect(screen, (95, 50, 55) if not btn_stats_e_rect.collidepoint(mx, my) else (135, 70, 75), btn_stats_e_rect)
        pygame.draw.rect(screen, (230, 110, 110), btn_stats_e_rect, 1)
        screen.blit(small.render('> Stats' if show_stats_e else '< Stats', True, (250, 235, 235)), (btn_stats_e_rect.x + 5, btn_stats_e_rect.y + 2))
        if show_stats_a:
            draw_stats_drawer(drawer_a_rect, env.agent, (70, 210, 130))
        if show_stats_e:
            draw_stats_drawer(drawer_e_rect, env.enemy, (220, 70, 70))
        if hover_sink:
            sx, sy, nm, secs = hover_sink[0]
            draw_tooltip(sx, sy, nm, secs)

        if open_menu in ("a", "e"):
            menu_x = 280 if open_menu == "a" else (W - 280 - 380)
            menu_y = 64
            col_w, row_h = 188, 22
            rows_cnt = (len(class_choices) + 1) // 2
            bg_rect = pygame.Rect(menu_x - 4, menu_y - 4, col_w * 2 + 6, rows_cnt * row_h + 6)
            pygame.draw.rect(screen, (28, 30, 38), bg_rect)
            pygame.draw.rect(screen, (180, 190, 210), bg_rect, 2)
            cur_sel = sel_a if open_menu == "a" else sel_e
            for idx_c, cname in enumerate(class_choices):
                col = idx_c % 2
                row = idx_c // 2
                r_item = pygame.Rect(menu_x + col * col_w, menu_y + row * row_h, col_w - 2, row_h - 1)
                is_cur = (cname == cur_sel)
                is_hov = r_item.collidepoint((mx, my))
                c_bg = (65, 115, 85) if is_cur else ((75, 82, 100) if is_hov else (42, 45, 56))
                pygame.draw.rect(screen, c_bg, r_item)
                screen.blit(small.render(cname or "ALL (Random)", True, (240, 240, 245)), (r_item.x + 6, r_item.y + 3))

        pygame.display.flip()
        clock.tick(10 * speed_mult)

        if term or trunc:
            RECENT_SKILLS.clear()
            PREV_STATE.clear()
            obs, _ = env.reset()

    pygame.quit()


if __name__ == "__main__":
    main()
