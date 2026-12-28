import math
from env.constants import ARENA_W, ARENA_H, COLS, R_COL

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



def raycast(env, u, n_rays=16, max_dist=250.0, step=20.0):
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
                for cx, cy, cr in env.pillars:
                    if math.hypot(px - cx, py - cy) <= cr + u.rad:
                        blocked = True
                        break
                if blocked:
                    hit = d / max_dist
                    break
                d += step
            out.append(hit)
        return out

def random_pillars():
        return [(0.0, 0.0, 95.0)]

