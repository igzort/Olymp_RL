from ai.common import choose_default_combat


def choose_orc_mystic_action(u, e, mask, d, dx, dy, now, enemy_ctrl, move_dir, ret):
    return choose_default_combat(u, e, mask, d, dx, dy, enemy_ctrl, move_dir, ret)
