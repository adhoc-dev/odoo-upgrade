"""Field renames of the version changes catalog, applied before the ``-u``.

    from oba import apply_field_renames

    def migrate(cr, version):
        apply_field_renames(cr, version)

Public API: :func:`apply_field_renames`.
"""

import logging

import requests

from odoo.upgrade import util

from .jump import jump_versions
from .output import log_message

_logger = logging.getLogger(__name__)

# Catálogo de cambios entre versiones que mantiene el equipo en adhoc.adhoc.inc
# (el dominio .ar redirige ahí).
CHANGES_URL = "https://adhoc.adhoc.ar/version_changes/%s/%s"
REQUEST_TIMEOUT = 60


def _get_version_changes(from_version, to_version):
    url = CHANGES_URL % (from_version.replace(".", ""), to_version.replace(".", ""))
    response = requests.get(url, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    return response.json()


def _get_field_renames(changes, to_version):
    renames = []
    for change in changes.values():
        if not isinstance(change, dict):
            _logger.warning("Skipping malformed catalog entry: %r", change)
            continue
        if (
            change.get("major_version_id") != to_version
            or change.get("change_type") != "rename"
            or change.get("model_type") != "field"
        ):
            continue
        model, old_name, new_name = change.get("model"), change.get("old_name"), change.get("new_name")
        # El catálogo se carga a mano y tiene destinos que no son un campo: dos
        # nombres separados por coma, o un camino con punto.
        if not model or not isinstance(old_name, str) or not isinstance(new_name, str) or not new_name.isidentifier():
            _logger.warning("Skipping invalid field rename: %s %s -> %s", model, old_name, new_name)
            continue
        renames.append((model, old_name, new_name))
    return renames


def apply_field_renames(cr, version):
    """Rewrite the customer's references (filters, exports, actions, domains) to the catalog's renamed fields.

    It has to run before the ``-u``: an export line is only rewritten while the old field is still in
    ``ir_model_fields``. Columns and views are left to the module that renamed the field.
    """
    try:
        from_version, to_version = jump_versions(version)
        renames = _get_field_renames(_get_version_changes(from_version, to_version), to_version)
    except Exception:
        # Sin catálogo no se aplica ningún renombre, pero la base actualizada
        # funciona igual: no cortamos el upgrade por esto.
        _logger.exception("Could not read the version changes catalog; no field rename was applied")
        return

    applied = 0
    for model, old_name, new_name in renames:
        _logger.info("Updating field usage on %s: %s -> %s", model, old_name, new_name)
        try:
            with cr.savepoint():
                util.update_field_usage(cr, model, old_name, new_name)
        except Exception as error:
            # A hand-loaded entry must not stop the upgrade either: skip it and report it.
            _logger.exception("Could not rename %s.%s -> %s", model, old_name, new_name)
            log_message(cr, "Field rename %s.%s -> %s failed: %s" % (model, old_name, new_name, error), "warning", module="base")
            continue
        applied += 1

    _logger.info("Applied %s of %s field renames from %s to %s", applied, len(renames), from_version, to_version)
    if renames and not applied:
        # Every rename failing points at the helper, not at the catalog: export columns get lost as before.
        log_message(cr, "No field rename of the catalog could be applied (%s failed)" % len(renames), "error", module="base")
