"""Додаткові тести СПЗ. Перші два фіксують обрані правила моделі."""
import json
import unittest
from pathlib import Path

from simulation import Simulation
from storage import Settings, Command, Driver

SLOW = Settings(user=30000, syscall=5000, rpm=1500, quantum=20000)
ALGORITHMS = ("FIFO", "LOOK", "NLOOK")


class ReviewTests(unittest.TestCase):
    def test_look_only_one_track_then_alternative(self):
        d = Driver("LOOK", Settings(look_limit=2))
        for sector in range(1, 5):
            d.add(Command(sector, "R"))
        for i in range(1, 5):
            self.assertEqual(d.take()[0].sector, i)
            self.assertEqual(d.streak, i)
        for sector in (5, 500):
            d.add(Command(sector, "R"))
        self.assertEqual(d.take()[0].sector, 500)

    def test_nlook_refill(self):
        d = Driver("NLOOK", Settings(batch=4))
        for sector in (500, 1500):
            d.add(Command(sector, "R"))
        self.assertEqual(d.take()[0].sector, 500)
        d.add(Command(1000, "R"))
        self.assertEqual([d.take()[0].sector for _ in range(2)], [1000, 1500])

    def test_nlook_wrap_and_age(self):
        d = Driver("NLOOK", Settings(batch=2))
        for sector in (500, 1500):
            d.add(Command(sector, "R"))
        self.assertEqual(d.take()[0].sector, 500)
        for sector in (100, 1100, 600):
            d.add(Command(sector, "R"))
        self.assertEqual([len(g) for g in d.groups], [2, 2])
        self.assertEqual(d.take()[0].sector, 1500)
        d.add(Command(1600, "R"))
        self.assertEqual([len(g) for g in d.groups], [1, 2, 1])
        self.assertEqual([d.take()[0].sector for _ in range(4)], [100, 600, 1100, 1600])

    def test_workloads(self):
        path = Path(__file__).with_name("workload.json")
        cases = json.loads(path.read_text(encoding="utf-8-sig"))
        for cfg in (Settings(user=30000), SLOW):
            for name, ops in cases.items():
                for algo in ALGORITHMS:
                    with self.subTest(case=name, algorithm=algo, cfg=cfg):
                        sim = Simulation(algo, ops, cfg)
                        stats = sim.run()
                        self.assertEqual(stats["ops"], sum(map(len, ops)))
                        self.assertEqual(len(sim.reads), sum(
                            op[0] == "R" for process in ops for op in process))
                        self.assertFalse(sim.cache.dirty or sim.pending or sim.waiting)
                        self.assertGreaterEqual(stats["total"], stats["busy"])
                        # У штатних сценаріях процеси пишуть у неперетинні діапазони.
                        expected = {}
                        for pid, process in enumerate(ops, 1):
                            for kind, sector, offset, size in process:
                                if kind == "W":
                                    block = expected.setdefault(sector, bytearray(512))
                                    block[offset:offset+size] = bytes([pid]) * size
                        self.assertEqual(sim.disk, expected)

    def test_irq_user_quantum(self):
        # P2 отримує CPU на 5 мс. IRQ на 25,080 мс займає 50 мкс
        # з другого кванта P2. Тому P1 отримає CPU рівно на 45 мс.
        for algo in ALGORITHMS:
            sim = Simulation(algo, [[("R", 0, 0, 1)], [("W", 1, 0, 1)]],
                             Settings(user=50000, syscall=5000, rpm=1500))
            sim.run()
            lines = [line.strip() for line in sim.log]
            self.assertIn("25.080 мс  IRQ після R 0", lines)
            self.assertIn("25.130 мс  P2 підготовка 19.870 мс", lines)
            self.assertIn("45.000 мс  CPU → P1", lines)

    def test_irq_kernel(self):
        for algo in ALGORITHMS:
            sim = Simulation(algo, [[("R", i, 0, 1)] for i in range(6)], SLOW)
            sim.run()
            lines = [line.strip() for line in sim.log]
            self.assertIn("25.130 мс  P6 виклик 4.920 мс", lines)
            self.assertIn("30.050 мс  P6 R 5, байти 0..0", lines)

    def test_syscall_crosses_quantum(self):
        for algo in ALGORITHMS:
            sim = Simulation(algo, [[("W", 0, 0, 1)], [("R", 1, 0, 1)]],
                             Settings(user=18000, syscall=5000))
            sim.run()
            self.assertIn("23.000 мс  CPU → P2", [line.strip() for line in sim.log])


if __name__ == "__main__":
    unittest.main()
