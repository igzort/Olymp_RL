import csv, collections

rows = [r for r in csv.reader(open("training_log.csv", encoding="utf-8")) if len(r) >= 4 and r[0] != "fight_num" and "winner" not in r]
w = [1 if r[3].strip() == "agent" else 0 for r in rows]
print(f"Total records: {len(w)} (~{len(w)*100} fights) | Overall WR: {sum(w)/max(len(w),1)*100:.1f}% | Last 20: {sum(w[-20:])/max(len(w[-20:]),1)*100:.1f}%")

st = collections.defaultdict(lambda: [0, 0])
for r in rows[-1000:]:
    m = r[2]
    cls_a = m.split(" vs ")[0].strip() if " vs " in m else m
    win = 1 if r[3].strip() == "agent" else 0
    st[cls_a][0] += win
    st[cls_a][1] += 1

print("--- WR by class (last 1000 records) ---")
for cls_name, (wins, total) in sorted(st.items(), key=lambda x: x[1][0] / max(x[1][1], 1)):
    print(f"{cls_name:22s}: {wins/max(total,1)*100:5.1f}%  ({wins}/{total})")
