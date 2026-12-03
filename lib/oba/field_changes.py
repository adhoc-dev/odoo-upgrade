"""Field renames and replaces of the version changes catalog, applied before the ``-u``.

    from oba import apply_field_changes

    def migrate(cr, version):
        apply_field_changes(cr, version)

Public API: :func:`apply_field_changes`.
"""

import logging
import re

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


def _is_field_path(name):
    return isinstance(name, str) and all(part.isidentifier() for part in name.split("."))


def _get_field_changes(changes, to_version):
    """``(change_type, model, old_name, new_name)`` of the jump's field renames and replaces."""
    field_changes = []
    for change in changes.values():
        if not isinstance(change, dict):
            _logger.warning("Skipping malformed catalog entry: %r", change)
            continue
        change_type = change.get("change_type")
        if (
            change.get("major_version_id") != to_version
            or change_type not in ("rename", "replace")
            or change.get("model_type") != "field"
        ):
            continue
        model, old_name, new_name = change.get("model"), change.get("old_name"), change.get("new_name")
        # El catálogo se carga a mano y tiene destinos que no son un campo: dos
        # nombres separados por coma, o un camino con punto.
        if change_type == "rename":
            valid = isinstance(old_name, str) and isinstance(new_name, str) and new_name.isidentifier()
        else:
            # A replace goes from a path of `model` to another one.
            valid = _is_field_path(old_name) and _is_field_path(new_name)
        if not model or not valid:
            _logger.warning("Skipping invalid field %s: %s %s -> %s", change_type, model, old_name, new_name)
            continue
        field_changes.append((change_type, model, old_name, new_name))
    return field_changes


def _replaced_export_path(parts, resolved, model, old_parts, new_parts):
    """The export path ``parts``, which ends in ``old_parts``, with that ending swapped for ``new_parts``.

    None unless the whole path resolves and its ending starts at ``model``.
    """
    start = len(parts) - len(old_parts)
    if len(resolved) != len(parts) or resolved[start].field_model != model:
        return None
    return "/".join(parts[:start] + new_parts)


def _plan_export_lines(lines, existing):
    """Split ``(line_id, export_id, new_name)`` into the lines to rename and the ones to drop.

    A template keeps one column per path: the first line that lands on a path the template does not
    have yet is renamed, and the rest are dropped as duplicates.
    """
    taken = set(existing)
    renamed, dropped = {}, []
    for line_id, export_id, new_name in lines:
        if (export_id, new_name) in taken:
            dropped.append(line_id)
        else:
            taken.add((export_id, new_name))
            renamed[line_id] = new_name
    return renamed, dropped


def _replace_export_paths(cr, model, old_name, new_name):
    """Point the export columns that end in the ``old_name`` path of ``model`` to the ``new_name`` path.

    ``util.update_field_usage`` swaps one field for one field: it cannot turn ``vouchers`` into
    ``picking_id/l10n_ar_delivery_guide_number``.
    """
    old_parts, new_parts = old_name.split("."), new_name.split(".")
    cr.execute(
        """
        SELECT el.id, el.export_id, e.resource, el.name
          FROM ir_exports_line el
          JOIN ir_exports e
            ON e.id = el.export_id
         WHERE el.name ~ %s
         ORDER BY el.id
        """,
        [r"(^|/)%s$" % re.escape("/".join(old_parts))],
    )
    lines = []
    for line_id, export_id, resource, name in cr.fetchall():
        parts = name.split("/")
        resolved = util.resolve_model_fields_path(cr, resource, parts)
        new_path = _replaced_export_path(parts, resolved, model, old_parts, new_parts)
        if new_path:
            lines.append((line_id, export_id, new_path))
    if not lines:
        return
    cr.execute(
        "SELECT export_id, name FROM ir_exports_line WHERE export_id IN %s",
        [tuple({export_id for _, export_id, _ in lines})],
    )
    renamed, dropped = _plan_export_lines(lines, cr.fetchall())
    if renamed:
        util.bulk_update_table(cr, "ir_exports_line", "name", renamed)
    if dropped:
        cr.execute("DELETE FROM ir_exports_line WHERE id IN %s", [tuple(dropped)])
    _logger.info(
        "Export columns of %s.%s -> %s: %s renamed, %s dropped as duplicates",
        model, old_name, new_name, len(renamed), len(dropped),
    )


def _replace_field_usage(cr, model, old_name, new_name):
    util.adapt_domains(cr, model, old_name, new_name)
    _replace_export_paths(cr, model, old_name, new_name)


def _path_exists(cr, model, path):
    parts = path.split(".")
    return len(util.resolve_model_fields_path(cr, model, parts)) == len(parts)


def apply_field_changes(cr, version):
    """Rewrite the customer's references to the catalog's renamed and replaced fields.

    A rename goes through ``util.update_field_usage`` (filters, exports, actions, domains). A replace
    rewrites only domains and export columns: contexts, ``group_by`` and templates keep the old field.
    It has to run before the ``-u``: an export line is only rewritten while the old field is still in
    ``ir_model_fields``. Columns and views are left to the module that renamed the field. A replace is
    applied only where its new path exists: elsewhere the database lacks the module that brings it.
    """
    try:
        from_version, to_version = jump_versions(version)
        field_changes = _get_field_changes(_get_version_changes(from_version, to_version), to_version)
    except Exception:
        # Sin catálogo no se aplica ningún renombre, pero la base actualizada
        # funciona igual: no cortamos el upgrade por esto.
        _logger.exception("Could not read the version changes catalog; no field rename was applied")
        return

    applied = skipped = failed = 0
    for change_type, model, old_name, new_name in field_changes:
        try:
            with cr.savepoint():
                if change_type == "rename":
                    _logger.info("Updating field usage on %s: %s -> %s", model, old_name, new_name)
                    util.update_field_usage(cr, model, old_name, new_name)
                elif _path_exists(cr, model, new_name):
                    _logger.info("Replacing field usage on %s: %s -> %s", model, old_name, new_name)
                    _replace_field_usage(cr, model, old_name, new_name)
                else:
                    _logger.info("Skipping field replace on %s: %s -> %s, the new path does not exist", model, old_name, new_name)
                    skipped += 1
                    continue
        except Exception as error:
            # A hand-loaded entry must not stop the upgrade either: skip it and report it.
            _logger.exception("Could not %s %s.%s -> %s", change_type, model, old_name, new_name)
            log_message(
                cr, "Field %s %s.%s -> %s failed: %s" % (change_type, model, old_name, new_name, error), "warning", module="base"
            )
            failed += 1
            continue
        applied += 1

    _logger.info(
        "Applied %s of %s field changes from %s to %s (%s skipped, %s failed)",
        applied, len(field_changes), from_version, to_version, skipped, failed,
    )
    if failed and not applied:
        # Every change failing points at the helper, not at the catalog: export columns get lost as before.
        log_message(cr, "No field change of the catalog could be applied (%s failed)" % failed, "error", module="base")
