import logging

from odoo.tools import SQL
from oba import request_context, timed

_logger = logging.getLogger(__name__)

# Ticket parameter written by the validation script of the upgrade line 2845.
TICKET_PARAMETER = "habilitar_api"
# Read by saas_client.dashboard._check_external_api.
AGREEMENT = "saas_client.external_api_agreement"
# Shown in My Database as the user who enabled the API: "login|user_id|datetime".
AGREEMENT_LOGIN = "Adhoc (customer note de la actualización)"


@timed
def migrate(cr, version):
    """Leave the external API enabled when the customer asked for it in the customer note.

    From 20, saas_client_adhoc blocks XML-RPC, JSON-RPC and JSON-2 until an administrator of
    the customer enables them. The customer note of the upgrade line 2845 asks whether to
    enable them, and its validation script stores the answer in the ticket parameter
    ``habilitar_api``, which reaches the script in the request context.

    An agreement that is already there is kept: only an administrator set it.
    """
    if not request_context(cr).get("parameters", {}).get(TICKET_PARAMETER):
        return
    cr.execute(
        SQL(
            """
            INSERT INTO ir_config_parameter (key, value, create_uid, create_date, write_uid, write_date)
            VALUES (%(key)s, %(login)s || '|1|' || to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
                    1, now() AT TIME ZONE 'UTC', 1, now() AT TIME ZONE 'UTC')
            ON CONFLICT (key) DO NOTHING
            """,
            key=AGREEMENT,
            login=AGREEMENT_LOGIN,
        )
    )
    if cr.rowcount:
        _logger.info("External API enabled: the customer asked for it in the customer note")
