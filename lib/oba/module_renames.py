"""Rename our modules that share their name with an Odoo module of the target version.

If the base reaches Odoo with the real name, its platform upgrades the module as if it were
its own: it runs its migration on our data and deletes our views and fields. Renamed, Odoo
does not know the module and leaves it as it is. The real name goes back on the other side,
in the ``module_changes.json`` of the jump.

Plain SQL: it runs in pre_odoo scripts, with the Odoo of the source version.
"""

import logging

from .output import log_message

_logger = logging.getLogger(__name__)


def rename_modules(cr, renames):
    """Rename each module of ``renames``, with its xmlids and the dependencies on it.

    SQL version of the rename of ``openupgradelib.update_module_names``. The UPDATEs are a
    no-op for a module that is not in the database.

    :param renames: ``(old, new)`` module name pairs
    :returns: the ``old`` names it renamed
    """
    renamed = []
    for old, new in renames:
        # Odoo already renamed ours on an earlier hop: the real-name row is its own module
        cr.execute("SELECT 1 FROM ir_module_module WHERE name = %s", (new,))
        if cr.fetchone():
            cr.execute("SELECT 1 FROM ir_module_module WHERE name = %s AND state = 'installed'", (old,))
            if cr.fetchone():
                log_message(
                    cr,
                    "%s ya existe y %s está instalado: no se renombró. Revisar si %s es el de Odoo o el nuestro."
                    % (new, old, old),
                    "warning",
                    module=old,
                )
            else:
                _logger.info("Module %s already exists, %s is left as is", new, old)
            continue
        cr.execute("UPDATE ir_module_module SET name = %s WHERE name = %s", (new, old))
        if cr.rowcount:
            _logger.info("Renamed module %s to %s", old, new)
            renamed.append(old)
        cr.execute(
            """
            UPDATE ir_model_data
               SET name = %s
             WHERE name = %s AND module = 'base' AND model = 'ir.module.module'
            """,
            ("module_%s" % new, "module_%s" % old),
        )
        cr.execute("UPDATE ir_model_data SET module = %s WHERE module = %s", (new, old))
        cr.execute("UPDATE ir_module_module_dependency SET name = %s WHERE name = %s", (new, old))
    return renamed
