import logging

from oba import log_message, reattribute_field_xmlids, should_run_pre_odoo, timed

_logger = logging.getLogger(__name__)

# Misma situacion que scripts/pre_odoo/180_190/030-reattribute_fields.py, que sigue valiendo en 20.0:
# product.customerinfo (OCA product_customerinfo) nace con `_inherit = "product.supplierinfo"` + `_name`
# propio, asi que hereda todo lo que otros modulos le agregan al padre, y el ORM registra esos xmlid
# contra el modulo que declara el campo (odoo/odoo#49354), todos de Odoo. Del lado de Odoo ese modulo
# no existe: purchase_requisition_line_id es el unico almacenado y ahi el script de `base` aborta; los
# otros cuatro los reporta como CRITICAL y sigue, pero los borra. Verificado en una base 20.0 con los
# cuatro modulos instalados: los cinco xmlid quedan a nombre de mrp_subcontracting,
# purchase_requisition y purchase_stock.
#
# (modelo, campo, modulo que lo declara)
FIELD_OWNERS = [
    ("product.customerinfo", "purchase_requisition_line_id", "product_customerinfo"),
    ("product.customerinfo", "purchase_requisition_id", "product_customerinfo"),
    ("product.customerinfo", "last_purchase_date", "product_customerinfo"),
    ("product.customerinfo", "show_set_supplier_button", "product_customerinfo"),
    ("product.customerinfo", "is_subcontractor", "product_customerinfo"),
]

# Corre solo en el salto a 20 (esta carpeta ya es de ese salto) y con el modulo instalado.
TARGET_VERSION = 20
MODULES = ["product_customerinfo"]


@timed
def migrate(cr, version):
    """Reatribuye el xmlid de los campos de FIELD_OWNERS al modulo que los declara.

    Modifica la base vieja, y no puede ir despues del pase: es Odoo, durante el pase, el que aborta
    o borra los campos al verlos a nombre de un modulo suyo. Queda permanente en la old.

    Sin `odoo.upgrade.util` ni `odoo.tools.SQL` a proposito: esto corre sobre la base vieja,
    con el Odoo de la version de origen.
    """
    if not should_run_pre_odoo(cr, first_target=TARGET_VERSION, last_target=TARGET_VERSION, modules=MODULES):
        return

    reattributed = reattribute_field_xmlids(cr, FIELD_OWNERS)
    if reattributed:
        log_message(
            cr,
            "Se reatribuyo el xmlid de campos de product.customerinfo al modulo product_customerinfo, "
            "para que Odoo no los de por propios en el pase: %s." % ", ".join(reattributed),
            "info",
        )
