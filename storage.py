"""Модель диска та планувальники. Одиниця часу — мікросекунда."""
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    tracks: int = 10000
    sectors: int = 500
    rpm: int = 7500
    step: int = 500
    edge: int = 10000
    buffers: int = 10
    left: int = 3
    middle: int = 3
    look_limit: int = 2
    batch: int = 4
    quantum: int = 20000
    user: int = 7000
    syscall: int = 150
    irq: int = 50

    def __post_init__(self):
        if any(type(x) is not int or x <= 0 for x in vars(self).values()):
            raise ValueError("Параметри мають бути додатними цілими числами")
        if self.left + self.middle >= self.buffers:
            raise ValueError("Потрібен хоча б один буфер правого сегмента")

    def seek(self, current, target):
        return min(abs(current - target) * self.step,
                   self.edge + target * self.step,
                   self.edge + (self.tracks - 1 - target) * self.step)

    def duration(self, current, target):
        turn = 60_000_000 / self.rpm
        return self.seek(current, target) + round(turn / 2 + turn / self.sectors)


@dataclass
class Command:
    sector: int
    kind: str
    done: object = None


class Driver:
    def __init__(self, name, cfg):
        if name not in ("FIFO", "LOOK", "NLOOK"):
            raise ValueError(name)
        self.name, self.cfg = name, cfg
        self.groups = deque()
        self.position = self.streak = 0
        self.direction = 1
        self.active = None

    def add(self, cmd):
        # Поповнюємо останню чергу, навіть якщо вона вже обслуговується.
        # Нові запити не обходять уже створені молодші черги.
        if not self.groups or (
            self.name == "NLOOK" and len(self.groups[-1]) >= self.cfg.batch
        ):
            self.groups.append([])
        self.groups[-1].append(cmd)

    @property
    def track(self):
        return self.position // self.cfg.sectors

    def choose_look(self, queue):
        def track(cmd):
            return cmd.sector // self.cfg.sectors

        choices = queue
        if self.streak >= self.cfg.look_limit:
            # Якщо інших доріжок немає, продовжуємо без простою.
            choices = [c for c in queue if track(c) != self.track] or queue
        forward = [c for c in choices if (c.sector - self.position) * self.direction >= 0]
        if forward:
            return min(forward, key=lambda c: abs(c.sector - self.position))
        low = min(choices, key=lambda c: c.sector)
        high = max(choices, key=lambda c: c.sector)
        if self.cfg.seek(self.track, track(low)) <= self.cfg.seek(self.track, track(high)):
            self.direction = 1
            return low
        self.direction = -1
        return high

    def take(self):
        queue = self.groups[0]
        if self.name == "FIFO":
            cmd = queue[0]
        elif self.name == "LOOK":
            cmd = self.choose_look(queue)
        else:
            start = self.track * self.cfg.sectors if self.active is not queue else self.position
            self.active = queue
            cmd = min(queue, key=lambda c: (c.sector < start, c.sector))
        queue.remove(cmd)
        if not queue:
            self.groups.popleft()
            self.active = None
        target = cmd.sector // self.cfg.sectors
        duration = self.cfg.duration(self.track, target)
        self.streak = self.streak + 1 if target == self.track else 1
        self.position = cmd.sector
        return cmd, duration


class Cache:
    def __init__(self, cfg):
        self.cfg = cfg
        self.left, self.middle, self.right = [], [], []
        self.count, self.data, self.dirty = {}, {}, set()

    def touch(self, sector):
        if sector in self.left:
            self.left.remove(sector)
        elif sector in self.count:
            group = self.middle if sector in self.middle else self.right
            group.remove(sector)
            self.count[sector] += 1
        else:
            self.count[sector] = 1
        self.left.insert(0, sector)
        if len(self.left) > self.cfg.left:
            self.middle.insert(0, self.left.pop())
        if len(self.middle) > self.cfg.middle:
            self.right.insert(0, self.middle.pop())

    def evict(self):
        # За однакової частоти обираємо найдавніший буфер.
        victim = min(reversed(self.right), key=self.count.get)
        self.right.remove(victim)
        del self.count[victim]
        dirty = victim in self.dirty
        self.dirty.discard(victim)
        return victim, self.data.pop(victim), dirty
