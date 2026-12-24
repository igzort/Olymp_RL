import csv
rows = list(csv.DictReader(open("training_log.csv", encoding="utf-8")))
w = [r["winner"] == "agent" for r in rows]
print(f"Боёв: ~{len(w)*100} | Общий WR: {sum(w)/max(len(w),1)*100:.1f}% | Последние 20: {sum(w[-20:])/max(len(w[-20:]),1)*100:.1f}%")
