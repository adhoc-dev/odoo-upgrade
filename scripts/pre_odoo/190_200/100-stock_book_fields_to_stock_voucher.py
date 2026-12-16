import logging

from oba import reattribute_field_xmlids, should_run_pre_odoo, timed

_logger = logging.getLogger(__name__)

# In 18 our l10n_ar_stock added these fields to stock.book, the model of stock_voucher. In 19
# the technical name l10n_ar_stock is Odoo's module, and their xmlids stay under it.
# (model, field, module that owns stock.book)
FIELD_OWNERS = [
    ("stock.book", "document_type_id", "stock_voucher"),
    ("stock.book", "l10n_ar_cai", "stock_voucher"),
    ("stock.book", "l10n_ar_cai_due", "stock_voucher"),
    ("stock.book", "report_partner_id", "stock_voucher"),
    ("stock.book", "report_signature_section", "stock_voucher"),
]

# Only on the jump to 20 (this folder is already that jump), and only with Odoo's l10n_ar_stock
# installed: it is the module Odoo upgrades. stock_voucher is not a condition: in 19 it has no
# code and stays "to upgrade".
TARGET_VERSION = 20
MODULES = ["l10n_ar_stock"]


@timed
def migrate(cr, version):
    """Move the xmlids of FIELD_OWNERS from l10n_ar_stock to stock_voucher.

    It modifies the old database, and can not go after the pass: on the jump to 20 Odoo upgrades
    its l10n_ar_stock, finds fields it does not declare and aborts with "you forgot to call
    util.remove_field". Fields, columns and data stay as they are. It stays in the old database
    for good.

    Plain SQL on purpose: this runs on the old database, with the Odoo of the source version.
    """
    if not should_run_pre_odoo(cr, first_target=TARGET_VERSION, last_target=TARGET_VERSION, modules=MODULES):
        return

    reattribute_field_xmlids(cr, FIELD_OWNERS)
