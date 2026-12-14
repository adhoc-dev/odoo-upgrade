#!/usr/bin/env python3
"""The FAIL lines of `integrity.sh check`, which the provider reads.

It runs the script with a fake Odoo that prints a log. Run it by hand, like
test_expected_lib.py:

    python3 tests/post_odu/test_integrity_sh.py
"""

import os
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "integrity.sh")

FAILED = """\
2026-12-14 19:04:49,601 120 INFO odoo odoo.upgrade.testing: Calling TestForcedFail.check
2026-12-14 19:04:49,603 120 ERROR odoo odoo.upgrade.base.tests.test_integrity_forced_fail: FAIL: TestForcedFail.test_check
Traceback (most recent call last):
  File "/home/odoo/src/odoo-upgrade/lib/oba/integrity.py", line 51, in check
    return super().check(value)
AssertionError: '19.0' != '20.0'
- 19.0
+ 20.0
 : Invariante de prueba: falla siempre

2026-12-14 19:04:49,606 120 INFO odoo odoo.upgrade.base.tests.test_integrity_internal_users: Starting TestInternalUsers.test_check ...
2026-12-14 19:04:49,620 120 INFO odoo odoo.upgrade.testing: No value found for product.tests.test_integrity_products.TestProducts, skipping check
"""

GREEN = """\
2026-12-14 19:04:49,629 120 INFO odoo odoo.upgrade.testing: Calling TestSaasClientL10nModules.check
2026-12-14 19:04:49,633 120 INFO odoo odoo.tests.result: 0 failed, 0 error(s) of 1 tests when loading database 'odoo'
"""


def check(log):
    with tempfile.TemporaryDirectory() as tmp:
        fake = os.path.join(tmp, "odoo")
        with open(os.path.join(tmp, "log"), "w") as f:
            f.write(log)
        with open(fake, "w") as f:
            f.write(f"#!/bin/sh\ncat {tmp}/log\n")
        os.chmod(fake, 0o755)
        result = subprocess.run(
            ["bash", SCRIPT, "check", "db"],
            env={**os.environ, "ODOO_BIN": fake},
            capture_output=True,
            check=False,
            text=True,
        )
    return result.returncode, [
        line for line in result.stdout.splitlines() if line.startswith("=== integrity")
    ]


class TestIntegrityCheck(unittest.TestCase):
    def test_a_failure_names_the_file_of_the_invariant(self):
        code, lines = check(FAILED)
        self.assertEqual(code, 1)
        self.assertEqual(
            lines,
            [
                (
                    "=== integrity: FAIL modules/base/tests/test_integrity_forced_fail.py::TestForcedFail: "
                    "Invariante de prueba: falla siempre; AssertionError: '19.0' != '20.0' ==="
                ),
                (
                    "=== integrity: FAIL modules/product/tests/test_integrity_products.py::TestProducts: "
                    "no value saved, nothing was compared ==="
                ),
            ],
        )

    def test_green(self):
        self.assertEqual(check(GREEN), (0, []))


if __name__ == "__main__":
    unittest.main()
