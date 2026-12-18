import logging

from oba import should_run_pre_odoo, timed

_logger = logging.getLogger(__name__)

# scripts/pre_upgrade/190_200/module_changes.json renames product_catalog_aeroo_report to this name.
LEFTOVER = "product_catalog_report"
MODULES = ["product_catalog_aeroo_report"]

# Only on the jump to 20 (this folder is already that jump) and with the module installed.
TARGET_VERSION = 20


@timed
def migrate(cr, version):
    """Delete the not installed row of LEFTOVER in the old database, before the pass.

    Some bases keep a product_catalog_report row of an old Odoo version, uninstallable and with
    no code. It modifies the old database, and can not go after the pass: the rename of
    scripts/pre_upgrade/always/merge_and_renames.py runs before any script of the jump folder,
    and breaks ir_module_module_name_uniq with that row. It stays deleted in the old database
    for good.

    Plain SQL on purpose: this runs on the old database, with the Odoo of the source version.
    """
    if not should_run_pre_odoo(cr, first_target=TARGET_VERSION, last_target=TARGET_VERSION, modules=MODULES):
        return

    cr.execute(
        """
        DELETE FROM ir_module_module
         WHERE name = %s AND state IN ('uninstalled', 'uninstallable')
        RETURNING id
        """,
        (LEFTOVER,),
    )
    ids = [row[0] for row in cr.fetchall()]
    if not ids:
        return
    cr.execute(
        "DELETE FROM ir_model_data WHERE model = 'ir.module.module' AND res_id IN %s",
        (tuple(ids),),
    )
    _logger.info("Deleted the not installed module %s", LEFTOVER)
