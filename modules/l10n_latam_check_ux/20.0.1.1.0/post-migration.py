"""Flag the rejected third party checks journals, and list in the customer note the ones it cannot.

20.0.1.1.0 adds l10n_latam_rejected_checks: rejecting a check only offers the flagged journals.
Two kinds are flagged for sure, also renamed or archived:

- the journal of the chart of accounts (xmlid account.<company>_rejected_third_party_check);
- "Cheques Rechazados", code CR99, that modules/l10n_latam_check/15.0.0.0.0/end-migration.py
  created per company and where it moved the rejected checks.

Any other one is not guessed by its name: an active cash journal named as rejected that holds
checks today goes to the customer note, to flag it by hand.
"""

import logging

from odoo.tools import SQL

from oba import add_customer_note, timed

_logger = logging.getLogger(__name__)

CHART_XMLID = r"%\_rejected\_third\_party\_check"
MIGRATED_CODE = "CR99"


@timed
def migrate(cr, version):
    cr.execute(
        SQL(
            """
            UPDATE account_journal j
               SET l10n_latam_rejected_checks = TRUE
             WHERE j.l10n_latam_rejected_checks IS NOT TRUE
               AND (
                     j.id IN (
                         SELECT res_id
                           FROM ir_model_data
                          WHERE module = 'account'
                            AND model = 'account.journal'
                            AND name LIKE %(chart_xmlid)s
                     )
                  OR (j.code = %(migrated_code)s AND j.type = 'cash')
                   )
            """,
            chart_xmlid=CHART_XMLID,
            migrated_code=MIGRATED_CODE,
        )
    )
    _logger.info("Rejected checks journals: %s flagged", cr.rowcount)

    # check_state is new and stored: it was computed when no journal was flagged yet. An "on_hand"
    # check sits in a cash journal after an inbound operation, so in a flagged journal it is rejected.
    cr.execute(
        SQL(
            """
            UPDATE l10n_latam_check ch
               SET check_state = 'rejected'
              FROM account_journal j
             WHERE j.id = ch.current_journal_id
               AND j.l10n_latam_rejected_checks
               AND ch.check_state = 'on_hand'
            """
        )
    )
    _logger.info("Checks in a rejected checks journal: %s set as rejected", cr.rowcount)

    # the name is translatable: any of its translations counts
    cr.execute(
        SQL(
            """
            SELECT COALESCE(j.name->>'es_AR', j.name->>'en_US'), c.name, count(ch.id)
              FROM account_journal j
              JOIN res_company c ON c.id = j.company_id
              JOIN l10n_latam_check ch ON ch.current_journal_id = j.id
             WHERE j.active
               AND j.type = 'cash'
               AND j.l10n_latam_rejected_checks IS NOT TRUE
               AND EXISTS (
                       SELECT 1
                         FROM jsonb_each_text(j.name) t
                        WHERE t.value ILIKE '%%rechaz%%' OR t.value ILIKE '%%rejected%%'
                   )
             GROUP BY j.id, c.name
             ORDER BY c.name, j.id
            """
        )
    )
    journals = [{"diario": journal, "compania": company, "cheques": checks} for journal, company, checks in cr.fetchall()]
    if journals:
        _logger.info("Rejected checks journals left to flag by hand: %s", journals)
    # also when empty: the note then renders nothing and is archived
    add_customer_note(
        cr,
        {
            "diarios_cheques_rechazados_sin_marcar": journals,
            "diarios_cheques_rechazados_sin_marcar_total": len(journals),
        },
    )
