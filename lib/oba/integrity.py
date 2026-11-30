"""Invariants of the upgrade (``IntegrityCase``) that start at a target version.

    from oba.integrity import IntegrityCase

    class TestActiveCompanies(IntegrityCase):
        def invariant(self):
            ...

Below ``FIRST_TARGET_VERSION`` the upgrade line that compares the old and the new database
still does it, so the invariant skips its prepare and its check. Skipping only the prepare
would leave the check without a value.

The target is the one of the whole series, which the provider passes in
``ODOO_UPG_DB_TARGET_VERSION`` (the variable ``odoo.upgrade.testing`` already reads for
``change_version``): the prepare runs on the original database, before the first jump. Without
it (runbot, a local run) the prepare runs and the check takes the running Odoo.

Not exported from ``oba``: it imports ``odoo.upgrade.testing``, and the pre_odoo scripts import
``oba`` with Odoo versions that may not have it.
"""

import os
import re

from odoo import release
from odoo.upgrade import testing

from .gates import FIRST_TARGET_VERSION, _in_target_range

TARGET_ENV = "ODOO_UPG_DB_TARGET_VERSION"


class IntegrityCase(testing.IntegrityCase, abstract=True):
    FIRST_TARGET_VERSION = FIRST_TARGET_VERSION
    LAST_TARGET_VERSION = None

    def test_prepare(self):
        target = series_target()
        if target is not None:
            self._skip_out_of_range(target)
        super().test_prepare()

    def test_check(self):
        self._skip_out_of_range(series_target() or release.version_info[0])
        super().test_check()

    def _skip_out_of_range(self, target):
        if not _in_target_range(target, self.FIRST_TARGET_VERSION, self.LAST_TARGET_VERSION):
            self.skipTest("an upgrade to %s, out of the target versions of this invariant" % target)


def series_target():
    """Major version the series upgrades to, or ``None`` outside a provider run."""
    match = re.search(r"\d+", os.environ.get(TARGET_ENV) or "")
    return int(match.group()) if match else None
