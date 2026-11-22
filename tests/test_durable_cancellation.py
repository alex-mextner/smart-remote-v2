"""Actual executor/file cancellation ordering, without a physical HA install."""

import asyncio
from pathlib import Path
import sys
import tempfile
import threading
import unittest

from homeassistant.core import HomeAssistant
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'integration'))
from custom_components.smart_remote_v2.durable import DurableState


class DurableCancellationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.hass=HomeAssistant(self.temp.name)
        self.storage=DurableState(self.hass,Path(self.temp.name)/'state.json')

    async def asyncTearDown(self):
        await self.hass.async_stop(force=True)
        self.temp.cleanup()

    async def test_cancelled_executor_write_cannot_overwrite_newer_state(self):
        entered=threading.Event(); release=threading.Event(); original=self.storage._write
        def delayed(payload):
            if b'"revision":1' in payload:
                entered.set()
                if not release.wait(3): raise RuntimeError('test release missing')
            original(payload)
        self.storage._write=delayed
        old=asyncio.create_task(self.storage.async_save({'revision':1}))
        new=None
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait,2))
            old.cancel()
            await asyncio.sleep(.01)
            old.cancel()  # A second cancellation must not release the write lock either.
            new=asyncio.create_task(self.storage.async_save({'revision':2}))
            await asyncio.sleep(.03)
            blocked=not new.done()
            release.set()
            with self.assertRaises(asyncio.CancelledError): await old
            await new
            # The delayed physical file write must have drained before next save.
            self.assertEqual(await self.storage.async_load(),{'revision':2})
            self.assertTrue(blocked)
        finally:
            release.set()
            await asyncio.gather(old,*([] if new is None else [new]),return_exceptions=True)

    async def test_cancelled_write_failure_still_poison_blocks_followups(self):
        entered=threading.Event(); release=threading.Event()
        def failed(payload):
            entered.set(); release.wait(3); raise OSError('injected storage failure')
        self.storage._write=failed
        task=asyncio.create_task(self.storage.async_save({'revision':1}))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait,2))
            task.cancel(); await asyncio.sleep(.01); release.set()
            with self.assertRaises(OSError): await task
            self.assertTrue(self.storage.faulted)
            with self.assertRaises(OSError): await self.storage.async_save({'revision':2})
        finally:
            release.set(); await asyncio.gather(task,return_exceptions=True)


if __name__=='__main__': unittest.main()
