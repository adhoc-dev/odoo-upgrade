import logging

from oba import create_backup, should_back_up, timed

_logger = logging.getLogger(__name__)

# La lee modules/sale_order_type_automation/20.0.0.0/post-migration.py, del otro lado del
# pase.
#
# sale.order.type guarda dos filtros como texto (invoice_validate_domain contra
# account.move y sale_order_filter_domain contra sale.order). Si un filtro nombra un campo
# que 20 ya no tiene (checked, require_payment, ...), el post-migration se lo lista al
# cliente en la nota del pase, y la nota tiene que decir la etiqueta del campo, no el
# nombre técnico.
#
# Esa etiqueta no sobrevive al pase: el campo ya no existe en el registry de 20, y la fila
# de ir_model_fields se borra con él. Por eso se respalda acá, antes de mandar la base.
BACKUP_TABLE = "sale_order_type_automation_field_label_bu"
FIRST_TARGET_VERSION = 20
LAST_TARGET_VERSION = 20
# Los modelos contra los que se evalúan los filtros (DOMAIN_FIELDS del post-migration).
MODELS = ("account.move", "sale.order")


@timed
def migrate(cr, version):
    """Respalda la etiqueta de los campos de account.move y sale.order antes del pase.

    Es la etiqueta en castellano si el campo la tiene (es_AR primero), y si no la de
    inglés. Con la etiqueta en NULL el que lee usa el nombre técnico.

    Sin `odoo.upgrade.util` ni `odoo.tools.SQL` a propósito: esto corre sobre la base
    vieja, con el Odoo de la versión de origen.
    """
    # Borra BACKUP_TABLE antes de cualquier condición: una tabla de una corrida anterior
    # no puede viajar en un request al que el script no aplica. La plataforma no filtra
    # por módulo: el módulo se chequea acá.
    if not should_back_up(
        cr,
        BACKUP_TABLE,
        FIRST_TARGET_VERSION,
        LAST_TARGET_VERSION,
        modules=["sale_order_type_automation"],
    ):
        return

    _logger.info("Backing up the field labels of %s into %s", ", ".join(MODELS), BACKUP_TABLE)
    # Capturar no es borrar: solo se copia. El que lee borra la tabla apenas emitió.
    count = create_backup(
        cr,
        BACKUP_TABLE,
        """
        SELECT model,
               name,
               COALESCE(
                   field_description ->> 'es_AR',
                   field_description ->> 'es_419',
                   field_description ->> 'es_ES',
                   field_description ->> 'en_US'
               ) AS label
          FROM ir_model_fields
         WHERE model IN %s
        """,
        (MODELS,),
        primary_key=("model", "name"),
    )
    _logger.info("%s field labels backed up", count)
