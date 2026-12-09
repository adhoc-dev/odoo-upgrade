# Test declarativo de los scripts de saas_provider en el salto a 20.
#
# 20.0.1.0.0/pre-migration.py: sale el Postgres compartido. Se borran los campos
# postgres_mode y postgres_server_id(s), el cron de bases colgadas, los modelos
# saas.postgres.server y saas.environment.postgres.server, y el parametro
# saas_postgres_server.use_tunnel.
#
# scripts/pre_upgrade/190_200/saas_provider_untranslate_analytic_account_name.py:
# account.analytic.account.name deja de ser traducible. Antes del -u, el script
# copia es_419 a en_US donde difieren y lo marca no traducible en
# ir_model_fields, para que el -u convierta la columna conservando en_US.

NO_CHECK = (
    "saas_provider no esta instalado en la base canonica de runbot: ningun caso "
    "llega a la base y un ref ausente es FAIL siempre. El pre-migration ademas solo "
    "borra modelos, campos, un cron y un parametro, sin pasar datos a otro lado. "
    "Lo cubre que el -u termine sin errores."
)
