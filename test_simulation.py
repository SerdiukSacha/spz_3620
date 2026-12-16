import unittest
from storage import Cache, Command, Driver, Settings
from simulation import Simulation


class Tests(unittest.TestCase):
    def test_time(self):
        c = Settings()
        self.assertEqual(c.duration(0, 1), 4516)
        self.assertEqual(c.seek(5000, 1), 10500)
        self.assertEqual(c.seek(2, 9999), 10000)

    def test_lfu(self):
        c = Cache(Settings(buffers=4, left=1, middle=1))
        for i in [1, 1, 2, 1, 3, 4]:
            c.data[i] = bytes(512)
            c.touch(i)
        self.assertEqual(c.count[1], 2)
        self.assertEqual(c.evict()[0], 2)

    def test_age(self):
        c = Cache(Settings(buffers=4, left=1, middle=1))
        for i in range(4):
            c.data[i] = bytes(512)
            c.touch(i)
        self.assertEqual(c.evict()[0], 0)

    def order(self, name, sectors, start=0):
        d = Driver(name, Settings(batch=3))
        d.position = start
        for s in sectors:
            d.add(Command(s, "R"))
        return [d.take()[0].sector for _ in sectors]

    def test_fifo(self):
        self.assertEqual(self.order("FIFO", [9, 1, 7]), [9, 1, 7])

    def test_limit(self):
        self.assertEqual(self.order("LOOK", [3, 1, 2, 500]), [1, 2, 500, 3])

    def test_look_edge(self):
        self.assertEqual(self.order("LOOK", [0, 50000], 500000), [0, 50000])

    def test_nlook(self):
        self.assertEqual(self.order("NLOOK", [50, 900, 800, 600], 500), [800, 900, 50, 600])

    def test_partial_write(self):
        sim = Simulation("FIFO", [[("W", 9, 2, 3), ("R", 9, 0, 6)]])
        sim.disk[9] = b"x" * 512
        sim.run()
        self.assertEqual(sim.disk[9], b"xx" + bytes([1])*3 + b"x"*507)
        self.assertEqual(sim.reads[0][2], sim.disk[9][:6])
        self.assertEqual(sim.stats["hits"], 1)

    def test_shared_read(self):
        sim = Simulation("LOOK", [[("R", 0, 0, 1)]] * 2)
        self.assertEqual(sim.run()["R"], 1)
        self.assertEqual(len(sim.reads), 2)

    def test_irq_in_syscall(self):
        sim = Simulation("FIFO", [[("R", 0, 0, 1)], [("R", 1, 0, 1)]],
                         Settings(syscall=5000, quantum=1000))
        sim.run()
        self.assertTrue(any("10.050 мс  P2 R" in line for line in sim.log))

    def test_pressure(self):
        for name in ("FIFO", "LOOK", "NLOOK"):
            ops = [[("W", i, 1, 5), ("R", i, 1, 5)] for i in range(15)]
            sim = Simulation(name, ops, Settings(buffers=3, left=1, middle=1, rpm=1500))
            self.assertEqual(sim.run()["ops"], 30)
            self.assertEqual(len(sim.disk), 15)
            for pid, sector, data in sim.reads:
                self.assertEqual(data, bytes([pid])*5)
                self.assertEqual(sim.disk[sector][1:6], data)


if __name__ == "__main__":
    unittest.main()
