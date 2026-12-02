import logging

from odoo.upgrade import util

from oba import log_message

_logger = logging.getLogger(__name__)

MODULE = "l10n_ar_stock_ux"
# Columns that our l10n_ar_stock declared in 18 and that l10n_ar_stock_ux declares in 19, and
# the _bu tables of scripts/pre_odoo/180_190/070-backup_l10n_ar_stock_fields.py.
OWN_COLUMNS = [
    ("stock_lot", "dispatch_number"),
    ("stock_picking", "dispatch_number"),
    ("stock_picking", "cot"),
    ("res_company", "arba_cot"),
    ("product_template", "arba_code"),
    ("uom_uom", "arba_code"),
]
BACKUP_TABLES = sorted({f"{table}_l10n_ar_stock_bu" for table, _column in OWN_COLUMNS})


def migrate(cr, version):
    """Instala l10n_ar_stock_ux en el mismo -u cuando la base usaba nuestro l10n_ar_stock.

    En 19 los campos de nuestro l10n_ar_stock (dispatch_number, cot, arba_code, …) los declara
    l10n_ar_stock_ux. Si ese módulo no entra en el -u, al final de la carga Odoo da esos campos
    por huérfanos y borra las columnas con su dato, después del end-migration de
    l10n_ar_stock que los repone; si se instala después, las recrea vacías. Marcándolo acá, el
    -u lo instala en la misma pasada y las columnas quedan con su dueño.

    Aunque l10n_ar_stock_ux es auto_install de l10n_ar_stock, en el -u del pase no se instala
    solo: en el log no aparece y los campos se borran.

    Chequea la fila en ir_module_module y no el addons path: la registra la auto-discovery de
    always/merge_and_renames.py, que corre antes y saltea los módulos con una dependencia que
    falta. Forzar uno de esos cortaría el -u.
    """
    _logger.info("Running pre-upgrade script 'l10n_ar_stock_ux_install' for version %s", version)

    if util.module_installed(cr, MODULE):
        return

    used = any(util.column_exists(cr, table, column) for table, column in OWN_COLUMNS) or any(
        util.table_exists(cr, table) for table in BACKUP_TABLES
    )
    if not used:
        _logger.info("Sin campos de nuestro l10n_ar_stock: no se instala %s", MODULE)
        return

    cr.execute("SELECT 1 FROM ir_module_module WHERE name = %s", [MODULE])
    if not cr.rowcount:
        log_message(
            cr,
            f"{MODULE} no se puede instalar (falta en el addons path o una de sus dependencias): "
            "dispatch_number, cot y arba_code se pierden en el -u",
            "warning",
            module="l10n_ar_stock",
        )
        return

    util.force_install_module(cr, MODULE, reason="the database used the fields of our l10n_ar_stock")
