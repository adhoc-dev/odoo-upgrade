import logging

_logger = logging.getLogger(__name__)

# Casos de base/20.0.0.0/pre-020-currency_rates_one_day_back.py, que le resta un dia a
# todas las cotizaciones. Los verifica base/tests/expected_200.py.
#
# Hay que sembrar porque la base canonica no trae cotizaciones con xmlid. Se crea una
# company nueva en vez de tocar base.main_company, que usan como ancla otros checks, y
# fechas viejas para no chocar con las cotizaciones que ya trae la base.
#
# _load_records con noupdate: xmlid estable bajo 'upgrade_prepare_demo' e idempotente.

COMPANY = "upgrade_prepare_demo.company_rate_one_day_back"
RATES = [
    # Dos dias seguidos de la misma company: el 10 pasa al 9 mientras el 9 todavia esta.
    ("rate_one_day_back_company_09", True, "2001-03-09", 1 / 1450),
    ("rate_one_day_back_company_10", True, "2001-03-10", 1 / 1460),
    # Sin company: en 20 tambien rige desde el dia siguiente. account_ux no deja crearla
    # si hay alguna de company de esa fecha o anterior en la moneda, asi que va antes de
    # todas.
    ("rate_one_day_back_no_company_10", False, "1990-03-10", 1 / 1470),
]


def migrate(env):
    ars = env.ref("base.ARS")
    env["res.company"]._load_records([{
        "xml_id": COMPANY,
        "values": {
            "name": "Cotizacion declarativa un dia antes",
            # saas_client_account rejects a currency other than the country's one
            "currency_id": ars.id,
        },
        "noupdate": True,
    }])
    company = env.ref(COMPANY)

    usd = env.ref("base.USD")
    usd.active = True
    records = [
        {
            "xml_id": "upgrade_prepare_demo.%s" % name,
            "values": {
                "name": date,
                "currency_id": usd.id,
                "company_id": company.id if with_company else False,
                "rate": rate,
            },
            "noupdate": True,
        }
        for name, with_company, date, rate in RATES
    ]
    env["res.currency.rate"]._load_records(records)
    _logger.info("Seeded %s currency rates for the one day back tests", len(records))
