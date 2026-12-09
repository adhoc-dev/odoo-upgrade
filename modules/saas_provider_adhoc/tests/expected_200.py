# Test declarativo de los scripts de saas_provider_adhoc/20.0.1.0.0/.
#
# pre-migration.py: se borran las comunicaciones por facturas impagas, que se
# deprecan en 20: el cron, las 4 categorias unpaid_* y sus comunicaciones.
#
# post-migration.py: t-esc pasa a t-out en las plantillas de NPS. Lo prueba
# test_nps_templates.py.

NO_CHECK = (
    "saas_provider_adhoc no esta instalado en la base canonica de runbot, asi que "
    "su data no llega a la base y un ref ausente es FAIL siempre. Lo que borra el "
    "script no se puede declarar. Lo cubre que el -u termine sin errores; el "
    "post-migration (t-esc a t-out en las plantillas de NPS), test_nps_templates.py."
)
