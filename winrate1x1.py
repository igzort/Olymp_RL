import csv
import os
import collections

TARGETS = [
    ("PAL (Phoenix Knight)", os.path.join("models_1x1", "pal", "training_log.csv")),
    ("NECRO (Soultaker)", os.path.join("models_1x1", "necro", "training_log.csv")),
]

def _wr(sub):
    if not sub:
        return 0.0, 0, 0
    wins = sum(1 for r in sub if r[4].strip() == "agent")
    return wins / len(sub) * 100.0, wins, len(sub)

for label, log_csv in TARGETS:
    if not os.path.exists(log_csv):
        continue
    rows = [
        r for r in csv.reader(open(log_csv, encoding="utf-8"))
        if len(r) >= 6 and r[0] != "fight_num" and "winner" not in r
    ]
    if not rows:
        continue
    script_rows = [r for r in rows if r[3].strip() == "script"]
    pool_rows = [r for r in rows if r[3].strip().startswith("snap_")]
    last_step = rows[-1][1]
    print(f"=== {label} (steps={last_step}, logged_rows={len(rows)}, ~{len(rows)*10} fights) ===")
    wr_all, w_all, n_all = _wr(script_rows)
    wr_l50, w_l50, n_l50 = _wr(script_rows[-50:])
    print(f"[VS SCRIPT AI] Overall: {wr_all:5.1f}% ({w_all}/{n_all}) | Last 50 (~500 fights): {wr_l50:5.1f}% ({w_l50}/{n_l50})")
    by_mu = collections.defaultdict(list)
    for r in script_rows[-200:]:
        by_mu[r[2].strip()].append(r)
    for mu, sub in sorted(by_mu.items()):
        wr_m, wm, nm = _wr(sub)
        wr_m25, wm25, nm25 = _wr(sub[-25:])
        draws = sum(1 for r in sub if r[4].strip() not in ("agent", "enemy"))
        avg_dur = sum(float(r[5]) for r in sub) / max(len(sub), 1)
        avg_da = sum(float(r[6]) for r in sub) / max(len(sub), 1)
        avg_de = sum(float(r[7]) for r in sub) / max(len(sub), 1)
        print(
            f"  {mu:32s}: Last200={wr_m:5.1f}% ({wm}/{nm}) | Last25={wr_m25:5.1f}% ({wm25}/{nm25}) | "
            f"draw={draws} | dur={avg_dur:4.1f}s | dmg={avg_da:.0f}/{avg_de:.0f}"
        )
    if pool_rows:
        wr_p, wp, np_ = _wr(pool_rows)
        wr_pl50, wpl50, npl50 = _wr(pool_rows[-50:])
        print(f"[VS POOL SNAPS] Overall: {wr_p:5.1f}% ({wp}/{np_}) | Last 50: {wr_pl50:5.1f}% ({wpl50}/{npl50})")
    print()
