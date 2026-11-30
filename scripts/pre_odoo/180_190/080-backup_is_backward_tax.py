import logging

from oba import create_backup, should_back_up

_logger = logging.getLogger(__name__)

# is_backward_tax lo declara en 18 l10n_ar_tax_settlement_backward_comp, que en 19 no existe: el
# pase da la columna por obsoleta y la borra con su dato, y l10n_ar_account_reports_backward_comp
# la recrea vacía al instalarse. Se respalda acá y se repone del otro lado del pase desde su
# post_init_hook (odoo-argentina-ee, l10n_ar_account_reports_backward_comp/hooks.py).
BACKUP_TABLE = "account_tax_is_backward_tax_bu"
# Único salto donde el campo cambia de módulo dueño. La carpeta 180_190 ya lo acota; el rango se
# declara igual para que el gate tenga la misma forma que el resto de los pre-odoo.
TARGET_VERSION = 19


def migrate(cr, version):
    """Respalda los impuestos marcados con is_backward_tax antes de que el pase borre la columna.

    El gate es la existencia de la columna, no el módulo: el dato a respaldar es la columna,
    exista quien exista el módulo que la declara.

    Sin `odoo.upgrade.util` ni `odoo.tools.SQL` a propósito: esto corre sobre la base vieja,
    con el Odoo de la versión de origen.
    """
    # Borra la _bu antes del gate: una tabla de una corrida anterior no puede viajar en un
    # request al que el script no aplica.
    if not should_back_up(cr, BACKUP_TABLE, first_target=TARGET_VERSION, last_target=TARGET_VERSION):
        return
    cr.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_name = 'account_tax' AND column_name = 'is_backward_tax'"
    )
    if not cr.fetchone():
        _logger.info("account_tax no tiene is_backward_tax, nada que respaldar")
        return
    backed_up = create_backup(cr, BACKUP_TABLE, "SELECT id FROM account_tax WHERE is_backward_tax")
    _logger.info("Respaldados %s impuestos con is_backward_tax en %s", backed_up, BACKUP_TABLE)
