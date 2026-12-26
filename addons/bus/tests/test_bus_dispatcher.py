# Part of Odoo. See LICENSE file for full copyright and licensing details.
import contextvars
import queue
from unittest.mock import patch

from odoo.addons.bus.bus_dispatcher import BusDispatcher
from odoo.tests import BaseCase


class TestBusDispatcherThreads(BaseCase):
    def test_threads_do_not_keep_the_request_that_starts_them(self):
        """ They would on a free-threaded build, where threads inherit the context. """
        request = contextvars.ContextVar("request", default=None)
        seen = queue.Queue()

        def look(_dispatcher):
            seen.put(request.get())

        self.addCleanup(request.reset, request.set("a websocket request"))
        with patch.object(BusDispatcher, "run", look), patch.object(BusDispatcher, "_worker_run", look):
            BusDispatcher()._ensure_started()
            threads = 1 + BusDispatcher.THREADED_POOL_SIZE
            self.assertEqual([seen.get(timeout=10) for _ in range(threads)], [None] * threads)
