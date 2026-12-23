"""Pure, no database connection: exact optional locked-stock test guard."""
from types import SimpleNamespace
from unittest import TestCase

from .temuflow_ean_allocation import check_held_test_quantity


class HeldTestQuantityTests(TestCase):
    def test_normal_existing_flow_unchanged_default_off(self):
        check_held_test_quantity(SimpleNamespace(), 3, None, env={})

    def test_only_explicit_one_exact_stage_pinned_kid(self):
        pilot = SimpleNamespace(kid_id=4510, source_ean="4062292005305", pool_id=99, target_ean="1234567890128")
        env = {"APP_ENV": "stage", "WAREHUB_TEMU_PERMANENT_HELD_TEST_ENABLED": "1"}
        check_held_test_quantity(pilot, 1, 1, expected_pool_id=99, expected_target_ean=pilot.target_ean, env=env)
        for result in ((pilot, 2, 1, env), (pilot, True, 1, env), (pilot, 1, True, env),
                       (pilot, 1, None, env), (pilot, 1, 1, {}), (pilot, 1, 1, env | {"APP_ENV": "prod"}),
                       (SimpleNamespace(kid_id=4511, source_ean=pilot.source_ean), 1, 1, env)):
            scope, available, expected, flags = result
            with self.assertRaises(ValueError):
                check_held_test_quantity(scope, available, expected, expected_pool_id=99,
                                         expected_target_ean=pilot.target_ean, env=flags)
        for kwargs in ({"expected_pool_id": 100, "expected_target_ean": pilot.target_ean},
                       {"expected_pool_id": 99, "expected_target_ean": pilot.source_ean}):
            with self.assertRaises(ValueError):
                check_held_test_quantity(pilot, 1, 1, env=env, **kwargs)
