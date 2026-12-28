import math
from arena_env import DT, PREP_MS, TARGET_ACTION_OFFSET

from ai.common import (
    ARCHER_CLASSES,
    BARD_CLASSES,
    DAGGER_CLASSES,
    FIGHTER_CLASSES,
    HEAL_CLASSES,
    MAGE_CLASSES,
    ORC_MYSTIC_CLASSES,
    SUMMON_CLASSES,
    TANK_CLASSES,
    compute_move_dir,
    choose_default_combat,
)
from ai.prep import choose_prep_action

from ai.archetypes.archers import choose_archer_action
from ai.archetypes.bards import choose_bard_action
from ai.archetypes.daggers import choose_dagger_action
from ai.archetypes.fighters import choose_fighter_action
from ai.archetypes.healers import choose_healer_action
from ai.archetypes.mages import choose_mage_action
from ai.archetypes.orc_mystics import choose_orc_mystic_action
from ai.archetypes.summoners import choose_summoner_action
from ai.archetypes.tanks import choose_tank_action


def choose_action(env, u, e):
    mask = env.action_masks(u, e)
    dx, dy = e.x - u.x, e.y - u.y
    d = math.hypot(dx, dy) or 1.0
    now = env.t * DT

    def move_dir(tx, ty):
        return compute_move_dir(env, u, e, tx, ty, dx, dy, d)

    def ret(val):
        u._last_d = d
        return val

    if getattr(u, "cast", None) is not None:
        return ret(0)

    if now < PREP_MS:
        return choose_prep_action(u, e, mask, now, ret)

    if u.target != "ENEMY" and mask[TARGET_ACTION_OFFSET + 2]:
        return ret(TARGET_ACTION_OFFSET + 2)

    enemy_ctrl = (
        getattr(e, "stun", 0.0) > 0
        or getattr(e, "sleep", 0.0) > 0
        or getattr(e, "root", 0.0) > 0
        or getattr(e, "fear", 0.0) > 0
        or getattr(e, "anchor", 0.0) > 0
        or getattr(e, "paralyze", 0.0) > 0
    )

    if u.name in DAGGER_CLASSES:
        return choose_dagger_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret)
    if u.name in TANK_CLASSES:
        return choose_tank_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret)
    if u.name in BARD_CLASSES:
        return choose_bard_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret)
    if u.name in HEAL_CLASSES:
        return choose_healer_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret)
    if u.name in ARCHER_CLASSES:
        return choose_archer_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret)
    if u.name in FIGHTER_CLASSES:
        return choose_fighter_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret)
    if u.name in ORC_MYSTIC_CLASSES:
        return choose_orc_mystic_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret)
    if u.name in MAGE_CLASSES:
        return choose_mage_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret)
    if u.name in SUMMON_CLASSES:
        return choose_summoner_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret)

    return choose_default_combat(u, e, mask, d, dx, dy, enemy_ctrl, move_dir, ret)
