import logging

from odoo.tools import SQL
from odoo.upgrade import util

from oba import add_customer_note, log_message, timed

_logger = logging.getLogger(__name__)


@timed
def migrate(cr, version):
    """Copy the jurisdiction and the withholding sequence of the AR taxes to their tax group.

    In 20 l10n_ar_tax keeps both in account.tax.group, and the tax reads them from there: the jurisdiction
    for every AR tax, the sequence only for the supplier withholdings (a customer withholding carries the
    number of the customer's certificate). This runs before the module is loaded, so the groups already
    have the values when the tax fields become computed from them.

    A group takes a value when all its AR taxes that have one agree; the sequence is compared among its
    supplier withholdings only. A tax without value takes the one of its group, and the log lists it. When
    two taxes have different values the script does not choose: the group stays empty, a warning lists it,
    and the customer note lists it to the customer, who sets the value on the group.
    """
    _logger.info("Running pre-migration for l10n_ar_tax version %s", version)
    if not util.table_exists(cr, "account_tax_group"):
        return
    util.create_column(cr, "account_tax_group", "l10n_ar_state_id", "int4")
    util.create_column(cr, "account_tax_group", "withholding_sequence_id", "int4")

    supplier_withholdings = SQL("t.type_tax_use = 'purchase' AND COALESCE(t.is_withholding_tax, FALSE)")
    _copy_to_group(cr, "l10n_ar_state_id", SQL("TRUE"), "jurisdiction")
    _copy_to_group(cr, "withholding_sequence_id", supplier_withholdings, "withholding sequence")
    add_customer_note(
        cr,
        {
            "l10n_ar_tax_grupos_sin_jurisdiccion": _groups_left_empty(
                cr,
                "l10n_ar_state_id",
                SQL("TRUE"),
                SQL("LEFT JOIN res_country_state v ON v.id = t.l10n_ar_state_id"),
                "jurisdiccion",
            ),
            "l10n_ar_tax_grupos_sin_secuencia": _groups_left_empty(
                cr,
                "withholding_sequence_id",
                supplier_withholdings,
                SQL("LEFT JOIN ir_sequence v ON v.id = t.withholding_sequence_id"),
                "secuencia",
                lambda sequence_id: {"proximo_numero": _next_number(cr, sequence_id)},
            ),
        },
    )
    _warn_lost_sequences(cr)


def _copy_to_group(cr, column, taxes_filter, label):
    # Groups whose AR taxes (of the filter) have some value: the ones with a single value take it, and
    # their taxes without value get it too; the rest are warned.
    query = SQL(
        """
        WITH groups AS (
            SELECT t.tax_group_id AS group_id,
                   count(DISTINCT t.%(column)s) AS n_values,
                   max(t.%(column)s) AS value,
                   array_agg(t.id) FILTER (WHERE t.%(column)s IS NULL) AS taxes_without_value,
                   string_agg(t.id || ':' || COALESCE(t.%(column)s::text, '-'), ', ' ORDER BY t.id) AS detail
              FROM account_tax t
              JOIN res_country co ON co.id = t.country_id
             WHERE co.code = 'AR'
               AND t.tax_group_id IS NOT NULL
               AND %(taxes_filter)s
             GROUP BY t.tax_group_id
            HAVING count(t.%(column)s) > 0
        ), updated AS (
            UPDATE account_tax_group g
               SET %(column)s = groups.value
              FROM groups
             WHERE g.id = groups.group_id
               AND groups.n_values = 1
               AND g.%(column)s IS NULL
            RETURNING g.id
        )
        SELECT (SELECT count(*) FROM updated),
               (SELECT array_agg(groups.group_id || ' (' || groups.detail || ')' ORDER BY groups.group_id)
                  FROM groups
                 WHERE groups.n_values > 1),
               (SELECT array_agg(tax_id ORDER BY tax_id)
                  FROM groups, unnest(groups.taxes_without_value) AS tax_id
                 WHERE groups.n_values = 1)
        """,
        column=SQL.identifier(column),
        taxes_filter=taxes_filter,
    )
    cr.execute(query)
    n_updated, conflicts, filled_tax_ids = cr.fetchone()
    _logger.info("%s AR tax groups took the %s of their taxes", n_updated, label)
    if filled_tax_ids:
        # The update does not recompute the taxes from their group, so they get the value here.
        cr.execute(
            SQL(
                """
                UPDATE account_tax t
                   SET %(column)s = g.%(column)s
                  FROM account_tax_group g
                 WHERE g.id = t.tax_group_id
                   AND t.id = ANY(%(tax_ids)s)
                """,
                column=SQL.identifier(column),
                tax_ids=filled_tax_ids,
            )
        )
        log_message(
            cr,
            "%s AR taxes without %s take the one of their tax group (account.tax ids %s)"
            % (len(filled_tax_ids), label, filled_tax_ids),
            module="l10n_ar_tax",
        )
    if conflicts:
        log_message(
            cr,
            "%s AR tax groups have taxes with a different %s and were left without one: set it on the group "
            "(account.tax.group id (account.tax id:value, ...)): %s" % (len(conflicts), label, "; ".join(conflicts)),
            "warning",
            module="l10n_ar_tax",
        )


