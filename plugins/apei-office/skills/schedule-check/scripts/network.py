"""Critical path calculation on a task network, in working days, with exact fractions.

A task takes the span from its start to its finish on a line of working days that begins at 0. The forward pass
gives the earliest times, the backward pass the latest ones; the difference is the float (slack).
"""

import datetime
from fractions import Fraction


class Task:
    def __init__(self, id, name, duration, links, line):
        self.id, self.name, self.duration, self.links, self.line = id, name, duration, links, line
        self.start = self.finish = None      # dates written in the plan
        self.owners, self.percent = [], None
        self.variance = Fraction(0)
        self.early = self.late = self.free = Fraction(0)
        self.followers, self.driver = [], None

    @property
    def early_finish(self):
        return self.early + self.duration

    @property
    def float(self):
        return self.late - self.early

    def label(self):
        return f"{self.id} {self.name}".strip() if self.name != self.id else self.id


def find_cycle(tasks):
    """[id, id, ..., first id] or None; walks without recursion so that long chains are fine."""
    state = dict.fromkeys(tasks, 0)
    for root in tasks:
        if state[root]:
            continue
        path, work = [root], [iter([link[0] for link in tasks[root].links])]
        state[root] = 1
        while work:
            following = next(work[-1], None)
            if following is None:
                state[path.pop()] = 2
                work.pop()
            elif following in tasks and state[following] == 1:
                return [following, *reversed(path[path.index(following):])]
            elif following in tasks and not state[following]:
                state[following] = 1
                path.append(following)
                work.append(iter([link[0] for link in tasks[following].links]))
    return None


def order(tasks):
    """Task ids so that every predecessor comes first. The network must have no cycle."""
    open_links = {id: len(task.links) for id, task in tasks.items()}
    for task in tasks.values():
        task.followers = []
    for task in tasks.values():
        for link in task.links:
            tasks[link[0]].followers.append((task.id, link[1], link[2]))
    ready, result = [id for id in tasks if not open_links[id]], []
    while ready:
        id = ready.pop()
        result.append(id)
        for follower, _, _ in tasks[id].followers:
            open_links[follower] -= 1
            if not open_links[follower]:
                ready.append(follower)
    return result


def earliest(kind, before, task, lag):
    """The earliest start that one dependency allows."""
    return {"FS": before.early_finish + lag, "SS": before.early + lag, "FF": before.early_finish + lag - task.duration, "SF": before.early + lag - task.duration}[kind]


def schedule(tasks, not_before=None):
    """Fills early, late, free, driver of every task; returns the length of the project in working days."""
    sequence = order(tasks)
    for id in sequence:
        task = tasks[id]
        task.early, task.driver = Fraction((not_before or {}).get(id, 0)), None
        for before, kind, lag in task.links:
            start = earliest(kind, tasks[before], task, lag)
            if start > task.early or start == task.early and task.driver is None:
                task.early, task.driver = start, before
    end = max((t.early_finish for t in tasks.values()), default=Fraction(0))
    for id in reversed(sequence):
        task = tasks[id]
        latest, free = end - task.duration, end - task.early_finish
        for follower, kind, lag in task.followers:
            after = tasks[follower]
            latest = min(latest, {"FS": after.late - lag - task.duration, "SS": after.late - lag, "FF": after.late + after.duration - lag - task.duration, "SF": after.late + after.duration - lag}[kind])
            free = min(free, after.early - earliest(kind, task, after, lag))
        task.late, task.free = latest, max(free, Fraction(0))
    return end


def longest_chain(tasks, end):
    """The chain of tasks that decides the finish, first to last."""
    last = min((t for t in tasks.values() if t.early_finish == end), key=lambda t: (t.float, t.line))
    chain = [last]
    while chain[-1].driver:
        chain.append(tasks[chain[-1].driver])
    return chain[::-1]


class Calendar:
    """Working days: weekday numbers (Monday 0) without the holidays."""

    def __init__(self, weekdays=(0, 1, 2, 3, 4), holidays=()):
        self.weekdays, self.holidays = frozenset(weekdays), frozenset(holidays)

    def works(self, day):
        return day.weekday() in self.weekdays and day not in self.holidays

    def next(self, day):
        while not self.works(day):
            day += datetime.timedelta(1)
        return day

    def table(self, start, count):
        """The first `count` working days from `start` on."""
        days, day = [], start
        while len(days) < count:
            if self.works(day):
                days.append(day)
            day += datetime.timedelta(1)
        return days

    def between(self, first, last):
        """Working days from first to last, both counted."""
        if last < first:
            return -self.between(last, first)
        weeks, rest = divmod((last - first).days + 1, 7)
        count = weeks * len(self.weekdays) + sum((first + datetime.timedelta(weeks * 7 + i)).weekday() in self.weekdays for i in range(rest))
        return count - sum(first <= h <= last and h.weekday() in self.weekdays for h in self.holidays)
