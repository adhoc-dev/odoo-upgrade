import logging

from oba import should_run_pre_odoo, timed

_logger = logging.getLogger(__name__)

# Odoo 20 replaces ir.model.access with ir.access and only recreates the rules of the modules it
# loads, so the models of these modules are left without access during its run.
MODULES = ["stock_picking_state"]

# Only on the jump to 20 (this folder is already that jump) and with the module installed.
TARGET_VERSION = 20


@timed
def migrate(cr, version):
    """Deactivate the views of MODULES in the old database, before the pass.

    It modifies the old database, and can not go after the pass: the crawler of Odoo
    (base/tests/test_mock_crawl) opens the standard menus as admin after its run, reads the
    models that our views add to them, and fails the request with an AccessError. The backup of
    scripts/pre_odoo/always/010-backup_active_views.py runs before this script, so
    scripts/pre_upgrade/always/reactivate_views.py activates them again on the other side. They
    stay inactive in the old database for good.

    Plain SQL on purpose: this runs on the old database, with the Odoo of the source version.
    """
    if not should_run_pre_odoo(cr, first_target=TARGET_VERSION, last_target=TARGET_VERSION, modules=MODULES):
        return

    cr.execute(
        """
        UPDATE ir_ui_view v
           SET active = false
          FROM ir_model_data d
         WHERE d.model = 'ir.ui.view'
           AND d.res_id = v.id
           AND d.module IN %s
           AND v.active
        """,
        (tuple(MODULES),),
    )
    _logger.info("Deactivated %s view(s) of %s", cr.rowcount, ", ".join(MODULES))