def _translated(column):
    return SQL("COALESCE(%(c)s->>'es_AR', %(c)s->>'es_419', %(c)s->>'en_US')", c=column)


def _groups_left_empty(cr, column, taxes_filter, value_join, value_key, extra=None):
    """The groups left without a value because their taxes disagree, for the customer note.

    Each one with its company and its taxes (of the filter), each tax with the value it had and what
    ``extra`` adds from the id of that value. Always a list, also an empty one: then the note has
    nothing to say.
    """
    cr.execute(
        SQL(
            """
            WITH conflicts AS (
                SELECT t.tax_group_id AS group_id
                  FROM account_tax t
                  JOIN res_country co ON co.id = t.country_id
                 WHERE co.code = 'AR'
                   AND %(taxes_filter)s
                 GROUP BY t.tax_group_id
                HAVING count(DISTINCT t.%(column)s) > 1
            )
            SELECT g.id, %(group_name)s, c.name, %(tax_name)s, v.name, v.id
              FROM conflicts
              JOIN account_tax_group g ON g.id = conflicts.group_id
              LEFT JOIN res_company c ON c.id = g.company_id
              JOIN account_tax t ON t.tax_group_id = g.id
              JOIN res_country co ON co.id = t.country_id
              %(value_join)s
             WHERE g.%(column)s IS NULL
               AND co.code = 'AR'
               AND %(taxes_filter)s
             ORDER BY c.name, %(group_name)s, g.id, %(tax_name)s, t.id
            """,
            column=SQL.identifier(column),
            taxes_filter=taxes_filter,
            value_join=value_join,
            group_name=_translated(SQL("g.name")),
            tax_name=_translated(SQL("t.name")),
        )
    )
    groups = {}
    for group_id, group_name, company, tax_name, value, value_id in cr.fetchall():
        group = groups.setdefault(group_id, {"compania": company, "grupo": group_name, "impuestos": []})
        tax = {"impuesto": tax_name, value_key: value}
        if extra:
            tax.update(extra(value_id))
        group["impuestos"].append(tax)
    return list(groups.values())


def _next_number(cr, sequence_id):
    """The number the sequence gives next, without consuming it: what Odoo shows as its next number.

    The customer chooses the sequence of the group by it: the highest one does not repeat issued numbers.
    """
    if not sequence_id:
        return None
    cr.execute(
        SQL("SELECT implementation, number_next, use_date_range FROM ir_sequence WHERE id = %s", sequence_id)
    )
    implementation, number_next, use_date_range = cr.fetchone()
    pg_sequence = "ir_sequence_%03d" % sequence_id
    if use_date_range:
        cr.execute(
            SQL(
                """
                SELECT id, number_next
                  FROM ir_sequence_date_range
                 WHERE sequence_id = %s AND date_from <= CURRENT_DATE AND date_to >= CURRENT_DATE
                 ORDER BY date_from DESC
                 LIMIT 1
                """,
                sequence_id,
            )
        )
        row = cr.fetchone()
        if not row:
            # Odoo creates the range of the year on the next number, starting from 1.
            return 1
        range_id, number_next = row
        pg_sequence = "ir_sequence_%03d_%03d" % (sequence_id, range_id)
    cr.execute(SQL("SELECT to_regclass(%s)", pg_sequence))
    if implementation != "standard" or not cr.fetchone()[0]:
        return number_next
    cr.execute(
        SQL(
            "SELECT last_value, is_called, (SELECT increment_by FROM pg_sequences WHERE sequencename = %s) FROM %s",
            pg_sequence,
            SQL.identifier(pg_sequence),
        )
    )
    last_value, is_called, increment_by = cr.fetchone()
    return last_value + increment_by if is_called else last_value


def _warn_lost_sequences(cr):
    """Only supplier withholdings take the sequence of their group: any other AR tax loses the one it had.

    The update does not recompute the taxes, so the sequence is removed here.
    """
    cr.execute(
        SQL(
            """
            WITH lost AS (
                UPDATE account_tax t
                   SET withholding_sequence_id = NULL
                  FROM res_country co
                 WHERE co.id = t.country_id
                   AND co.code = 'AR'
                   AND t.withholding_sequence_id IS NOT NULL
                   AND NOT (t.type_tax_use = 'purchase' AND COALESCE(t.is_withholding_tax, FALSE))
                RETURNING t.id
            )
            SELECT array_agg(id ORDER BY id) FROM lost
            """
        )
    )
    tax_ids = cr.fetchone()[0]
    if tax_ids:
        log_message(
            cr,
            "%s AR taxes that are not supplier withholdings lose their withholding sequence: their number is "
            "entered on each payment (account.tax ids %s)" % (len(tax_ids), tax_ids),
            module="l10n_ar_tax",
        )
