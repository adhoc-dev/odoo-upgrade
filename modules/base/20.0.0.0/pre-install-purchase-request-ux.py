"""Install purchase_request_ux on the databases that already have purchase_request.

From 20.0, purchase_request_ux is auto_install on purchase_request. That only
reaches a database that installs purchase_request from now on: the module
already exists in the 19.0 addons path, so the auto discovery of the upgrade
sees it as known and never triggers its auto_install.

It has to live in `base`: during a major upgrade `force_install_module` refuses
to run anywhere else, and here it only records the mark, which
`base/0.0.0/post-01-modules-auto-discovery.py` consumes.
"""

import logging

from odoo.upgrade import util

from oba import log_message, timed

_logger = logging.getLogger(__name__)

MODULE = "purchase_request_ux"
NEEDS = "purchase_request"
REASON = "purchase_request installs it from 20.0"


@timed
def migrate(cr, version):
    if not util.module_installed(cr, NEEDS) or util.module_installed(cr, MODULE):
        return

    cr.execute("SELECT 1 FROM ir_module_module WHERE name = %s", [MODULE])
    if not cr.rowcount:
        log_message(
            cr,
            f"No se pudo instalar {MODULE} porque falta en el addons path: hay que sumarlo e "
            "instalarlo, porque sin él la base no tiene el permiso extendido de Solicitudes "
            "de compra.",
            "warning",
            module=NEEDS,
        )
        return

    util.force_install_module(cr, MODULE, reason=REASON)
    _logger.info("%s marked for install", MODULE)
