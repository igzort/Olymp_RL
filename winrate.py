import csv
rows = [r for r in csv.reader(open("training_log.csv", encoding="utf-8")) if r and r[0] != "matchup" and "winner" not in r]
w = [("agent" in r) for r in rows]
print(f"Боёв: ~{len(w)*100} | Общий WR: {sum(w)/max(len(w),1)*100:.1f}% | Последние 20: {sum(w[-20:])/max(len(w[-20:]),1)*100:.1f}%")