"""Bounded intent queue: replace consecutive pointer deltas, preserve click barriers."""

import asyncio
from collections import deque


class IntentQueue:
    def __init__(self, maxsize=32):
        self.items = deque()
        self.maxsize = maxsize
        self.ready = asyncio.Event()

    @staticmethod
    def key(p):
        return (p.session, p.scene_revision, p.target_slot, p.action)

    def put_nowait(self, item):
        p, _ = item
        if (
            self.items
            and p.action in (17, 20)
            and self.key(self.items[-1][0]) == self.key(p)
        ):
            self.items[-1] = item
            self.ready.set()
            return
        if len(self.items) >= self.maxsize:
            raise asyncio.QueueFull
        self.items.append(item)
        self.ready.set()

    async def get(self):
        while not self.items:
            await self.ready.wait()
        item = self.items.popleft()
        if not self.items:
            self.ready.clear()
        return item

    def task_done(self):
        pass

    def qsize(self):
        return len(self.items)
