# Part of Odoo. See LICENSE file for full copyright and licensing details.
import gc
import weakref
from unittest.mock import patch

from odoo.orm.registry import Registry
from odoo.tests import BaseCase
from odoo.tools import gc as odoo_gc


class Node:
    def __init__(self):
        self.cycle = self


class TestFreeze(BaseCase):

    def setUp(self):
        super().setUp()
        if odoo_gc._frozen:  # by the registry that runs this test
            odoo_gc.unfreeze()
            self.addCleanup(odoo_gc.freeze)
        self.addCleanup(odoo_gc.unfreeze)
        self.gil = self.startPatcher(patch('sys._is_gil_enabled', return_value=False, create=True))

    def test_frozen_until_unfrozen(self):
        node = Node()
        ref = weakref.ref(node)
        odoo_gc.freeze()
        self.assertGreater(gc.get_freeze_count(), 0)
        self.assertFalse(odoo_gc.freeze_helps(), "all is frozen already")

        del node
        gc.collect()
        self.assertIsNotNone(ref(), "a frozen cycle is not collected")
        odoo_gc.unfreeze()
        gc.collect()
        self.assertIsNone(ref(), "once unfrozen, it is")

    def test_garbage_is_not_frozen(self):
        ref = weakref.ref(Node())
        odoo_gc.freeze()
        self.assertIsNone(ref())

    def test_nothing_happens_with_the_gil(self):
        self.gil.return_value = True
        odoo_gc.freeze()
        self.assertEqual(gc.get_freeze_count(), 0)

    def test_replaced_registry_in_use(self):
        """ A request can still use the registry that another one replaced. """
        current, replaced = (object.__new__(Registry) for _ in range(2))
        replaced.cycle = replaced
        ref = weakref.ref(replaced)
        self.patch(Registry, 'registries', {'db': current})
        self.patch(Registry, '_instances', [weakref.ref(current), ref])

        Registry.freeze()
        self.assertEqual(gc.get_freeze_count(), 0, "it would never be freed")

        del replaced
        Registry.freeze()
        self.assertIsNone(ref())
        self.assertGreater(gc.get_freeze_count(), 0)
