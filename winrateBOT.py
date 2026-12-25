import csv, sys, collections

rows = [r for r in csv.reader(open("training_log.csv", encoding="utf-8")) if len(r) >= 4 and r[0] != "fight_num" and "winner" not in r]
target = " ".join(sys.argv[1:]).strip()

if not target:
    w = [1 if r[3].strip() == "enemy" else 0 for r in rows]
    print(f"Total records: {len(w)} (~{len(w)*10} fights) | SCRIPT AI Overall WR: {sum(w)/max(len(w),1)*100:.1f}% | Last 50: {sum(w[-50:])/max(len(w[-50:]),1)*100:.1f}%")
    st = collections.defaultdict(lambda: [0, 0])
    for r in rows[-3000:]:
        m = r[2]
        if " vs " not in m:
            continue
        cls_bot = m.split(" vs ")[1].strip()
        win = 1 if r[3].strip() == "enemy" else 0
        st[cls_bot][0] += win
        st[cls_bot][1] += 1
    print("--- SCRIPT AI WR by class (last 3000 records, weak -> strong) ---")
    for cls_name, (wins, total) in sorted(st.items(), key=lambda x: x[1][0] / max(x[1][1], 1)):
        print(f"{cls_name:22s}: {wins/max(total,1)*100:5.1f}%  ({wins}/{total})")
else:
    st = collections.defaultdict(lambda: [0, 0])
    tot_w, tot_n = 0, 0
    for r in rows:
        m = r[2]
        if " vs " not in m:
            continue
        cls_rl, cls_bot = [x.strip() for x in m.split(" vs ", 1)]
        if cls_bot.lower() == target.lower():
            win = 1 if r[3].strip() == "enemy" else 0
            st[cls_rl][0] += win
            st[cls_rl][1] += 1
            tot_w += win
            tot_n += 1
    print(f"=== SCRIPT AI [{target}] Overall WR: {tot_w/max(tot_n,1)*100:.1f}% ({tot_w}/{tot_n}) ===")
    for opp, (wins, total) in sorted(st.items(), key=lambda x: x[1][0] / max(x[1][1], 1)):
        print(f"  vs {opp:22s}: {wins/max(total,1)*100:5.1f}%  ({wins}/{total})")
