"""Курсова робота з СПЗ. Залікова книжка 3620, варіант 1."""
import csv
import json
from pathlib import Path

from simulation import Simulation, Settings

ROOT = Path(__file__).resolve().parent


def main():
    cfg = Settings(**json.loads((ROOT / "settings.json").read_text(encoding="utf-8-sig")))
    cases = json.loads((ROOT / "workload.json").read_text(encoding="utf-8-sig"))
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    print("СПЗ | 3620 | Варіант 1 | LFU з трьома сегментами")
    with (out / "summary.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(["Сценарій", "Алгоритм", "Запити", "Влучання", "Читання HDD",
                         "Записи HDD", "HDD, мс", "Процеси, мс", "Разом, мс"])
        for index, (name, workload) in enumerate(cases.items(), 1):
            print(f"\n{index}. {name}")
            print("Алгоритм   Запити  Влучання  HDD R  HDD W   Разом, мс")
            totals = {}
            for algo in ("FIFO", "LOOK", "NLOOK"):
                sim = Simulation(algo, workload, cfg)
                s = sim.run()
                totals[algo] = s["total"]
                print(f"{algo:8} {s['ops']:8} {s['hits']:9} {s['R']:6} {s['W']:6} "
                      f"{s['total']/1000:11.3f}")
                writer.writerow([name, algo, s["ops"], s["hits"], s["R"], s["W"],
                                 s["busy"]/1000, s["process_time"]/1000, s["total"]/1000])
                (out / f"{index}_{algo}.txt").write_text(
                    f"{name} | {algo}\n" + "\n".join(sim.log), encoding="utf-8-sig")
            print("Найменший час:", ", ".join(a for a in totals if totals[a] == min(totals.values())))
    print("\nЖурнали та summary.csv збережено в папці results.")


if __name__ == "__main__":
    main()
