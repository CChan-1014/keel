import asyncio
import unittest

from .sources import Feed


class CachedFetchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.feed = Feed()

    async def asyncTearDown(self):
        await self.feed.aclose()

    async def test_one_caller_cancelling_does_not_cancel_the_shared_fetch(self):
        release, calls = asyncio.Event(), []

        async def slow():
            calls.append(1)
            await release.wait()
            return 'value'

        first = asyncio.create_task(self.feed.cached('k', 60, slow))
        second = asyncio.create_task(self.feed.cached('k', 60, slow))
        await asyncio.sleep(0.01)
        first.cancel()                       # e.g. the browser tab that asked first was closed
        await asyncio.sleep(0.01)
        release.set()
        self.assertEqual(await second, 'value')
        self.assertEqual(len(calls), 1)      # still one shared fetch
        self.assertEqual(await self.feed.cached('k', 60, slow), 'value')   # and it was cached

    async def test_a_cancelled_fetch_does_not_poison_the_key(self):
        async def hang():
            await asyncio.sleep(60)

        waiter = asyncio.create_task(self.feed.cached('k', 60, hang))
        await asyncio.sleep(0.01)
        self.feed.inflight['k'].cancel()     # the shared task itself dies (shutdown, a stray cancel)
        with self.assertRaises(asyncio.CancelledError):
            await waiter
        await asyncio.sleep(0.01)
        self.assertNotIn('k', self.feed.inflight)

        async def ok():
            return 'recovered'
        self.assertEqual(await self.feed.cached('k', 60, ok), 'recovered')

    async def test_failed_refresh_keeps_the_previous_copy_and_marks_it_stale(self):
        async def good():
            return 'old'
        self.assertEqual(await self.feed.cached('k', 0, good), 'old')

        async def boom():
            raise RuntimeError('provider down')
        self.assertEqual(await self.feed.cached('k', 0, boom), 'old')
        self.assertIn('k', self.feed.stale_keys)
        self.assertNotIn('k', self.feed.inflight)

    async def test_first_ever_failure_propagates_and_is_not_cached(self):
        async def boom():
            raise RuntimeError('provider down')
        with self.assertRaises(RuntimeError):
            await self.feed.cached('k', 60, boom)
        self.assertNotIn('k', self.feed.inflight)


if __name__ == '__main__':
    unittest.main()
