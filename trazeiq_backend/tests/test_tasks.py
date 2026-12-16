import threading

from django.test import SimpleTestCase, override_settings

from trazeiq_backend.tasks import defer, wait_for_idle


class DeferTests(SimpleTestCase):
    def test_sync_mode_runs_inline_and_returns_result(self):
        calls = []

        def work(value):
            calls.append(value)
            return value * 2

        self.assertEqual(defer(work, 21), 42)
        self.assertEqual(calls, [21])

    @override_settings(SIDE_EFFECTS_ASYNC=True, SIDE_EFFECT_WORKERS=1)
    def test_async_mode_runs_off_the_calling_thread(self):
        done = threading.Event()
        seen = {}

        def work():
            seen["thread"] = threading.current_thread().name
            done.set()

        self.assertTrue(defer(work))
        self.assertTrue(done.wait(2))
        self.assertTrue(wait_for_idle(2))
        self.assertNotEqual(seen["thread"], threading.current_thread().name)

    @override_settings(SIDE_EFFECTS_ASYNC=True, SIDE_EFFECT_WORKERS=1)
    def test_failure_does_not_kill_the_worker(self):
        done = threading.Event()

        def boom():
            raise RuntimeError("side effect exploded")

        def after():
            done.set()

        self.assertTrue(defer(boom))
        self.assertTrue(defer(after))
        self.assertTrue(done.wait(2))
        self.assertTrue(wait_for_idle(2))
