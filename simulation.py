"""Подієва модель одного CPU та незалежного контролера HDD."""
from collections import Counter, deque
from dataclasses import dataclass

from storage import Cache, Command, Driver, Settings


@dataclass
class Process:
    pid: int
    ops: deque
    phase: str = ""
    remaining: int = 0


class Simulation:
    def __init__(self, algorithm, workload, cfg=Settings()):
        self.cfg = cfg
        self.driver = Driver(algorithm, cfg)
        self.cache = Cache(cfg)
        self.disk = {}
        self.pending = {}
        self.saving = set()
        self.waiting = deque()
        self.ready = deque()
        self.now = self.budget = 0
        self.device = self.cpu = None
        self.stats = Counter()
        self.log = []
        self.reads = []
        for pid, ops in enumerate(workload, 1):
            for kind, sector, offset, size in ops:
                if (kind not in ("R", "W") or not 0 <= sector < cfg.tracks * cfg.sectors
                        or not 0 < size < 512 or not 0 <= offset <= 512 - size):
                    raise ValueError(f"P{pid}: некоректний запит {kind, sector, offset, size}")
            if ops:
                p = Process(pid, deque(ops))
                self.prepare(p)
                self.ready.append(p)

    def note(self, message):
        self.log.append(f"{self.now / 1000:12.3f} мс  {message}")

    def prepare(self, p):
        if p.ops[0][0] == "W":
            p.phase, p.remaining = "підготовка", self.cfg.user
        else:
            p.phase, p.remaining = "виклик", self.cfg.syscall

    def advance(self, p):
        p.ops.popleft()
        if p.ops:
            self.prepare(p)
        else:
            self.note(f"P{p.pid} завершив роботу")

    def apply(self, p):
        kind, sector, offset, size = p.ops[0]
        data = self.cache.data[sector]
        c = self.cache
        self.note(f"LFU {sector}: лічильник {c.count[sector]}, сегменти {c.left} | {c.middle} | {c.right}")
        if kind == "W":
            data[offset:offset + size] = bytes([p.pid % 256]) * size
            self.cache.dirty.add(sector)
            self.advance(p)
        else:
            self.reads.append((p.pid, sector, bytes(data[offset:offset + size])))
            p.phase, p.remaining = "обробка", self.cfg.user

    def enqueue(self, sector, kind, done):
        self.note(f"Черга HDD + {kind} {sector}")
        self.driver.add(Command(sector, kind, done))

    def save(self, sector, data, after=None):
        self.saving.add(sector)

        def complete():
            self.disk[sector] = bytes(data)
            self.saving.remove(sector)
            if after:
                after()

        self.enqueue(sector, "W", complete)

    def load(self, sector):
        def complete():
            self.cache.data[sector] = bytearray(self.disk.get(sector, bytes(512)))
            self.cache.touch(sector)
            for i, p in enumerate(self.pending.pop(sector)):
                if i:
                    self.cache.touch(sector)
                self.note(f"P{p.pid} отримав буфер {sector}")
                self.apply(p)
                if p.ops:
                    self.ready.append(p)

        self.enqueue(sector, "R", complete)

    def request(self, p):
        kind, sector, offset, size = p.ops[0]
        self.note(f"P{p.pid} {kind} {sector}, байти {offset}..{offset+size-1}")
        self.stats["ops"] += 1
        if sector in self.cache.data:
            self.stats["hits"] += 1
            self.note("LFU: влучання")
            self.cache.touch(sector)
            self.apply(p)
        else:
            self.note("LFU: промах, процес заблоковано")
            self.cpu = None
            self.reserve(p)

    def reserve(self, p):
        sector = p.ops[0][1]
        c = self.cache
        if sector in self.pending:
            self.pending[sector].append(p)
            return
        if sector in self.saving or (len(c.data) + len(self.pending) >= self.cfg.buffers
                                    and not c.right):
            self.waiting.append(p)
            return
        self.pending[sector] = [p]
        if len(c.data) + len(self.pending) > self.cfg.buffers:
            old, data, dirty = c.evict()
            self.note(f"LFU: витіснено {old}, змінено={dirty}")
            if dirty:
                self.save(old, data, lambda: self.load(sector))
                return
        self.load(sector)

    def dispatch(self):
        if self.device is None and self.driver.groups:
            d = self.driver
            if d.name == "NLOOK":
                groups = [sorted(c.sector for c in group) for group in d.groups]
                self.note(f"NLOOK: черги від найстарішої {groups}, ліміт {self.cfg.batch}")
            cmd, delay = d.take()
            if d.name == "LOOK":
                direction = "зростання" if d.direction > 0 else "спадання"
                reason = " (немає інших доріжок)" if d.streak > self.cfg.look_limit else ""
                self.note(f"LOOK: {direction}, поспіль на доріжці {d.track}: "
                          f"{d.streak}, ліміт {self.cfg.look_limit}{reason}")
            self.device = (self.now + delay, cmd)
            self.stats[cmd.kind] += 1
            self.stats["busy"] += delay
            self.note(f"HDD {cmd.kind} {cmd.sector}, доріжка {self.driver.track}, "
                      f"тривалість {delay / 1000:.3f} мс")

    def charge(self, dt):
        self.budget -= dt
        if self.budget < 0:
            self.note(f"P{self.cpu.pid} перевищення кванта {-self.budget} мкс")
        else:
            self.note(f"P{self.cpu.pid} залишок кванта {self.budget} мкс")

    def interrupt(self):
        _, cmd = self.device
        self.note(f"IRQ після {cmd.kind} {cmd.sector}")
        self.now += self.cfg.irq
        if self.cpu:
            self.charge(self.cfg.irq)
        self.device = None
        cmd.done()
        for _ in range(len(self.waiting)):
            self.reserve(self.waiting.popleft())
        self.dispatch()

    def step(self):
        if self.cpu is None and self.ready:
            self.cpu = self.ready.popleft()
            self.budget = self.cfg.quantum
            self.note(f"CPU → P{self.cpu.pid}")
        p = self.cpu
        if p is None:
            self.now = self.device[0]
            self.interrupt()
            return
        kernel = p.phase == "виклик"
        dt = p.remaining if kernel else min(p.remaining, self.budget)
        if self.device:
            dt = min(dt, self.device[0] - self.now)
        self.note(f"P{p.pid} {p.phase} {dt / 1000:.3f} мс")
        self.now += dt
        self.charge(dt)
        p.remaining -= dt
        if self.device and self.device[0] == self.now:
            self.interrupt()
        interrupted_call = kernel and p.remaining > 0
        if p.remaining == 0:
            if kernel:
                self.request(p)
                self.dispatch()
            elif p.phase == "підготовка":
                p.phase, p.remaining = "виклик", self.cfg.syscall
            else:
                self.advance(p)
        if self.cpu and not p.ops:
            self.cpu = None
        elif self.cpu and self.budget <= 0 and not interrupted_call:
            self.ready.append(p)
            self.cpu = None

    def run(self):
        while self.cpu or self.ready or self.device:
            self.step()
        assert not self.waiting and not self.pending
        self.stats["process_time"] = self.now
        self.note("Запис змінених буферів")
        for sector in sorted(self.cache.dirty):
            self.save(sector, self.cache.data[sector])
        self.dispatch()
        while self.device:
            self.step()
        self.cache.dirty.clear()
        self.stats["total"] = self.now
        self.note("Моделювання завершено")
        return self.stats
