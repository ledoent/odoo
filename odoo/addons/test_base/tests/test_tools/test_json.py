# Part of Odoo. See LICENSE file for full copyright and licensing details.
import json
from datetime import UTC, date, datetime
from decimal import Decimal

from odoo.fields import Domain
from odoo.tests import BaseCase
from odoo.tools import json_default, lazy
from odoo.tools.misc import frozendict


class TestJsonDefault(BaseCase):

    def test_values(self):
        for value, expected in (
            (date(2026, 1, 2), '2026-01-02'),
            (datetime(2026, 1, 2, 3, 4, 5, 678), '2026-01-02 03:04:05'),
            (datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC), '2026-01-02 03:04:05'),
            (lazy(lambda: 1), 1),
            (frozendict(a=1), {'a': 1}),
            (b'text', {'content': 'dGV4dA==', 'size': 4}),
            (Domain('a', '=', 1), [['a', '=', 1]]),
            (Decimal('1.5'), 1.5),
            (1j, '1j'),
        ):
            with self.subTest(value=value):
                self.assertEqual(json.loads(json.dumps(value, default=json_default)), expected)
