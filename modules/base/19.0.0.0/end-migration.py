import collections
import json
import logging
import re
import time
from contextlib import contextmanager

from odoo import fields
from odoo.exceptions import UserError
from odoo.tools import SQL
from odoo.tools.safe_eval import safe_eval
from odoo.upgrade import util

_logger = logging.getLogger(__name__)

# ============================================================================
# MIGRATION SCRIPT FOR ODOO 19 - MULTI-COMPANY/BRANCH CONSOLIDATION
# ============================================================================
#
# Este script soporta DOS modos de migración:
#
# MODO 1: STORE TO BRANCH
# -------------------------
# De: Sistema con 1 compañía y múltiples stores (res.store - ingadhoc-multi-store)
# A:  Sistema con múltiples companies en jerarquía (branches estilo Odoo 19)
#
# Características:
# - Identifica la company parent (A) = la que NO tiene parent_id
# - Cada res.store se convierte en una res.company branch
# - Los campos store_id se migran a company_id
# - Los apuntes contables se mantienen en su branch correspondiente
# - Las cuentas contables se dejan en la company parent
# - Los impuestos y configuración fiscal se fusionan/mueven a la parent
#
# MODO 2: COMPANY MERGE
# ----------------------
# De: Sistema con 2 compañías hermanas (A y B)
# A:  Sistema con jerarquía donde B es branch de A
#
# Características:
# - B se convierte en branch (hijo) de A
# - Los datos operativos se mueven a A o se mantienen en B según estrategia
# - Los datos financieros (facturas, pagos) se mantienen en B (KEEP_AND_CHECK)
# - Los maestros (partners, productos) se mantienen compartidos (KEEP)
# - La configuración contable se fusiona con la de A (MERGE_OR_MOVE)
#
# MODO 3: AUTO (DEFAULT)
# -----------------------
# Detecta automáticamente qué tipo de migración ejecutar:
# - Si existe res.store con datos -> STORE TO BRANCH
# - Si existe mapping de companies A/B -> COMPANY MERGE
# - Si no detecta nada -> No hace nada
#
# ============================================================================
# CONFIGURACIÓN
# ============================================================================
#
# Para forzar un modo específico, crear parámetro de sistema:
#   migration_19_end_mode = "store_to_branch" | "company_merge" | "auto"
#
# Para configurar el mapping manual (company_merge):
#   migration_19_end_multicompany = "{'a': 1, 'b': 2}"
#
# Para configurar el mapping manual (store_to_branch):
#   migration_19_end_store_to_branch = "{store_id: company_id, ...}"
#
# ============================================================================

# MIGRATION MODES:
# - 'company_merge': Migrates from 2 companies (A and B) to branches (B becomes child of A)
# - 'store_to_branch': Migrates from single company with multi-store to multi-company branches

# OBTENER DATA DE FIELDS EN RUNBOT, ACCION DE SERVIDOR CON
# field_targets = env['ir.model.fields'].search([
#     ('relation', '=', 'res.company'),
#     ('store', '=', True),
#     ('ttype', 'in', ['many2one', 'many2many']),
#     ('model_id.transient', '=', False),
#     ('model_id.abstract', '=', False)
# ])
# field_targets = field_targets.filtered(lambda x: env[x.model]._auto)

# res = []
# for x in field_targets:
#     res.append((x.name, x.model_id.model, x.ttype))

# company_dependent_fields = env['ir.model.fields'].search([("company_dependent", "=", True)])
# res2 = []
# for x in company_dependent_fields:
#     res2.append((x.name, x.model_id.model, x.ttype))

# raise UserError('Listado de campos de compañías: %s\n\nListado de campos company dependant: %s' % (res, res2))

# POR AHORA NO LO VEMOS NECESARIO
# Modelos que requieren renombrado para evitar errores de Constraint UNIQUE
MODELS_WITH_UNIQUE_NAMES = [
    # 'sale.order', 'purchase.order', 'stock.picking',
    # 'account.move', 'stock.warehouse', 'stock.location'
]


UNIQUE_MOVE_PREPROCESSORS = {
    "stock.location": (
        """
                        UPDATE stock_location AS loc_b
                             SET barcode = CONCAT(loc_b.barcode, '-B-', loc_b.id)
                         WHERE loc_b.company_id = %s
                             AND loc_b.barcode IS NOT NULL
                             AND EXISTS (
                                        SELECT 1
                                            FROM stock_location AS loc_a
                                         WHERE loc_a.company_id = %s
                                             AND loc_a.barcode = loc_b.barcode
                             )
                """,
    ),
    "stock.warehouse": (
        """
                        UPDATE stock_warehouse AS wh_b
                             SET name = CONCAT(wh_b.name, '-B-', wh_b.id),
                                 code = SUBSTRING(CONCAT('B', wh_b.id::text), 1, 5)
                         WHERE wh_b.company_id = %s
                             AND (EXISTS (
                                        SELECT 1
                                            FROM stock_warehouse AS wh_a
                                         WHERE wh_a.company_id = %s
                                             AND wh_a.name = wh_b.name
                             ) OR EXISTS (
                                        SELECT 1
                                            FROM stock_warehouse AS wh_a
                                         WHERE wh_a.company_id = %s
                                             AND wh_a.code = wh_b.code
                             ))
                """,
    ),
    "stock.picking": (
        """
                        UPDATE stock_picking AS pick_b
                             SET name = CONCAT(pick_b.name, '-B-', pick_b.id)
                         WHERE pick_b.company_id = %s
                             AND EXISTS (
                                        SELECT 1
                                            FROM stock_picking AS pick_a
                                         WHERE pick_a.company_id = %s
                                             AND pick_a.name = pick_b.name
                             )
                """,
    ),
}


# Definimos criterios de equivalencia para el Merge
MERGE_CRITERIA = {
    "account.tax": ["tax_group_id.name", "amount", "type_tax_use"],
    "account.tax.group": ["name"],
    "account.fiscal.position": ["name"],
    "account.payment.term": ["name"],
    "account.analytic.account": ["name"],
    "account.group": ["code_prefix_start"],
    # Two types with the same name but different allocation behaviour are not
    # the same type: merging them would change how the branch requests time off.
    # A different unit would also recompute the dates of approved leaves.
    "hr.leave.type": ["name", "requires_allocation", "request_unit"],
    "hr.leave.accrual.plan": ["name"],
    "hr.leave.mandatory.day": ["name", "start_date", "end_date"],
    # Same name is not enough for a schedule: merging calendars with different
    # hours would silently change everybody's working time.
    "resource.calendar": ["name", "hours_per_day", "tz"],
}


# Modelos cuyo company_id, movido por SQL, deja desactualizado un campo almacenado
# que lo copia de ellos: hr.employee.company_id es related de
# resource_id.company_id, y hr.leave / hr.leave.allocation / hr.appraisal /
# planning.slot lo calculan desde el empleado o desde su recurso. Sin marcar el
# recompute, el UPDATE crudo deja el origen y la copia en compañías distintas, y el
# primer recálculo que toque esos registros los devuelve a la sucursal.
FLAG_COMPANY_DEPENDENTS_ON_MOVE = {
    "resource.resource",
    "hr.employee",
}

# Modelos hijos donde el re-mapeo de FK puede dejar filas duplicadas: si el registro
# ya tenía una fila apuntando al equivalente en A, el UPDATE del re-mapeo la duplica.
# Por cada modelo declaramos las columnas que definen la identidad de la fila; la que
# se conserva es la que NO vino del re-mapeo (la que ya existía en la matriz), porque
# la de la sucursal es justamente la que quedó redundante.
DEDUPE_AFTER_REMAP = {
    # l10n_ar.partner.tax: las alícuotas de percepción/retención por contacto. Un
    # contacto puede tener la misma alícuota cargada en la matriz y en la sucursal
    # (se presupuestaba desde la sucursal para ver todos los impuestos), y al
    # fusionarse los impuestos las dos líneas terminan apuntando al mismo
    # account.tax. Dos líneas del mismo grupo vigentes a la vez violan
    # l10n_ar_tax._check_tax_group_overlap y rompen la cotización en
    # account.fiscal.position._l10n_ar_add_taxes (ticket 126347).
    "l10n_ar.partner.tax": ["partner_id", "tax_id", "from_date", "to_date"],
}

############
# STRATEGIES
############
# A. Acción MOVE_TO_PARENT (Operativo)
# Qué hace: UPDATE table SET company_id = [ID_A] WHERE company_id = [ID_B]
# Modelos: Ventas, Compras, Stock, Proyectos, Fabricación.
# Check crítico: Antes del update, verificar colisiones de nombres (ej. si el SO-001 existe en ambas empresas, renombrar el de B a "B-SO-001").

# B. Acción KEEP_AND_CHECK (Financiero)
# Qué hace: No hace nada con el company_id, pero asegura que el parent_id de la compañía B sea A.
# Modelos: Facturas (account.move), Apuntes (account.move.line), Pagos, Diarios.

# C. Acción KEEP (Maestros)
# Qué hace: No hace nada con el company_id y no chequea. Ya debería haber estado bien porque lo venían usando
# Modelos: Partners (res.partner), Productos (product.template y product.product), etc.

# D. Acción MERGE_OR_MOVE (Impuestos y Posiciones Fiscales)
# Esta es la más compleja. Si ya existe un registro equivalente en A, se combinan los registros usando "merge"
# Si no existe, se mueva a A
# TODO validar si el "move" deberíamos dejarlo archivado en "a" (Creo que si)

# POR AHORA NO UTILIZAMOS HASTA QUE NO SEA NECESARIO (ya debería haber estado bien compartido anteriormente cuando heran hermanas)
# E. Acción SET_GLOBAL (Maestros)
# Qué hace: UPDATE table SET company_id = NULL WHERE id IN (...)
# Modelos: Contactos, Productos. Esto los hace "multi-company" por defecto.


MODEL_STRATEGY = {
    # --- VENTAS, COMPRAS Y CRM (MOVE TO PARENT) ---
    "sale.order": "MOVE_TO_PARENT",
    "sale.order.line": "MOVE_TO_PARENT",
    "sale.order.template": "MOVE_TO_PARENT",
    # company_id es related stored de sale_order_template_id.company_id, y el UPDATE
    # crudo que mueve la plantilla no dispara el recomputo: sin esto la plantilla
    # queda en la parent y sus lineas en la sucursal.
    "sale.order.template.line": "MOVE_TO_PARENT",
    "sale.order.type": "MOVE_TO_PARENT",
    "purchase.order": "MOVE_TO_PARENT",
    "purchase.order.type": "MOVE_TO_PARENT",
    "purchase.order.line": "MOVE_TO_PARENT",
    "purchase.requisition": "MOVE_TO_PARENT",
    "purchase.subscription": "MOVE_TO_PARENT",
    "purchase.request": "MOVE_TO_PARENT",
    "purchase.request.line": "MOVE_TO_PARENT",
    "crm.lead": "MOVE_TO_PARENT",
    "crm.team": "MOVE_TO_PARENT",
    "utm.campaign": "MOVE_TO_PARENT",
    # --- STOCK E INVENTARIO (MOVE TO PARENT) ---
    "stock.picking": "MOVE_TO_PARENT",
    "stock.picking.type": "MOVE_TO_PARENT",
    "stock.move": "MOVE_TO_PARENT",
    "stock.move.line": "MOVE_TO_PARENT",
    "stock.quant": "MOVE_TO_PARENT",
    "stock.valuation.layer": "MOVE_TO_PARENT",
    "stock.lot": "MOVE_TO_PARENT",
    "stock.warehouse": "MOVE_TO_PARENT",
    "stock.location": "MOVE_TO_PARENT",
    "stock.scrap": "MOVE_TO_PARENT",
    "stock.landed.cost": "MOVE_TO_PARENT",
    "stock.warehouse.orderpoint": "MOVE_TO_PARENT",
    "stock.putaway.rule": "MOVE_TO_PARENT",
    "stock.route": "MOVE_TO_PARENT",
    "stock.rule": "MOVE_TO_PARENT",
    "stock.package": "MOVE_TO_PARENT",
    # --- MANUFACTURA Y PROYECTOS (MOVE TO PARENT) ---
    "mrp.production": "MOVE_TO_PARENT",
    "mrp.bom": "MOVE_TO_PARENT",
    "mrp.bom.line": "MOVE_TO_PARENT",
    "mrp.workcenter": "MOVE_TO_PARENT",
    "mrp.unbuild": "MOVE_TO_PARENT",
    "project.project": "MOVE_TO_PARENT",
    "project.task": "MOVE_TO_PARENT",
    "helpdesk.team": "MOVE_TO_PARENT",
    "helpdesk.ticket": "MOVE_TO_PARENT",
    "repair.order": "MOVE_TO_PARENT",
    "quality.check": "MOVE_TO_PARENT",
    "quality.alert": "MOVE_TO_PARENT",
    "quality.point": "MOVE_TO_PARENT",
    "quality.alert.team": "MOVE_TO_PARENT",
    "quality.spreadsheet.template": "MOVE_TO_PARENT",
    "quality.check.spreadsheet": "MOVE_TO_PARENT",
    "product.supplierinfo": "MOVE_TO_PARENT",
    # --- CONTABILIDAD OPERATIVA (KEEP AND CHECK - Se quedan en la sucursal B) ---
    "account.move": "KEEP_AND_CHECK",
    "account.move.line": "KEEP_AND_CHECK",
    "account.payment": "KEEP_AND_CHECK",
    "account.bank.statement": "KEEP_AND_CHECK",
    "account.bank.statement.line": "KEEP_AND_CHECK",
    "account.batch.payment": "KEEP_AND_CHECK",
    "account.partial.reconcile": "KEEP_AND_CHECK",
    "account.asset": "KEEP_AND_CHECK",
    "account.loan": "KEEP_AND_CHECK",
    "l10n_latam.check": "KEEP_AND_CHECK",
    "account.cashbox.session": "KEEP_AND_CHECK",
    "account.payment.receiptbook": "KEEP_AND_CHECK",
    "account.journal": "KEEP_AND_CHECK",
    "account.return": "KEEP_AND_CHECK",
    # --- CONFIGURACIÓN CONTABLE (MERGE OR MOVE) ---
    # TODOS LOS MERGE_OR_MOVE son consistentes con que son compartidos de padre a hijos	[('company_id', 'parent_of', company_ids)]
    # por lo cual unirlos o moverlos debería ser seguro.
    "account.tax": "MERGE_OR_MOVE",
    "account.tax.group": "MERGE_OR_MOVE",
    "account.fiscal.position": "MERGE_OR_MOVE",
    "account.analytic.account": "MERGE_OR_MOVE",
    "account.group": "MERGE_OR_MOVE",
    "account.payment.term": "MERGE_OR_MOVE",
    "account.reconcile.model": "MERGE_OR_MOVE",
    "account.analytic.applicability": "MERGE_OR_MOVE",
    "account.analytic.distribution.model": "MERGE_OR_MOVE",
    "account.analytic.line": "MERGE_OR_MOVE",
    "account.journal.group": "MERGE_OR_MOVE",
    "account.fiscal.position.account": "MERGE_OR_MOVE",
    "account.tax.repartition.line": "KEEP",
    # --- MAESTROS (KEEP - No tocamos company_id porque ya funcionaban) ---
    "res.partner": "KEEP",
    "res.company": "KEEP",
    # KEEP porque la mayoria de sus filas son propiedades contables de modelos que
    # se quedan (res.partner, product.category). La excepcion la resuelve
    # move_user_defaults_to_parent: los defaults de un modelo MOVE_TO_PARENT.
    "ir.default": "KEEP",
    "product.template": "MOVE_TO_PARENT",
    "product.product": "MOVE_TO_PARENT",
    "product.pricelist": "MOVE_TO_PARENT",
    "product.category": "KEEP",
    "res.users": "KEEP",
    "res.partner.bank": "KEEP",
    # res.currency HAY QUE VER. NO PUEDO CREAR MONEDA EN SUCURSALES! HAY VER SI LO PERMITIMOS A NIVEL PRODUCTO --> NOS FACILITA LA VIDA
    "res.currency": "KEEP",
    "res.currency.rate": "KEEP",
    "onboarding.progress": "KEEP",
    "onboarding.progress.step": "KEEP",
    "certificate.key": "KEEP",
    "certificate.certificate": "KEEP",
    "product.combo": "KEEP",
    "product.combo.item": "KEEP",
    "product.pricelist.item": "MOVE_TO_PARENT",
    "payment.transaction": "KEEP",
    "payment.token": "KEEP",
    # Sigue a su website (MOVE_TO_PARENT). Si el provider está asociado a una web
    # que se mueve a la parent (A) y el provider se quedara en la sucursal (B),
    # website._check_company_domain es EXACTO (no parent_of) y _check_company
    # rompería. Moviéndolo a A queda consistente con la web.
    "payment.provider": "MOVE_TO_PARENT",
    "digest.digest": "KEEP",
    "snailmail.letter": "KEEP",
    "account.lock_exception": "KEEP",
    "account.reconcile.model.line": "KEEP",
    "account.report.external.value": "KEEP",
    "account.invoice.report": "KEEP",
    # --- RRHH (MOVE TO PARENT) ---
    # HR goes up to the parent, like sales: the parent holds the employees and
    # the branches consume them. A branch that is a different employer (its own
    # VAT) is out of this script and is handled case by case.
    "hr.employee": "MOVE_TO_PARENT",
    # hr.version holds job_id / department_id / resource_calendar_id (all
    # check_company=True) with its own stored company_id; it must follow the
    # employee to the parent or the employee form breaks under the parent alone.
    "hr.version": "MOVE_TO_PARENT",
    # hr.employee.company_id is a stored related of resource_id.company_id: if
    # the resource stays in the branch, any recompute drags the employee back
    # down and undoes the consolidation.
    "resource.resource": "MOVE_TO_PARENT",
    "hr.job": "MOVE_TO_PARENT",
    "hr.department": "MOVE_TO_PARENT",
    "hr.work.location": "MOVE_TO_PARENT",
    "hr.attendance.overtime.ruleset": "MOVE_TO_PARENT",
    # These take their company from the employee or from its resource, so
    # leaving them in the branch contradicts their own compute.
    "hr.leave": "MOVE_TO_PARENT",
    "hr.leave.allocation": "MOVE_TO_PARENT",
    "hr.appraisal": "MOVE_TO_PARENT",
    "planning.slot": "MOVE_TO_PARENT",
    "hr.applicant": "KEEP_AND_CHECK",
    # Time off settings: same criteria as taxes and fiscal positions. What has
    # an equivalent in the parent is merged, the rest is moved. Never set to no
    # company: a type without company is visible to every company of its
    # country, which is wider than what the branch had.
    "hr.leave.type": "MERGE_OR_MOVE",
    "hr.leave.accrual.plan": "MERGE_OR_MOVE",
    "hr.leave.mandatory.day": "MERGE_OR_MOVE",
    # The working schedule must be able to follow the employee: if the employee
    # goes up and its calendar stays in the branch, hr.version check_company
    # rejects it. Its leaves follow the calendar they belong to.
    "resource.calendar": "MERGE_OR_MOVE",
    "resource.calendar.leaves": "MOVE_TO_PARENT",
    # --- PLAN DE CUENTAS (KEEP AND CHECK) ---
    # El plan de la sucursal no sube a la matriz: la hija puede ser otra razón
    # social con otro CUIT. Lo que tiene par se fusiona y el resto se queda
    # abajo; lo decide consolidate_branch_accounts (T-73832).
    "account.account": "KEEP_AND_CHECK",
    # --- OTROS (MOVE TO PARENT) ---
    "mail.activity.plan": "MOVE_TO_PARENT",
    # record_company_id follows the record the message belongs to
    "mail.message": "KEEP",
    "documents.document": "MOVE_TO_PARENT",
    "loyalty.program": "MOVE_TO_PARENT",
    "loyalty.card": "MOVE_TO_PARENT",
    "event.event": "MOVE_TO_PARENT",
    "website": "MOVE_TO_PARENT",
    "ir.sequence": "MOVE_TO_PARENT",
    "ir.attachment": "KEEP_AND_CHECK",  # As you can have attachments from a account move model than need to be kept in the same company
    # as originally they were.
}


def column_exists(cr, table_name, column_name):
    """Check if a column exists in a table."""
    cr.execute(
        """
        SELECT EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_name=%s AND column_name=%s
        )
    """,
        (table_name, column_name),
    )
    return cr.fetchone()[0]


def is_integer_column(cr, table_name, column_name):
    """Check if a column is of integer or bigint type (not JSONB, etc)."""
    cr.execute(
        """
        SELECT data_type
        FROM information_schema.columns
        WHERE table_name=%s AND column_name=%s
    """,
        (table_name, column_name),
    )
    result = cr.fetchone()
    return result and result[0] in ("integer", "bigint")


def _model_table(env, model_name):
    """Return the table of a model, or None if it is not in the registry."""
    return env[model_name]._table if model_name in env else None


def table_exists(cr, table_name):
    """Check if a table exists in the database."""
    cr.execute(
        """
        SELECT EXISTS (
            SELECT 1
            FROM information_schema.tables
            WHERE table_name=%s
              AND table_type = 'BASE TABLE'
        )
    """,
        (table_name,),
    )
    return cr.fetchone()[0]


# Le dice al runner del -u que los commits de este script no son trabajo a medias:
# sabe en qué paso quedó, así que la corrida que sigue no se rechaza.
RESUMABLE = True
# Los pasos que ya quedaron commiteados, para que una corrida que retoma un -u
# fallido siga desde el paso que cortó en vez de repetir la fusión.
PROGRESS_PARAM = "migration_19_end_progress"
# Lo que la fusión arma en memoria y un paso posterior necesita. Sin esto, la
# corrida que retoma arranca sin saber qué se fusionó antes.
MERGE_STATE_PARAM = "migration_19_end_merge_state"
# Solo de estos modelos, y no de todos los MERGE_OR_MOVE: el estado se lee y se
# reescribe entero con cada registro, y account.analytic.line puede traer cien
# mil. Se persiste lo que un paso posterior consulta de verdad: las
# equivalencias que _canonical_id usa para comparar posiciones fiscales.
MERGE_STATE_MODELS = {"account.tax", "account.fiscal.position"}
# Modelos cuyo cierre necesita todos los registros que vinieron de la sucursal,
# no solo los que falten por procesar (account.tax, por
# drop_branch_vat_from_products). Para el resto alcanza con que el search de la
# corrida siguiente traiga lo que quedó: lo fusionado ya está en la matriz.
MERGE_FROZEN_SCOPE_MODELS = {"account.tax"}


def _done_steps(env):
    return json.loads(
        env["ir.config_parameter"].sudo().get_param(PROGRESS_PARAM) or "[]"
    )


def step_pending(env, key):
    """Si el paso todavía no lo commiteó una corrida anterior."""
    if key in _done_steps(env):
        _logger.info("Paso %s ya commiteado por una corrida anterior: se saltea", key)
        return False
    return True


def step_done(env, key):
    """Marca el paso y lo commitea junto con su trabajo.

    La marca va en la misma transacción que el trabajo: si el paso falla se
    pierden los dos, y la corrida siguiente arranca en él.
    """
    env["ir.config_parameter"].sudo().set_param(
        PROGRESS_PARAM, json.dumps(_done_steps(env) + [key])
    )
    env.cr.commit()


def clear_progress(env):
    """Borra la marca de los pasos: terminada la fusión no tiene para qué quedar."""
    env["ir.config_parameter"].sudo().set_param(PROGRESS_PARAM, False)
    env["ir.config_parameter"].sudo().set_param(MERGE_STATE_PARAM, False)


def _merge_state(env):
    return json.loads(
        env["ir.config_parameter"].sudo().get_param(MERGE_STATE_PARAM) or "{}"
    )


def _save_merge_state(env, state):
    """Guarda sin commitear: lo commitea el step_done del registro que lo escribió."""
    env["ir.config_parameter"].sudo().set_param(MERGE_STATE_PARAM, json.dumps(state))


def merge_scope(env, key, records):
    """Los registros que este paso recorre, congelados en la primera corrida.

    Fusionado el registro, queda en la compañía de la matriz y el search que
    armó ``records`` ya no lo trae: sin congelar el conjunto, la corrida que
    retoma no ve lo que ya se procesó y los pasos que cierran el modelo
    (``drop_branch_vat_from_products``) trabajan sobre menos registros de los
    que hubo.
    """
    if not key:
        return records
    state = _merge_state(env)
    scopes = state.setdefault("scope", {})
    if key in scopes:
        return records.browse(scopes[key]).exists()
    scopes[key] = records.ids
    _save_merge_state(env, state)
    return records


@contextmanager
def merge_step(env, key, label=""):
    """Commitea con su marca el registro que se acaba de fusionar, y lo cronometra.

    Marcar de a un registro, y no de a un modelo entero, es lo que deja avanzar
    a la corrida siguiente: la fusión de impuestos de una base grande no entra
    en el tiempo del job, y sin marcas intermedias cada reintento vuelve a
    empezar por el primero y se corta en el mismo lugar.

    El tiempo se loguea pase lo que pase: una corrida que el job corta por
    tiempo tiene que dejar dicho cuánto costó cada registro.
    """
    started = time.monotonic()
    try:
        yield
    finally:
        if label:
            _logger.info("MERGE %s: %.1fs", label, time.monotonic() - started)
    if key:
        step_done(env, key)


# Lo que un re-mapeo deja desactualizado y se puede escribir de una, en vez de
# recomputarlo registro por registro. account.move.line.tax_group_id es
# related="tax_line_id.tax_group_id" con store=True, así que re-mapear
# tax_line_id marca para recomputar todas las líneas del impuesto: en una base
# con 62.000 líneas por impuesto, eso es el grueso del tiempo de la fusión. El
# valor final no depende de nada más que del impuesto destino, así que sale de
# un UPDATE. %(id)s es el id del registro al que se re-mapeó.
SQL_RECOMPUTE_AFTER_REMAP = {
    ("account.move.line", "tax_line_id"): (
        "account_move_line",
        ["tax_group_id"],
        """
        UPDATE account_move_line l
           SET tax_group_id = t.tax_group_id
          FROM account_tax t
         WHERE l.tax_line_id = t.id
           AND l.tax_line_id = %(id)s
           AND l.tax_group_id IS DISTINCT FROM t.tax_group_id
        """,
    ),
}


def sql_recompute_after_remap(env, model, field_name, new_id):
    """Materializa por SQL lo que depende del campo re-mapeado. True si lo hizo."""
    rule = SQL_RECOMPUTE_AFTER_REMAP.get((model, field_name))
    if not rule:
        return False
    table, columns, query = rule
    if not table_exists(env.cr, table) or any(
        not column_exists(env.cr, table, column) for column in columns
    ):
        # La base no tiene el campo: nada que actualizar, y el ORM tampoco lo
        # habría recomputado.
        return True
    env.cr.execute(query, {"id": new_id})
    _logger.info(
        "Recomputo por SQL: %s.%s -> %s fila(s) de %s",
        model,
        ", ".join(columns),
        env.cr.rowcount,
        table,
    )
    return True


def has_stored_dependents(env, model, field_name):
    """Si algún campo almacenado depende del campo: lo único que hay que recomputar.

    Sin esto marcamos recomputes sobre recordsets enormes para después no tener
    nada que escribir: el ORM recorre el árbol de dependencias igual, y para los
    campos sin almacenar que tenga en caché resuelve cada nivel con un search
    sobre todos los ids re-mapeados.

    Un modelo o un campo que el registry no tiene cargado cuenta como que sí
    tiene dependientes: el barrido de FKs sale de ir.model.fields, que puede
    nombrar más de lo que esta base instaló, y ante la duda hacemos lo de antes.
    """
    try:
        field = env[model]._fields[field_name]
    except KeyError:
        return True
    tree = env.registry.get_trigger_tree(
        [field], select=lambda f: f.compute and f.store
    )
    return bool(tree)


def flag_remapped_dependents(env, model, field_name, record_ids):
    """Avisa al ORM que una FK se re-mapeó por SQL para que recompute lo que depende de ella.

    El UPDATE crudo del re-mapeo no dispara ningún recompute, así que los campos
    almacenados que dependen de esa FK quedan con el valor viejo. El caso concreto que
    motivó esto: ``account.fiscal.position.l10n_ar_tax.company_id`` es
    ``related="fiscal_position_id.company_id"`` con ``store=True``, así que al mover las
    líneas de la posición fiscal de B a la de A quedaban apuntando a la compañía de B
    mientras el registro ya colgaba de la de A (ticket 122841).
    """
    if not record_ids:
        return
    try:
        if not has_stored_dependents(env, model, field_name):
            return
        records = env[model].browse(record_ids)
        records.invalidate_recordset([field_name])
        records.modified([field_name])
    except Exception as e:
        # No abortamos la migración por no poder marcar un recompute: dejamos rastro
        # para poder corregir el dato después.
        _logger.warning(
            "No se pudo marcar para recomputar los dependientes de %s.%s (ids=%s): %s",
            model,
            field_name,
            record_ids,
            e,
        )


def clear_past_appraisal_dates(env, employee_ids):
    """Borra la próxima evaluación vencida de los empleados movidos.

    El recompute no la toca en archivados ni en compañías sin plan, y la
    restricción de hr_appraisal rechaza la fecha pasada y corta la migración.
    """
    if not employee_ids or "next_appraisal_date" not in env["hr.employee"]._fields:
        return
    env.cr.execute(
        """
        UPDATE hr_employee
           SET next_appraisal_date = NULL
         WHERE id = ANY(%s)
           AND next_appraisal_date < %s
        """,
        [employee_ids, fields.Date.today()],
    )
    env["hr.employee"].browse(employee_ids).invalidate_recordset(["next_appraisal_date"])


def log_unmapped_model_rows(cr, model_name, table, field, id_b):
    """Deja en el log los modelos sin estrategia declarada que tienen datos en la sucursal.

    Lo que no está en MODEL_STRATEGY cae en el default "CHECK", que no mueve nada y
    tampoco avisa: los datos se quedan abajo sin que nadie se entere hasta que un
    usuario parado en la matriz no los ve.
    """
    if field.ttype != "many2one":
        return
    if not table_exists(cr, table) or not is_integer_column(cr, table, field.name):
        return
    cr.execute(f"SELECT count(*) FROM {table} WHERE {field.name} = %s", (id_b,))
    rows = cr.fetchone()[0]
    if rows:
        _logger.warning(
            "SIN ESTRATEGIA: %s.%s tiene %s registro(s) en la sucursal %s. El modelo "
            "no está en MODEL_STRATEGY: no se movió ni se chequeó.",
            model_name,
            field.name,
            rows,
            id_b,
        )


def dedupe_after_remap(cr, model, table, columns, remapped_ids):
    """Borra las filas que el re-mapeo de FK dejó duplicadas.

    El ``UPDATE ... SET fk = A WHERE fk = B`` no sabe nada de unicidad, así que si el
    registro ya tenía una fila equivalente apuntando a A, después del re-mapeo hay dos
    filas idénticas. Conservamos la que NO vino del re-mapeo (la de la matriz) y, entre
    varias re-mapeadas idénticas entre sí, la de menor id. Devuelve los ids borrados.
    """
    if not remapped_ids:
        return []
    missing = [c for c in columns if not column_exists(cr, table, c)]
    if missing:
        _logger.warning(
            "No se deduplica %s: la tabla %s no tiene la(s) columna(s) %s",
            model,
            table,
            ", ".join(missing),
        )
        return []
    same_row = " AND ".join(f"t.{c} IS NOT DISTINCT FROM keep.{c}" for c in columns)
    cr.execute(
        f"""
        DELETE FROM {table} t
        USING {table} keep
        WHERE t.id = ANY(%(remapped)s)
          AND keep.id <> t.id
          AND NOT (keep.id = ANY(%(remapped)s) AND keep.id > t.id)
          AND {same_row}
        RETURNING t.id
        """,
        {"remapped": list(remapped_ids)},
    )
    deleted = [row[0] for row in cr.fetchall()]
    if deleted:
        _logger.warning(
            "Deduplicando %s: se borraron %s fila(s) que el re-mapeo de FK dejó "
            "duplicadas (ids=%s). Se conservó la fila de la matriz.",
            model,
            len(deleted),
            deleted,
        )
    return deleted


def get_parent_equivalent_tax_group(env, group_b, id_a, id_b):
    """Devuelve el account.tax.group de la matriz (A) equivalente a `group_b` (B).

    Primero por XML ID: el chart crea el mismo grupo para cada compañía con el
    prefijo de su id (`account.5_tax_group_percepcion_iibb_ba` en B,
    `account.1_tax_group_percepcion_iibb_ba` en A), y es lo único estable, porque el
    nombre lo pueden haber cambiado el chart o el usuario. Si no hay XML ID, por
    nombre, como antes. Si `group_b` ya es de A, es él mismo.
    """
    TaxGroup = env["account.tax.group"]
    if not group_b:
        return TaxGroup
    if group_b.company_id.id == id_a:
        return group_b
    prefix = f"{id_b}_"
    xmlids = env["ir.model.data"].search(
        [("model", "=", "account.tax.group"), ("res_id", "=", group_b.id)]
    )
    # startswith en Python: en LIKE el "_" del prefijo es un comodín
    for xmlid in xmlids.filtered(lambda x: x.name.startswith(prefix)):
        group_a = env.ref(
            f"{xmlid.module}.{id_a}_{xmlid.name[len(prefix) :]}",
            raise_if_not_found=False,
        )
        if (
            group_a
            and group_a._name == "account.tax.group"
            and group_a.company_id.id == id_a
        ):
            return group_a
    return TaxGroup.search(
        [("company_id", "=", id_a), ("name", "=", group_b.name)], limit=1
    )


# Branch record id -> parent record id it was merged into, per model. Lets a
# later model compare relations to records that were already merged (e.g. the
# taxes of a fiscal position).
MERGED_IDS = {}


def _canonical_id(model_name, record_id):
    return MERGED_IDS.get(model_name, {}).get(record_id, record_id)


def load_merged_ids(env):
    """Repone en memoria las equivalencias que fusionaron corridas anteriores."""
    MERGED_IDS.clear()
    for model_name, pairs in _merge_state(env).get("merged", {}).items():
        MERGED_IDS[model_name] = {int(b_id): a_id for b_id, a_id in pairs.items()}


def remember_merged(env, model_name, b_id, a_id):
    """Anota la equivalencia en memoria y, si alguien la consulta después, también en la base."""
    MERGED_IDS.setdefault(model_name, {})[b_id] = a_id
    if model_name not in MERGE_STATE_MODELS:
        return
    state = _merge_state(env)
    state.setdefault("merged", {}).setdefault(model_name, {})[str(b_id)] = a_id
    _save_merge_state(env, state)


def _fiscal_position_fingerprint(fpos):
    """Everything that makes a fiscal position behave the way it does, except
    its name and company: tax mapping, account mapping, AR perceptions and
    withholdings and the auto-detection criteria. Returns None when the
    position configures nothing, so empty placeholders never match."""
    company_fpos = fpos.with_company(fpos.company_id)
    taxes = frozenset(
        (
            _canonical_id("account.tax", tax.id),
            frozenset(
                _canonical_id("account.tax", orig.id) for orig in tax.original_tax_ids
            ),
        )
        for tax in company_fpos.tax_ids
    )
    accounts = frozenset(
        (line.account_src_id.code, line.account_dest_id.code)
        for line in company_fpos.account_ids
    )
    ar_taxes = frozenset()
    if "l10n_ar_tax_ids" in fpos._fields:
        ar_taxes = frozenset(
            (
                line.webservice,
                line.tax_type,
                _canonical_id("account.tax", line.default_tax_id.id),
            )
            for line in fpos.l10n_ar_tax_ids
        )
    responsibilities = frozenset()
    if "l10n_ar_afip_responsibility_type_ids" in fpos._fields:
        responsibilities = frozenset(fpos.l10n_ar_afip_responsibility_type_ids.ids)
    if not (taxes or accounts or ar_taxes or responsibilities):
        return None
    scalars = tuple(
        fpos[fname].ids if fpos._fields[fname].type == "many2many" else fpos[fname]
        for fname in (
            "auto_apply",
            "vat_required",
            "country_id",
            "country_group_id",
            "state_ids",
            "zip_from",
            "zip_to",
            "foreign_vat",
            "deduct_price_included_taxes",
        )
        if fname in fpos._fields
    )
    return (taxes, accounts, ar_taxes, responsibilities, scalars)


def _find_equivalent_fiscal_position(env, rec_b, name_domain, company_domain):
    """Parent fiscal position configured exactly like rec_b, or False. A
    namesake is preferred, but a namesake with another configuration is never
    merged; without a namesake, any position with the same configuration is."""
    FiscalPosition = env["account.fiscal.position"].with_context(active_test=False)
    fingerprint = _fiscal_position_fingerprint(rec_b)
    already_merged = set(MERGED_IDS.get("account.fiscal.position", {}))

    def _same_config(fp):
        return (
            fp.id not in already_merged
            and _fiscal_position_fingerprint(fp) == fingerprint
        )

    def _sort_key(fp):
        return (not fp.active, fp.sequence, fp.id)

    namesakes = FiscalPosition.search(name_domain)
    same_name = namesakes.filtered(_same_config).sorted(_sort_key)
    if same_name:
        return same_name[:1]
    if namesakes:
        _logger.warning(
            "account.fiscal.position '%s' (B) is not merged into its namesake "
            "%s in the parent: taxes or configuration differ",
            rec_b.display_name,
            namesakes.mapped("display_name"),
        )
    if fingerprint is None:
        return False
    candidates = FiscalPosition.search(company_domain).filtered(_same_config)
    candidates = candidates.sorted(_sort_key)
    if len(candidates) > 1:
        _logger.warning(
            "account.fiscal.position '%s' (B) has %s equivalents in the parent "
            "with the same configuration (%s); merging into the first one",
            rec_b.display_name,
            len(candidates),
            candidates.mapped("display_name"),
        )
    if candidates:
        _logger.info(
            "account.fiscal.position '%s' (B) has no matching namesake in the "
            "parent but '%s' has the same configuration",
            rec_b.display_name,
            candidates[0].display_name,
        )
    return candidates[:1]


def _active_equivalent_tax(env, tax, company_ids):
    """Active tax of company_ids that does the same as the archived tax, or an
    empty recordset. The tax it was merged into wins; otherwise a tax with the
    same group, amount and use, preferring the same name when there are many."""
    Tax = env["account.tax"].with_context(active_test=False)
    merged_into = Tax.browse(_canonical_id("account.tax", tax.id))
    if merged_into != tax and merged_into.active:
        return merged_into
    domain = [
        ("id", "!=", tax.id),
        ("active", "=", True),
        ("company_id", "in", list(company_ids)),
        ("type_tax_use", "=", tax.type_tax_use),
        ("amount_type", "=", tax.amount_type),
        ("amount", "=", tax.amount),
        ("price_include_override", "=", tax.price_include_override),
        ("tax_group_id.name", "=", tax.tax_group_id.name),
    ]
    for fname in (
        "l10n_ar_state_id",
        "l10n_ar_tax_type",
        "l10n_ar_withholding_payment_type",
    ):
        if fname in tax._fields:
            value = tax[fname]
            domain.append((fname, "=", value.id if hasattr(value, "ids") else value))
    candidates = Tax.search(domain, order="company_id, sequence, id")
    name = re.sub(r"^\[DEPRECATED-\d+\] ", "", tax.name or "")
    same_name = candidates.filtered(lambda t: t.name == name)
    if same_name:
        return same_name[:1]
    if len(candidates) == 1:
        return candidates
    if candidates:
        _logger.warning(
            "account.tax '%s' (archived) has %s active equivalents (%s); "
            "not replaced in its fiscal positions",
            tax.display_name,
            len(candidates),
            candidates.mapped("display_name"),
        )
    return Tax


def replace_archived_tax_rows(
    env, company_ids, table, keep_column, tax_column, rows, replacements
):
    """Swap the archived tax of each row for its active equivalent.

    `rows` are <owner id, archived tax id> pairs of a many2many table. A row
    whose tax has no active equivalent is left as it is and reported by the
    caller. `replacements` caches the lookup across tables."""
    cr = env.cr
    Tax = env["account.tax"].with_context(active_test=False)
    for keep_id, tax_id in rows:
        if tax_id not in replacements:
            replacements[tax_id] = _active_equivalent_tax(
                env, Tax.browse(tax_id), company_ids
            )
        new_tax = replacements[tax_id]
        if not new_tax:
            continue
        cr.execute(
            f"""
            INSERT INTO {table} ({keep_column}, {tax_column}) VALUES (%s, %s)
            ON CONFLICT DO NOTHING
            """,
            (keep_id, new_tax.id),
        )
        cr.execute(
            f"DELETE FROM {table} WHERE {keep_column} = %s AND {tax_column} = %s",
            (keep_id, tax_id),
        )
        _logger.info(
            "%s: %s=%s, archived tax id=%s -> '%s' (id=%s)",
            table,
            keep_column,
            keep_id,
            tax_id,
            new_tax.display_name,
            new_tax.id,
        )
    env.invalidate_all()


def replace_inactive_document_taxes(env, id_a, id_b):
    """Point the live documents and the products of A and B to active taxes.

    The tax merge only re-maps many2one fields, and the taxes of an order line
    or of a product live in a many2many. An order that was open when the
    companies merged keeps the branch tax, archived by now, and the invoice it
    builds later mixes it with the active tax of the same group: the totals the
    invoice shows stop matching its own journal entry.

    Posted journal items are left alone on purpose: they are accounting
    history. Draft ones are re-mapped, they still have to be posted."""
    cr = env.cr
    company_ids = (id_a, id_b)
    replacements = {}

    def _replace(table, keep_column, join_and_where):
        if not table_exists(cr, table):
            return
        cr.execute(
            f"""
            SELECT rel.{keep_column}, rel.account_tax_id
              FROM {table} rel
              JOIN account_tax t ON t.id = rel.account_tax_id
              {join_and_where}
            """,
            (company_ids,),
        )
        replace_archived_tax_rows(
            env,
            company_ids,
            table,
            keep_column,
            "account_tax_id",
            cr.fetchall(),
            replacements,
        )

    # Orders with something still to invoice: the invoice takes its taxes from
    # these lines, so an archived tax here becomes an archived tax on a brand
    # new invoice.
    _replace(
        "account_tax_sale_order_line_rel",
        "sale_order_line_id",
        """JOIN sale_order_line sol ON sol.id = rel.sale_order_line_id
           JOIN sale_order so ON so.id = sol.order_id
          WHERE NOT t.active
            AND so.company_id IN %s
            AND so.state IN ('draft', 'sent', 'sale')
            AND so.invoice_status != 'invoiced'""",
    )
    _replace(
        "account_tax_purchase_order_line_rel",
        "purchase_order_line_id",
        """JOIN purchase_order_line pol ON pol.id = rel.purchase_order_line_id
           JOIN purchase_order po ON po.id = pol.order_id
          WHERE NOT t.active
            AND po.company_id IN %s
            AND po.state IN ('draft', 'sent', 'purchase')
            AND po.invoice_status != 'invoiced'""",
    )
    _replace(
        "account_move_line_account_tax_rel",
        "account_move_line_id",
        """JOIN account_move_line aml ON aml.id = rel.account_move_line_id
           JOIN account_move am ON am.id = aml.move_id
          WHERE NOT t.active
            AND am.company_id IN %s
            AND am.state = 'draft'""",
    )

    # The product masters, or every new line keeps proposing the archived tax.
    for table in ("product_taxes_rel", "product_supplier_taxes_rel"):
        if not table_exists(cr, table):
            continue
        cr.execute(
            f"""
            SELECT rel.prod_id, rel.tax_id
              FROM {table} rel
              JOIN account_tax t ON t.id = rel.tax_id
             WHERE NOT t.active
               AND t.company_id IN %s
            """,
            (company_ids,),
        )
        replace_archived_tax_rows(
            env, company_ids, table, "prod_id", "tax_id", cr.fetchall(), replacements
        )

    left = [tax_id for tax_id, new_tax in replacements.items() if not new_tax]
    if left:
        _logger.warning(
            "No active equivalent for the archived taxes %s: the documents and "
            "products that use them keep them",
            env["account.tax"]
            .with_context(active_test=False)
            .browse(left)
            .mapped("display_name"),
        )


def replace_inactive_fiscal_position_taxes(env, id_a, id_b):
    """Point the active fiscal positions of A and B to active taxes.

    The tax merge only re-maps many2one fields, so the tax mapping of a fiscal
    position (tax_ids and the original_tax_ids of those taxes) keeps the
    archived branch taxes. Runs before the fiscal position merge, so a
    position that ends up configured like another one is merged into it."""
    cr = env.cr
    company_ids = (id_a, id_b)
    Tax = env["account.tax"].with_context(active_test=False)
    replacements = {}

    def _replace_rows(table, keep_column, tax_column, rows):
        replace_archived_tax_rows(
            env, company_ids, table, keep_column, tax_column, rows, replacements
        )

    cr.execute(
        """
        SELECT rel.account_fiscal_position_id, rel.account_tax_id
          FROM account_fiscal_position_account_tax_rel rel
          JOIN account_fiscal_position fp ON fp.id = rel.account_fiscal_position_id
          JOIN account_tax t ON t.id = rel.account_tax_id
         WHERE fp.active
           AND NOT t.active
           AND fp.company_id IN %s
        """,
        (company_ids,),
    )
    _replace_rows(
        "account_fiscal_position_account_tax_rel",
        "account_fiscal_position_id",
        "account_tax_id",
        cr.fetchall(),
    )

    # The taxes each mapped tax replaces (original_tax_ids) can be archived too.
    cr.execute(
        """
        SELECT DISTINCT alt.dest_tax_id, alt.src_tax_id
          FROM account_tax_alternatives alt
          JOIN account_tax src ON src.id = alt.src_tax_id
          JOIN account_fiscal_position_account_tax_rel rel
            ON rel.account_tax_id = alt.dest_tax_id
          JOIN account_fiscal_position fp ON fp.id = rel.account_fiscal_position_id
         WHERE fp.active
           AND NOT src.active
           AND fp.company_id IN %s
        """,
        (company_ids,),
    )
    _replace_rows(
        "account_tax_alternatives", "dest_tax_id", "src_tax_id", cr.fetchall()
    )

    cr.execute(
        """
        SELECT fp.id, array_agg(DISTINCT t.id)
          FROM account_fiscal_position fp
          JOIN account_fiscal_position_account_tax_rel rel
            ON rel.account_fiscal_position_id = fp.id
          LEFT JOIN account_tax_alternatives alt ON alt.dest_tax_id = rel.account_tax_id
          JOIN account_tax t ON t.id IN (rel.account_tax_id, alt.src_tax_id)
         WHERE fp.active
           AND NOT t.active
           AND fp.company_id IN %s
         GROUP BY fp.id
        """,
        (company_ids,),
    )
    for fpos_id, tax_ids in cr.fetchall():
        _logger.warning(
            "account.fiscal.position '%s' is active and keeps archived taxes %s: "
            "no active equivalent was found",
            env["account.fiscal.position"].browse(fpos_id).display_name,
            Tax.browse(tax_ids).mapped("display_name"),
        )


def mark_deprecated(record):
    """Prefix the name of a merged branch record in every language.

    A translated name keeps one value per language and the ORM writes only the
    one of the environment (en_US here), so the users of the database kept
    seeing the archived record under its old name."""
    prefix = f"[DEPRECATED-{record.id}] "
    if not record._fields["name"].translate:
        record.name = prefix + record.name
        return
    record.flush_recordset(["name"])
    record.env.cr.execute(
        SQL(
            """
            UPDATE %s
               SET name = (SELECT jsonb_object_agg(key, %s || value)
                             FROM jsonb_each_text(name))
             WHERE id = %s
               AND name IS NOT NULL
            """,
            SQL.identifier(record._table),
            prefix,
            record.id,
        )
    )
    record.invalidate_recordset(["name"])


def drop_branch_vat_from_products(env, id_a, branch_tax_ids):
    """Leave the products with the VAT of the parent only.

    A product carried a VAT of the parent and one of the branch, each for its
    own company. Once the branch taxes live in the parent the product has two
    VAT of one company, and l10n_ar allows a single VAT per order or invoice
    line. The parent one stays: what the branch did with the VAT (none, sales,
    half) is now the job of its fiscal position. A product whose only VAT
    came from the branch keeps it, and the archived ones are replaced later by
    replace_inactive_document_taxes."""
    cr = env.cr
    if not column_exists(cr, "account_tax_group", "l10n_ar_vat_afip_code"):
        return
    for table, tax_use in (
        ("product_taxes_rel", "sale"),
        ("product_supplier_taxes_rel", "purchase"),
    ):
        if not table_exists(cr, table):
            continue
        cr.execute(
            f"""
            DELETE FROM {table} rel
             USING account_tax t, account_tax_group g
             WHERE t.id = rel.tax_id
               AND g.id = t.tax_group_id
               AND rel.tax_id IN %s
               AND t.type_tax_use = %s
               AND g.l10n_ar_vat_afip_code IS NOT NULL
               AND EXISTS (
                     SELECT 1
                       FROM {table} own
                       JOIN account_tax ot ON ot.id = own.tax_id
                       JOIN account_tax_group og ON og.id = ot.tax_group_id
                      WHERE own.prod_id = rel.prod_id
                        AND own.tax_id NOT IN %s
                        AND ot.company_id = %s
                        AND ot.active
                        AND ot.type_tax_use = %s
                        AND og.l10n_ar_vat_afip_code IS NOT NULL
                   )
            RETURNING rel.tax_id
            """,
            (
                tuple(branch_tax_ids),
                tax_use,
                tuple(branch_tax_ids),
                id_a,
                tax_use,
            ),
        )
        dropped = collections.Counter(row[0] for row in cr.fetchall())
        for tax_id, count in dropped.items():
            _logger.info(
                "%s: branch VAT id=%s taken off %s products that keep the VAT of "
                "the parent company %s",
                table,
                tax_id,
                count,
                id_a,
            )
    env.invalidate_all()


def handle_merge_or_move(env, model_name, id_a, id_b, step=None):
    """
    Intenta fusionar registros de B en A si son equivalentes.
    Si no hay equivalente, mueve el registro a la compañía A.

    Con ``step``, cada registro se commitea con su marca apenas se fusiona: una
    corrida que se corta a mitad del modelo no pierde lo hecho y la siguiente
    sigue por donde iba.
    """
    # MODEL_STRATEGY cubre modelos de módulos que no están instalados en todas
    # las bases: sin esta guarda, env[model_name] aborta la migración entera.
    if model_name not in env:
        _logger.info(
            "Saltando MERGE_OR_MOVE de %s: el modelo no existe en esta base",
            model_name,
        )
        return
    if step and not step_pending(env, step):
        return
    Model = env[model_name]
    cr = env.cr
    if model_name == "account.fiscal.position":
        replace_inactive_fiscal_position_taxes(env, id_a, id_b)
    # Verificar si el modelo usa company_id o company_ids
    if "company_ids" in Model._fields:
        records_b = Model.with_context(active_test=False).search(
            [("company_ids", "in", [id_b])]
        )
        company_domain = [("company_ids", "in", [id_a])]
    else:
        records_b = Model.with_context(active_test=False).search(
            [("company_id", "=", id_b)]
        )
        company_domain = [("company_id", "=", id_a)]

    if model_name in MERGE_FROZEN_SCOPE_MODELS:
        records_b = merge_scope(env, step, records_b)

    criteria_fields = MERGE_CRITERIA.get(
        model_name, ["name"]
    )  # Por defecto, intentamos usar 'name' o 'display_name' como criterio de equivalencia

    def _move_record_to_parent(record):
        if "company_ids" in Model._fields:
            # Para many2many, reemplazar la compañía B por A
            record._write({"company_ids": [(3, id_b), (4, id_a)]})
        else:
            record._write({"company_id": id_a})

    total = len(records_b)
    for position, rec_b in enumerate(records_b, 1):
        rec_step = "%s:%s" % (step, rec_b.id) if step else None
        if rec_step and not step_pending(env, rec_step):
            continue
        label = "%s %s/%s id=%s" % (model_name, position, total, rec_b.id)
        with merge_step(env, rec_step, label):
            # --- CASO account.tax.group: eliminar si no tiene impuestos asociados y no tiene campo active ---
            if model_name == "account.tax.group":
                # Si no tiene campo active y no tiene impuestos asociados, eliminar
                has_active = "active" in rec_b._fields
                taxes = (
                    env["account.tax"]
                    .with_context(active_test=False)
                    .search([("tax_group_id", "=", rec_b.id)])
                )
                if not has_active and not taxes:
                    _logger.info(
                        f"ELIMINANDO account.tax.group '{rec_b.display_name}' (B) sin impuestos asociados y sin campo active"
                    )
                    try:
                        rec_b.unlink()
                    except Exception as e:
                        _logger.error(
                            f"Error al eliminar account.tax.group '{rec_b.display_name}' (B): {e}"
                        )
                        continue
                    continue

            # --- Construir dominio de búsqueda para el equivalente en A ---
            domain = company_domain.copy()
            valid_criteria = True

            record_criteria = criteria_fields
            # Un impuesto con jurisdicción se identifica por lo que hace, no por su nombre
            # ni por el del grupo: la sucursal puede tener "IIBB ARBA 2.5%" y la matriz
            # "IIBB Bs As 2.5%" en grupos que el chart renombró distinto, y son el mismo
            # impuesto. Es la misma clave que _check_tax_overlap de l10n_ar_tax.
            if (
                model_name == "account.tax"
                and rec_b._fields.get("l10n_ar_state_id")
                and rec_b.l10n_ar_state_id
            ):
                group_a = get_parent_equivalent_tax_group(
                    env, rec_b.tax_group_id, id_a, id_b
                )
                if not group_a:
                    valid_criteria = False
                domain.extend(
                    [
                        ("tax_group_id", "=", group_a.id),
                        ("l10n_ar_state_id", "=", rec_b.l10n_ar_state_id.id),
                        ("amount_type", "=", rec_b.amount_type),
                        ("price_include_override", "=", rec_b.price_include_override),
                        (
                            "l10n_ar_withholding_payment_type",
                            "=",
                            rec_b.l10n_ar_withholding_payment_type,
                        ),
                        ("l10n_ar_tax_type", "=", rec_b.l10n_ar_tax_type),
                    ]
                )
                if "ratio" in rec_b._fields:
                    domain.append(("ratio", "=", rec_b.ratio))
                record_criteria = ["amount", "type_tax_use"]
            # Para account.tax, buscar por tax_group además de los criterios
            elif model_name == "account.tax":
                # Buscar por tax_group primero si existe
                if rec_b.tax_group_id:
                    domain.extend(
                        [
                            ("type_tax_use", "=", rec_b.type_tax_use),
                            ("amount", "=", rec_b.amount),
                            ("price_include_override", "=", rec_b.price_include_override),
                            "|",
                            ("name", "=", rec_b.name),
                            ("tax_group_id.name", "=", rec_b.tax_group_id.name),
                        ]
                    )
                    # Same rate is not the same tax when one applies always and the
                    # other only through a fiscal position (e.g. an exempt VAT for the
                    # auxiliary vs. the one for exports): merging them moves the
                    # branch history into the parent's foreign sales.
                    if "is_domestic" in rec_b._fields:
                        domain.append(("is_domestic", "=", rec_b.is_domestic))
                if (
                    rec_b._fields.get("l10n_ar_withholding_payment_type")
                    and rec_b.l10n_ar_withholding_payment_type
                ):
                    domain.extend(
                        [
                            (
                                "l10n_ar_withholding_payment_type",
                                "=",
                                rec_b.l10n_ar_withholding_payment_type,
                            ),
                            ("name", "=", rec_b.name),
                        ]
                    )
            for field in record_criteria:
                root_field = field.split(".")[0]
                if root_field not in rec_b._fields:
                    valid_criteria = False
                    break

                # Navegar rutas con punto (ej. 'tax_group_id.name')
                field_value = rec_b
                for part in field.split("."):
                    field_value = getattr(field_value, part, None)
                    if field_value is None:
                        break

                if field_value is not None:
                    domain.append((field, "=", field_value))

            # Search UNA sola vez, fuera del loop, con el dominio completo
            if model_name == "account.fiscal.position":
                rec_a = _find_equivalent_fiscal_position(
                    env, rec_b, domain, company_domain
                )
            else:
                rec_a = (
                    Model.with_context(active_test=False).search(
                        domain,
                        limit=1,
                        order="active desc, id" if model_name == "account.tax" else None,
                    )
                    if valid_criteria
                    else False
                )
            if rec_a:
                remember_merged(env, model_name, rec_b.id, rec_a.id)
                # Para impuestos inactivos, priorizamos moverlos a la matriz para no dejarlos en la sucursal.
                if (
                    model_name == "account.tax"
                    and "active" in rec_b._fields
                    and not rec_b.active
                ):
                    _logger.info(
                        "MOVIENDO INACTIVO: %s '%s' (B) -> compañía A",
                        model_name,
                        rec_b.display_name,
                    )
                    _move_record_to_parent(rec_b)
                    continue

                if "active" in rec_b._fields and not rec_a.active:
                    rec_a.active = True
                _logger.info(
                    f"FUSIONANDO: {model_name} '{rec_b.display_name}' (B) -> '{rec_a.display_name}' (A)"
                )

                # Re-mapear FK antes de archivar
                # Modelos cuyas FKs NO deben remapearse porque son "hijos propios"
                # del registro y deben seguir apuntando a él (no al equivalente en A).
                # Ej: account.tax.repartition.line.tax_id debe quedarse en el impuesto
                # original de B (que luego se archiva y se mueve a A), no moverse a
                # los repartition lines del impuesto A.
                #
                # account.fiscal.position.l10n_ar_tax son las retenciones/percepciones AR
                # configuradas en la posición fiscal. Re-mapearlas metía en la posición
                # fiscal de A retenciones que solo estaban configuradas en la de B: si las
                # dos compañías tenían una posición fiscal con el mismo nombre (criterio de
                # equivalencia de MERGE_CRITERIA), la de la matriz terminaba aplicando las
                # retenciones de la sucursal. Con webservice provincial seteado (arba, agip,
                # rentas_cordoba) eso rompe el registro de pagos en la matriz, que no tiene
                # por qué tener las credenciales cargadas (ticket 122841). Las líneas quedan
                # en el registro de B, que se archiva y se mueve a la matriz, así que la
                # configuración no se pierde: queda inerte y recuperable.
                #
                # account.payment.term.line: re-mapearlas sumaba las cuotas de B al plazo
                # homónimo de A, y el recompute de value_amount (100 - suma de porcentajes)
                # rompía _check_percent.
                #
                # resource.calendar.attendance: re-mapearlas duplicaba los horarios del
                # calendario de A cuando el de B era equivalente, y la constraint de
                # superposición (_check_attendance_ids) rompía al crear una company nueva,
                # que copia las asistencias del calendario de la company del entorno.
                SKIP_FK_REMAP_MODELS = {
                    "resource.calendar": {
                        "resource.calendar.attendance",
                    },
                    "account.payment.term": {
                        "account.payment.term.line",
                    },
                    "account.tax": {
                        "account.tax.repartition.line",
                    },
                    "account.fiscal.position": {
                        "account.fiscal.position.l10n_ar_tax",
                    },
                }
                skip_models = SKIP_FK_REMAP_MODELS.get(model_name, set())

                # l10n_ar.payment.withholding.tax_id NO es "hijo propio": es una
                # referencia al impuesto aplicado, igual que account.move.line.
                # tax_line_id. Saltear su remap (como se hacía antes) deja las
                # líneas de retención apuntando al impuesto archivado de B mientras
                # el apunte contable ya quedó en A: _compute_withholding
                # (l10n_ar_tax/models/account_move_line.py) no encuentra el match
                # y rompe la exportación de SIFERE/SICORE/SIRCAR (T-125999).
                # Remapeamos con guarda: si el mismo pago ya tiene una línea con
                # el impuesto destino (A), el UPDATE violaría el unique(tax_id,
                # payment_id) de l10n_ar.payment.withholding (caso real: PR #142,
                # ticket #120212) — esas quedan sin remapear y logueadas como
                # warning para revisión manual, en vez de abortar la migración.
                if model_name == "account.tax" and table_exists(
                    cr, "l10n_ar_payment_withholding"
                ):
                    cr.execute(
                        """
                        UPDATE l10n_ar_payment_withholding w
                           SET tax_id = %s
                         WHERE w.tax_id = %s
                           AND NOT EXISTS (
                                 SELECT 1
                                   FROM l10n_ar_payment_withholding w2
                                  WHERE w2.payment_id = w.payment_id
                                    AND w2.tax_id = %s
                               )
                        """,
                        (rec_a.id, rec_b.id, rec_a.id),
                    )
                    if cr.rowcount:
                        _logger.info(
                            "Re-mapeando FK: l10n_ar.payment.withholding.tax_id id=%s -> id=%s (%s líneas)",
                            rec_b.id,
                            rec_a.id,
                            cr.rowcount,
                        )
                    cr.execute(
                        "SELECT payment_id FROM l10n_ar_payment_withholding WHERE tax_id = %s",
                        (rec_b.id,),
                    )
                    colliding_payments = [row[0] for row in cr.fetchall()]
                    if colliding_payments:
                        _logger.warning(
                            "COLISIÓN l10n_ar.payment.withholding: %s pago(s) mantienen "
                            "tax_id=%s (impuesto archivado de B) porque ya tienen otra "
                            "línea con tax_id=%s (A); revisar manualmente payment_id=%s",
                            len(colliding_payments),
                            rec_b.id,
                            rec_a.id,
                            colliding_payments,
                        )
                    skip_models = skip_models | {"l10n_ar.payment.withholding"}

                # Excluimos campos custom / Studio (state='manual'): no remapeamos FKs
                # sobre ellos. Sus columnas pueden tener el nombre con mayúsculas
                # (ej. x_studio_related_field_lCHOL), y el UPDATE sin comillas que
                # arma este script pliega el identificador a minúsculas, rompiendo
                # con "column does not exist". Además, no es responsabilidad de la
                # migración base reconciliar relaciones definidas por el cliente.
                fk_fields = env["ir.model.fields"].search(
                    [
                        ("relation", "=", model_name),
                        ("ttype", "=", "many2one"),
                        ("store", "=", True),
                        ("state", "=", "base"),
                        ("model_id.transient", "=", False),
                        ("model_id.abstract", "=", False),
                    ]
                )
                for fk in fk_fields:
                    fk_table = _model_table(env, fk.model)
                    if not fk_table:
                        _logger.info(
                            "Saltando FK: %s.%s (modelo fuera del registro, no se remapea)",
                            fk.model,
                            fk.name,
                        )
                        continue
                    if fk.model in skip_models:
                        # Contamos lo que queda en B para que el registro sea revisable:
                        # si había configuración, es un cambio de comportamiento respecto
                        # de la versión anterior y alguien lo tiene que mirar.
                        kept = 0
                        if table_exists(cr, fk_table) and is_integer_column(
                            cr, fk_table, fk.name
                        ):
                            cr.execute(
                                f"SELECT count(*) FROM {fk_table} WHERE {fk.name} = %s",
                                (rec_b.id,),
                            )
                            kept = cr.fetchone()[0]
                        # Las asistencias de B quedan en su calendario, que se archiva
                        quiet = fk.model == "resource.calendar.attendance"
                        log = _logger.warning if kept and not quiet else _logger.info
                        log(
                            "Saltando FK: %s.%s (modelo hijo propio, no se redirige al equivalente en A). "
                            "Quedan %s registro(s) en '%s' (B), que se archiva",
                            fk.model,
                            fk.name,
                            kept,
                            rec_b.display_name,
                        )
                        continue
                    if table_exists(cr, fk_table):
                        if is_integer_column(cr, fk_table, fk.name):
                            # Los ids vuelven al proceso solo si alguien los usa:
                            # son decenas de miles por impuesto en las líneas
                            # contables, y traerlos para no hacer nada con ellos
                            # se paga igual.
                            dedupe_columns = DEDUPE_AFTER_REMAP.get(fk.model)
                            by_sql = (fk.model, fk.name) in SQL_RECOMPUTE_AFTER_REMAP
                            needs_ids = bool(dedupe_columns) or (
                                not by_sql
                                and has_stored_dependents(env, fk.model, fk.name)
                            )
                            cr.execute(
                                f"UPDATE {fk_table} SET {fk.name} = %s WHERE {fk.name} = %s"
                                + (" RETURNING id" if needs_ids else ""),
                                (rec_a.id, rec_b.id),
                            )
                            _logger.info(
                                "Re-mapeando FK: %s.%s id=%s -> id=%s (%s fila(s))",
                                fk.model,
                                fk.name,
                                rec_b.id,
                                rec_a.id,
                                cr.rowcount,
                            )
                            if needs_ids:
                                remapped_ids = [row[0] for row in cr.fetchall()]
                                if dedupe_columns:
                                    deleted_ids = dedupe_after_remap(
                                        cr, fk.model, fk_table, dedupe_columns, remapped_ids
                                    )
                                    remapped_ids = [
                                        i for i in remapped_ids if i not in deleted_ids
                                    ]
                                flag_remapped_dependents(env, fk.model, fk.name, remapped_ids)
                            sql_recompute_after_remap(env, fk.model, fk.name, rec_a.id)
                        else:
                            _logger.info(
                                "Saltando FK: %s.%s porque la columna no es integer",
                                fk.model,
                                fk.name,
                            )
                    else:
                        _logger.info(
                            "Saltando FK: %s.%s porque la tabla %s no existe",
                            fk.model,
                            fk.name,
                            fk_table,
                        )

                # Materializamos los recomputes marcados en flag_remapped_dependents antes
                # de seguir: el resto de la migración trabaja con SQL crudo, así que los
                # stored tienen que quedar escritos ahora y no en un flush implícito
                # posterior.
                env.flush_all()
                # Y soltamos la caché: lo que queda adentro no lo vuelve a leer
                # nadie, pero lo recorre cada flush de los registros que siguen.
                env.invalidate_all()

                if "name" in rec_b._fields:
                    mark_deprecated(rec_b)
                if "active" in rec_b._fields:
                    rec_b.active = False  # Archivamos el de B para que no moleste
                    _move_record_to_parent(rec_b)
            else:
                # No hay equivalente, simplemente lo movemos a la matriz
                _logger.info(f"MOVIENDO: {model_name} '{rec_b.display_name}' a compañía A")
                _move_record_to_parent(rec_b)

    # Here and not later: once moved, records_b is the only trace of which taxes
    # came from the branch.
    if model_name == "account.tax" and records_b:
        drop_branch_vat_from_products(env, id_a, records_b.ids)

    if step:
        step_done(env, step)


def check_consistency_keep(env, model_name, id_b):
    """Valida registros que se quedan en la sucursal"""
    Model = env[model_name]
    # Buscamos registros en B que tengan campos Many2one apuntando a objetos
    # que Odoo 19 podría considerar inválidos (si no son parte de la jerarquía)
    # El modelo puede tener company_id o company_ids (account.account en 19 solo
    # tiene el m2m): con el campo equivocado el search revienta y el modelo se
    # queda sin chequear.
    if "company_ids" in Model._fields:
        domain = [("company_ids", "in", [id_b])]
    else:
        domain = [("company_id", "=", id_b)]
    records = Model.with_context(active_test=False).search(domain)
    if records:
        _logger.info(
            f"CHECK: {len(records)} registros de {model_name} validados en sucursal {id_b}"
        )
        # Aquí se podría disparar un Model._check_company() si fuera necesario
        # Por ahora logueamos la permanencia exitosa.


def dedupe_and_move_partner_tax(cr, env, id_a, id_b):
    """Deja una sola l10n_ar.partner.tax (Percepciones/Retenciones por
    contacto) por contacto, impuesto y período, y pone en cada fila la
    compañía del impuesto que tiene configurado.

    T-125999: este modelo no está en MODEL_STRATEGY, así que su company_id
    caía en el default "CHECK" de migrate_standard_fields, que no tiene rama
    (cae al `else: continue` y ni siquiera llega a loguear el warning) — o
    sea, nunca se tocaba.

    El duplicado no viene de la sucursal: lo crea el re-mapeo de
    `l10n_ar_partner_tax.tax_id` cuando el impuesto de la sucursal se fusiona
    contra su homónimo de la matriz. Después de eso las dos filas tienen el
    mismo tax_id, y como company_id es related store de tax_id.company_id,
    las dos están en la misma compañía. Por eso corre después del merge y la
    guarda es (partner_id, tax_id, from_date, to_date), sin mirar la compañía
    de cada fila.

    De cada grupo sobrevive la de menor id; si hay tres o más, se borran
    todas salvo esa. El único campo que puede diferir es `ref` (metadata de
    origen, no de valor): se loguea y queda el de la fila que sobrevive.
    """
    if not table_exists(cr, "l10n_ar_partner_tax"):
        return

    # Cada sucursal que se fusiona dispara su propia pasada: el sufijo dice de
    # cuál habla, así dos corridas seguidas se leen como dos merges y no como
    # una repetición. Va al final del mensaje para no romper el grep por el
    # texto de siempre.
    names = {c.id: c.name for c in env["res.company"].browse([id_a, id_b])}
    ctx = "sucursal %s '%s' -> matriz %s '%s'" % (
        id_b,
        names.get(id_b, "?"),
        id_a,
        names.get(id_a, "?"),
    )
    _logger.info("l10n_ar.partner.tax: deduplicando [%s]", ctx)

    # company_id es related store de tax_id.company_id y ni el UPDATE crudo
    # del re-mapeo ni el _write de bajo nivel lo recomputan: lo derivamos del
    # impuesto antes de deduplicar, para no comparar filas con la compañía
    # desactualizada. Sin acotar a las compañías de este merge: la regla vale
    # para toda la tabla y no depende de qué par se esté fusionando.
    cr.execute(
        """
        UPDATE l10n_ar_partner_tax pt
           SET company_id = t.company_id
          FROM account_tax t
         WHERE pt.tax_id = t.id
           AND pt.company_id IS DISTINCT FROM t.company_id
        """
    )
    if cr.rowcount:
        _logger.info(
            "l10n_ar.partner.tax: se puso al día company_id (related de "
            "tax_id.company_id) en %s fila(s) [%s]",
            cr.rowcount,
            ctx,
        )

    # A propósito no se fuerza nada hacia la matriz: la compañía de la fila
    # es la del impuesto que tiene configurado, y ninguna otra. Mover por
    # company_id dejaría filas en una compañía distinta a la de su tax_id,
    # que es la inconsistencia que este bloque viene a evitar.

    # row_number() sobre (contacto, impuesto, período) ordenado por id: se
    # borra todo lo que no sea el primero, así queden dos filas o veinte. Un
    # auto-join con la misma guarda devolvía el par en las dos orientaciones
    # (a,b) y (b,a), y borraba las dos filas.
    cr.execute(
        """
        WITH ranked AS (
            SELECT id,
                   ref,
                   first_value(id) OVER w AS keep_id,
                   first_value(ref) OVER w AS keep_ref,
                   row_number() OVER w AS rn
              FROM l10n_ar_partner_tax
             WHERE company_id IN %s
            WINDOW w AS (
                PARTITION BY partner_id, tax_id, from_date, to_date
                ORDER BY id
            )
        )
        DELETE FROM l10n_ar_partner_tax t
              USING ranked r
              WHERE t.id = r.id
                AND r.rn > 1
          RETURNING t.id, r.keep_id, t.ref, r.keep_ref
        """,
        ((id_a, id_b),),
    )
    deleted = cr.fetchall()
    if not deleted:
        _logger.info("l10n_ar.partner.tax: sin duplicados que borrar [%s]", ctx)
        return

    _logger.info(
        "Eliminando l10n_ar.partner.tax duplicado: %s fila(s), queda una por "
        "contacto, impuesto y período [%s] (borrada, queda)=%s",
        len(deleted),
        ctx,
        [(d_id, keep_id) for d_id, keep_id, _d_ref, _keep_ref in deleted],
    )

    ref_mismatches = [
        (d_id, d_ref, keep_id, keep_ref)
        for d_id, keep_id, d_ref, keep_ref in deleted
        if d_ref != keep_ref
    ]
    if ref_mismatches:
        _logger.info(
            "l10n_ar.partner.tax: %s de esas filas tenían distinto `ref` que la "
            "que queda — se conservó el de la que queda [%s] "
            "(borrada, ref borrado, queda, ref que queda)=%s",
            len(ref_mismatches),
            ctx,
            ref_mismatches,
        )

    # El DELETE crudo no limpia el cache del ORM. flush=False es deliberado:
    # estas filas ya no existen, no hay nada que escribirles.
    env["l10n_ar.partner.tax"].browse(
        [d_id for d_id, _k, _dr, _kr in deleted]
    ).invalidate_recordset(flush=False)


def migrate_json_company_dependent(cr, env, id_a, id_b):
    """Busca y migra campos JSONB company_dependent"""
    id_a_str = str(id_a)
    id_b_str = str(id_b)

    # Campos que se copian de B a A pero NO se limpian de B
    # (necesarios en ambas compañías)
    COPY_ONLY_FIELDS = {
        "product.template": [
            "property_cost_method",
            "property_valuation",
            "standard_price",
        ],
        "product.product": ["standard_price"],
    }

    # 1. Buscar todos los campos company_dependent registrados
    dependent_fields = env["ir.model.fields"].search(
        [("company_dependent", "=", True), ("store", "=", True)]
    )

    # Agrupamos por modelo para hacer un solo UPDATE por tabla
    model_map = {}
    field_type_map = {}
    for f in dependent_fields:
        model_map.setdefault(f.model, []).append(f.name)
        field_type_map[(f.model, f.name)] = f.ttype

    for model_name, field_names in model_map.items():
        table = _model_table(env, model_name)
        if not table:
            _logger.info(f"Model {model_name} not found, skipping")
            continue

        # Odoo 19 guarda estos campos como JSONB
        for field_name in field_names:
            field_type = field_type_map.get((model_name, field_name))

            # Determinar si este campo debe ser copiado sin limpiar
            copy_only = field_name in COPY_ONLY_FIELDS.get(model_name, [])

            if copy_only:
                # Solo copiar de B a A (sin eliminar B)
                _logger.info(f"Copiando JSONB (sin limpiar): {model_name}.{field_name}")
                query = f"""
                    UPDATE {table}
                    SET {field_name} = jsonb_set(
                        COALESCE({field_name}, '{{}}'::jsonb),
                        '{{{id_a_str}}}',
                        {field_name}->'{id_b_str}'
                    )
                    WHERE ({field_name} ? '{id_b_str}')
                      AND NOT ({field_name} ? '{id_a_str}');
                """
                cr.execute(query)
            else:
                # Cualquier otro tipo (many2one, char, selection, etc.):
                # copiar de B a A si A todavía no tiene su propio valor, y
                # limpiar la llave de B. La operación es sobre la llave del
                # JSONB (compañía -> valor), no sobre el contenido del valor
                # en sí, así que le sirve igual a un many2one que a un char
                # — no hay tratamiento especial que dependa del tipo.
                #
                # Encontrado con account.account.code_store (char,
                # company_dependent): antes esto cala al "no hacer nada" y la
                # cuenta de la sucursal quedaba con código invisible desde la
                # matriz (no matcheaba al consolidar el plan ni se veía
                # con su código real en el plan de cuentas consolidado).
                _logger.info(
                    f"Migrando JSONB: {model_name}.{field_name} ({field_type})"
                )
                query = f"""
                    UPDATE {table}
                    SET {field_name} = (
                        CASE
                            WHEN ({field_name} ? '{id_b_str}') AND NOT ({field_name} ? '{id_a_str}')
                            THEN jsonb_set({field_name}, '{{{id_a_str}}}', {field_name}->'{id_b_str}')
                            ELSE {field_name}
                        END
                    ) - '{id_b_str}'
                    WHERE {field_name} ? '{id_b_str}';
                """
                cr.execute(query)


def get_branch_marked_code(code):
    """Inserta el marcador de sucursal sin cambiar la cuenta de grupo.

    Anteponer el primer segmento mueve la cuenta de categoría cuando el
    segundo nivel no coincide con el primero: `2.1.1.01.012` pasaba a
    `2.2.1.1.01.012`, o sea del grupo 2.1 al 2.2. El marcador va despues de
    los segmentos de encabezado -los de un digito-, que es el primer lugar
    donde no cambia la categoria: `1.1.10.00.002` -> `1.1.1.10.00.002` da lo
    mismo que antes, y `2.1.1.01.012` -> `2.1.1.2.01.012` deja de saltar de
    grupo. Si el codigo no tiene encabezado que respetar, se antepone como
    siempre.
    """
    parts = code.split(".")
    cut = 0
    while cut < len(parts) and len(parts[cut]) == 1:
        cut += 1
    if 0 < cut < len(parts):
        return ".".join(parts[:cut] + [parts[0]] + parts[cut:])
    return "%s.%s" % (parts[0], code)


def get_next_available_code(env, code, exclude_account_id=None):
    """Devuelve un código libre validando contra todas las cuentas visibles por sudo."""
    Account = env["account.account"].sudo().with_context(active_test=False)
    base_code = code
    candidate = base_code
    suffix = 1

    while True:
        domain = [("code", "=", candidate)]
        if exclude_account_id:
            domain.append(("id", "!=", exclude_account_id))

        if not Account.search_count(domain):
            return candidate

        candidate = f"{base_code}.{suffix}"
        suffix += 1


def set_account_code_sql(cr, account_id, root_id, new_code):
    """Escribe el código de una cuenta por SQL, en la clave de la raíz.

    Por ORM no se puede: `saas_client_account` prohíbe modificar una cuenta de
    liquidez que sea default de un diario y tenga asientos
    (`_check_account_type_used_in_journals`, sin bypass por contexto), y esas
    son justo las que hay que renumerar. El propio Odoo escribe `code_store`
    por SQL en `_action_merge` por el mismo tipo de motivo.

    Como no pasa por el ORM, el llamador es el que garantiza que el código
    esté libre en todo el árbol.
    """
    cr.execute(
        """
        UPDATE account_account
           SET code_store = jsonb_set(
                COALESCE(code_store, '{}'::jsonb),
                ARRAY[%s],
                to_jsonb(%s::text),
                true
           )
         WHERE id = %s
        """,
        (str(root_id), new_code, account_id),
    )


@contextmanager
def without_company_dependent_remap(env, model_name):
    """Deja el remapeo de los many2one company-dependent fuera del merge del core.

    `_update_reference_fields_generic` (base_partner_merge) reescribe por cada
    merge la tabla entera de cada campo company-dependent que apunta al modelo
    (`WHERE campo IS NOT NULL`), cambie o no la fila, y dentro de la transacción
    del `-u` esas versiones muertas no se reciclan. Mientras corre el wizard la
    entrada del registry queda vacía; el remapeo lo hace
    `remap_company_dependent_refs`, acotado a las filas que sí cambian.
    """
    collector = env.registry.many2one_company_dependents
    fields = collector[model_name]
    collector[model_name] = ()
    try:
        yield fields
    finally:
        collector[model_name] = fields


def remap_company_dependent_refs(env, fields, src_ids, dst_id):
    """Apunta a `dst_id` los company-dependent que referencian `src_ids`.

    Misma reescritura del jsonb que hace el core, pero solo en las filas donde
    alguna compañía apunta a una cuenta fusionada.
    """
    if not src_ids:
        return
    mapping = json.dumps({str(src_id): dst_id for src_id in src_ids})
    env.flush_all()
    for field in fields:
        env.cr.execute(
            SQL(
                """
                UPDATE %(table)s
                   SET %(field)s = (
                       SELECT jsonb_object_agg(
                                  key,
                                  COALESCE((%(mapping)s::jsonb ->> value)::int, value::int)
                              )
                         FROM jsonb_each_text(%(field)s)
                   )
                 WHERE %(field)s IS NOT NULL
                   AND EXISTS (
                       SELECT 1
                         FROM jsonb_each_text(%(field)s) AS ref
                        WHERE %(mapping)s::jsonb ? ref.value
                   )
                """,
                table=SQL.identifier(env[field.model_name]._table),
                field=SQL.identifier(field.name),
                mapping=mapping,
            )
        )
        env[field.model_name].invalidate_model([field.name])


def merge_same_account(env, id_a, code, account_type, accounts):
    """Fusiona un grupo de cuentas que son la misma cuenta y devuelve la que queda.

    Llama a `wizard._action_merge()` directo, sin pasar por las líneas del
    asistente interactivo — ahí viven las protecciones nativas de Odoo
    (`account/wizard/account_merge_wizard.py`), así que ninguna corre sola acá y
    hay que replicarlas a mano (T-73832):
    - cuentas de banco/caja nunca se fusionan (dos cajas físicas distintas no
      son "la misma cuenta" aunque compartan código);
    - dos cuentas que ya comparten una compañía entre sí no se fusionan (no hay
      forma sin ambigüedad de decidir cuál se queda con esa compañía);
    - si más de una tiene asientos hasheados (inalterables), no se fusionan:
      fusionar borra todas menos una y un asiento hasheado no puede perder la
      cuenta a la que apunta;
    - si alguna tiene apuntes de una compañía fuera de las del grupo (dato
      heredado: facturas de una compañía cargadas en cuentas de otra), no se
      fusionan: `_check_company_consistency` rechaza la cuenta resultante.

    Si no se puede fusionar devuelve el grupo entero sin tocar.
    """
    if len(accounts) <= 1:
        return accounts

    if account_type in ("asset_bank", "asset_cash"):
        _logger.warning(
            "SALTANDO MERGE de cuentas de liquidez con code=%s (ids=%s): "
            "son cuentas físicas distintas aunque compartan código",
            code,
            accounts.ids,
        )
        return accounts

    companies_seen = env["res.company"]
    for account in accounts:
        if account.company_ids & companies_seen:
            _logger.warning(
                "SALTANDO MERGE de cuentas con code=%s (ids=%s): dos o más ya comparten compañía entre sí",
                code,
                accounts.ids,
            )
            return accounts
        companies_seen |= account.company_ids

    hashed_account_ids = set(
        env["account.move.line"]
        .search(
            [
                ("account_id", "in", accounts.ids),
                ("move_id.inalterable_hash", "!=", False),
            ]
        )
        .mapped("account_id.id")
    )
    if len(hashed_account_ids) > 1:
        _logger.warning(
            "SALTANDO MERGE de cuentas con code=%s (ids=%s): más de una tiene asientos hasheados (%s)",
            code,
            accounts.ids,
            hashed_account_ids,
        )
        return accounts

    # Mismo dominio que `_check_company_consistency` sobre la unión de
    # compañías que `_action_merge` le escribe a la cuenta que queda.
    foreign_lines = env["account.move.line"].sudo().search(
        [
            ("account_id", "in", accounts.ids),
            "!",
            ("company_id", "child_of", companies_seen.ids),
        ],
        limit=20,
    )
    if foreign_lines:
        _logger.warning(
            "SALTANDO MERGE de cuentas con code=%s (ids=%s): tienen apuntes de compañías "
            "fuera del grupo (%s), por ejemplo en los asientos %s",
            code,
            accounts.ids,
            foreign_lines.company_id.ids,
            foreign_lines.move_id.ids,
        )
        return accounts

    _logger.info("FUSIONANDO CUENTAS: code=%s, ids=%s", code, accounts.ids)
    # La cuenta con asientos hasheados tiene que sobrevivir: `_action_merge`
    # conserva la primera del recordset, igual que el asistente interactivo.
    ordered = accounts.sorted(lambda a: a.id in hashed_account_ids, reverse=True)
    wizard = (
        env["account.merge.wizard"]
        .with_context(
            {
                "allowed_company_ids": [id_a],
                "active_model": "account.account",
                "active_ids": accounts.ids,
            }
        )
        .create({"is_group_by_name": False})
    )
    with without_company_dependent_remap(env, "account.account") as fields:
        wizard._action_merge(ordered)
        remap_company_dependent_refs(env, fields, ordered[1:].ids, ordered[0].id)
    return ordered[0]


def get_branch_tied_account_ids(cr, env, branch):
    """Ids de las cuentas que la sucursal referencia.

    Los tres usos que definen si una cuenta es de la sucursal (T-73832):
    apuntes contables, diarios e impuestos. Los apuntes van por SQL porque el
    volumen no entra en un recordset.
    """
    cr.execute(
        "SELECT DISTINCT account_id FROM account_move_line "
        "WHERE company_id = %s AND account_id IS NOT NULL",
        (branch.id,),
    )
    tied_ids = {row[0] for row in cr.fetchall()}

    journals = (
        env["account.journal"]
        .with_context(active_test=False)
        .search([("company_id", "=", branch.id)])
    )
    taxes = env["account.tax.repartition.line"].search([("company_id", "=", branch.id)])
    # Las líneas de método de pago se buscan por diario: account.journal no
    # tiene un campo único con todas (son inbound_ y outbound_ por separado).
    payment_lines = env["account.payment.method.line"].search(
        [("journal_id", "in", journals.ids)]
    )
    for records in (journals, payment_lines, taxes):
        # Recorremos los campos en vez de nombrarlos: cada localización agrega
        # cuentas por defecto propias y una lista a mano se desactualiza.
        for name, field in records._fields.items():
            if (
                field.comodel_name == "account.account"
                and field.store
                and not field.company_dependent
            ):
                tied_ids.update(records.mapped(name).ids)
    return tied_ids


def archive_unused_branch_accounts(cr, env, id_a, branches):
    """Archiva en la sucursal las cuentas que no tienen nada atado.

    Lo que no tiene par en la matriz se queda en la sucursal; si además no la
    referencia nada de esa sucursal (ni apuntes, ni diarios, ni impuestos), no
    la usa nadie y se archiva ahí mismo (T-73832). No sube a la matriz: si no
    tiene uso, no hay nada que sumarle al plan de la matriz.

    Las cuentas que la sucursal comparte con la matriz quedan afuera: esas son
    del plan de la matriz y no las decide esta pasada.
    """
    Account = env["account.account"].with_context(active_test=False)
    for branch in branches:
        tied_ids = get_branch_tied_account_ids(cr, env, branch)
        branch_accounts = Account.search(
            [
                ("company_ids", "in", branch.ids),
                ("company_ids", "not in", [id_a]),
                ("active", "=", True),
            ]
        )
        to_archive = branch_accounts - Account.browse(tied_ids)
        to_archive.write({"active": False})
        _logger.info(
            "Sucursal %s: se archivan %s cuentas sin uso, quedan activas %s",
            branch.id,
            len(to_archive),
            len(branch_accounts) - len(to_archive),
        )


def _normalize_account_name(name):
    return " ".join((name or "").split()).casefold()


def consolidate_branch_accounts(cr, env, id_a):
    """Consolida el plan de cuentas del árbol de id_a después del re-parenting.

    Por cada código repetido en el árbol: fusiona lo que es la misma cuenta en
    la matriz y en la sucursal (mismo código, nombre, tipo, moneda y conciliable) y
    renumera lo que quedó repetido. Al final archiva las cuentas de sucursal que no
    tienen nada atado (T-73832).
    """
    branches = env["res.company"].browse(id_a).child_ids
    if not branches:
        _logger.info("La compañía %s no tiene sucursales, nada que consolidar", id_a)
        return

    # `code` sale de `code_store`, indexado por la RAÍZ de la compañía: sin este
    # contexto se lee el código de otra compañía.
    env = env(context=dict(env.context, allowed_company_ids=[id_a]))
    Account = env["account.account"].with_context(active_test=False)
    by_code = {}
    for account in Account.search(
        [
            ("company_ids", "child_of", [id_a]),
            ("company_ids.active", "=", True),
            ("code", "!=", False),
        ],
        order="code, id",
    ):
        by_code.setdefault(account.code, Account)
        by_code[account.code] |= account

    merged = renumbered = 0
    for code, same_code in by_code.items():
        if len(same_code) <= 1:
            continue

        # Comparten código: son la misma cuenta solo si además comparten nombre
        # y la clave del asistente nativo (`_get_grouping_key`). El código solo no
        # alcanza: una sucursal que venía de otra compañía puede tener su plan con
        # los códigos corridos (ej. su "IVA crédito fiscal" en el código que la
        # matriz usa para "IVA 2do Parráfo a favor"), y fusionarlas manda sus
        # apuntes e impuestos a otra cuenta. Sin `reconcile`, la que queda puede no
        # ser conciliable y dejar partidas abiertas colgadas.
        pairs = {}
        for account in same_code:
            key = (
                _normalize_account_name(account.name),
                account.account_type,
                account.non_trade,
                account.currency_id.id,
                account.reconcile,
                account.active,
            )
            pairs.setdefault(key, Account)
            pairs[key] |= account

        survivors = Account
        for (_name, account_type, *_rest), pair in pairs.items():
            kept = merge_same_account(env, id_a, code, account_type, pair)
            if len(kept) < len(pair):
                merged += 1
            survivors |= kept

        # Un código no se puede repetir en el árbol: `_ensure_code_is_unique` lo
        # valida contra la compañía, sus padres y sus hijas. Lo que quedó
        # repetido (liquidez, nombres o tipos distintos) se renumera, y el
        # código original se lo queda la matriz para no tocar su plan.
        if len(survivors) > 1:
            from_parent = survivors.filtered(lambda a: id_a in a.company_ids.ids)
            keeper = (from_parent or survivors).sorted("id")[0]
            for account in survivors - keeper:
                # La sucursal no hereda el sufijo ".1": lleva una copia del
                # primer segmento del código como marcador propio
                # (ej. 1.1.10.00.002 -> 1.1.1.10.00.002), insertada donde no
                # le cambia la categoría. Sigue siendo
                # `get_next_available_code` el que garantiza que quede libre
                # en todo el árbol — si el marcador también colisionara (no
                # debería, es un namespace nuevo), cae al sufijo .1/.2 de
                # siempre en vez de fallar.
                new_code = get_next_available_code(
                    env, get_branch_marked_code(code), exclude_account_id=account.id
                )
                _logger.info(
                    "RENUMERANDO cuenta id=%s '%s' (compañías %s): code '%s' -> '%s'",
                    account.id,
                    account.name,
                    account.company_ids.ids,
                    code,
                    new_code,
                )
                set_account_code_sql(cr, account.id, id_a, new_code)
                renumbered += 1

    if renumbered:
        # Los códigos nuevos se escribieron por SQL: sin esto el ORM sigue
        # sirviendo los viejos desde la caché.
        env["account.account"].invalidate_model(["code_store"])

    _logger.info(
        "Consolidación de cuentas: %s grupos fusionados, %s cuentas renumeradas",
        merged,
        renumbered,
    )
    share_tax_accounts_with_parent(cr, env, id_a)
    archive_unused_branch_accounts(cr, env, id_a, branches)


def share_tax_accounts_with_parent(cr, env, id_a):
    """Deja visibles desde la matriz las cuentas de los impuestos que subieron.

    `handle_merge_or_move` sube los impuestos de la sucursal a la matriz, pero
    sus repartition lines siguen apuntando a cuentas que solo son de la
    sucursal, y `account_id` tiene `check_company` con `parent_of`: desde la
    matriz esa cuenta no es válida. Si en la matriz hay una cuenta con el
    mismo nombre (normalizado), tipo y moneda, se fusionan aunque el código
    sea distinto; si no, se le suma la matriz a `company_ids`.
    """
    Account = env["account.account"].with_context(active_test=False)
    # Por `tax_id.company_id` y no por `company_id`: ese es un related stored
    # y `handle_merge_or_move` sube los impuestos con `_write`, que no lo
    # recalcula — las líneas de los impuestos que subieron siguen diciendo la
    # sucursal y quedarían afuera.
    orphan_accounts = (
        env["account.tax.repartition.line"]
        .search([("tax_id.company_id", "=", id_a), ("account_id", "!=", False)])
        .account_id.filtered(lambda a: id_a not in a.company_ids.ids)
    )
    if not orphan_accounts:
        return

    parent_by_key = {}
    for account in Account.search([("company_ids", "in", [id_a])]):
        key = (
            _normalize_account_name(account.name),
            account.account_type,
            account.currency_id.id,
        )
        parent_by_key.setdefault(key, Account)
        parent_by_key[key] |= account

    to_share = Account
    merged = 0
    for account in orphan_accounts:
        key = (
            _normalize_account_name(account.name),
            account.account_type,
            account.currency_id.id,
        )
        candidates = parent_by_key.get(key, Account)
        if len(candidates) > 1:
            _logger.warning(
                "Cuenta de impuesto id=%s '%s': hay %s cuentas equivalentes en la matriz (%s), "
                "no se fusiona y se comparte con la matriz",
                account.id,
                account.name,
                len(candidates),
                candidates.ids,
            )
        elif candidates:
            # La de la matriz va primero para que sea la que queda.
            kept = merge_same_account(
                env, id_a, account.code, account.account_type, candidates | account
            )
            if len(kept) == 1:
                # Si sobrevivió la de la sucursal (asientos hasheados), la de
                # la matriz ya no existe: la próxima tiene que ir contra esta.
                parent_by_key[key] = kept
                merged += 1
                continue
        to_share |= account

    if to_share:
        # Por SQL por el mismo motivo que `set_account_code_sql`: el ORM
        # bloquea escribir cuentas de liquidez usadas en diarios con asientos.
        field = Account._fields["company_ids"]
        cr.execute(
            SQL(
                "INSERT INTO %s (%s, %s) SELECT unnest(%s), %s ON CONFLICT DO NOTHING",
                SQL.identifier(field.relation),
                SQL.identifier(field.column1),
                SQL.identifier(field.column2),
                to_share.ids,
                id_a,
            )
        )
        Account.invalidate_model(["company_ids"])
        _logger.warning(
            "Cuentas de impuesto compartidas con la matriz %s (sin equivalente): %s",
            id_a,
            to_share.ids,
        )

    _logger.info(
        "Cuentas de impuesto: %s fusionadas con la matriz, %s compartidas",
        merged,
        len(to_share),
    )


# ============================================================================
# STORE TO BRANCH MIGRATION FUNCTIONS
# ============================================================================


# def rebuild_store_mapping_from_backup(cr, env, parent_company_id, branch_company_ids):
#     """
#     Reconstruye el mapeo {store_id: company_id} desde la tabla de backup res_store_bu.

#     Se usa en vez de guardar este mapeo en el parámetro de sistema.
#     La tabla res_store_bu fue creada por el pre-migration script antes de que
#     el módulo base_multi_store fuera deprecado.

#     Returns:
#         dict: {store_id: company_id}
#     """
#     if not table_exists(cr, "res_store_bu"):
#         _logger.warning(
#             "Table res_store_bu not found. Run pre-migration script first."
#         )
#         return {}

#     Company = env["res.company"]
#     store_to_company = {}

#     # Leer todos los stores desde el backup, empezando por los que no tienen parent
#     cr.execute(
#         "SELECT id, name, parent_id, company_id FROM res_store_bu ORDER BY parent_id NULLS FIRST"
#     )
#     stores_data = cr.fetchall()  # [(id, name, parent_id, company_id), ...]

#     if not stores_data:
#         return {}

#     # El store parent es el primero sin parent_id
#     parent_store = next((s for s in stores_data if s[2] is None), stores_data[0])
#     store_to_company[parent_store[0]] = parent_company_id

#     for store_id, store_name, store_parent_id, store_original_company_id in stores_data:
#         if store_id in store_to_company:
#             continue

#         # Si el store tenía company_id y esa company es una de las branches, usarla
#         if store_original_company_id and store_original_company_id in branch_company_ids:
#             store_to_company[store_id] = store_original_company_id
#             _logger.info(
#                 "Mapping store %s ('%s') -> company %s (from original company_id)",
#                 store_id, store_name, store_original_company_id,
#             )
#             continue

#         # Buscar company por nombre entre las branches
#         company = Company.search(
#             [("name", "=", store_name), ("id", "in", branch_company_ids)], limit=1
#         )
#         if company:
#             store_to_company[store_id] = company.id
#             _logger.info(
#                 "Mapping store %s ('%s') -> company %s '%s' (by name)",
#                 store_id, store_name, company.id, company.name,
#             )
#         else:
#             # Fallback: usar parent company
#             store_to_company[store_id] = parent_company_id
#             _logger.warning(
#                 "Could not find matching company for store '%s', mapping to parent company",
#                 store_name,
#             )

#     return store_to_company


def _store_mapping_is_stale(env, mapping):
    """True si `mapping` ({'a': parent_id, 'b': [branch_ids], ...}) referencia
    companies que ya no existen.

    El parámetro migration_19_end_store_to_branch puede sobrevivir a un
    reintento de la migración (la base de upgrade se resetea/recopia entre
    intentos, pero el ir.config_parameter queda de una corrida anterior).
    Si eso pasa, migrate_store_to_branch explota con MissingError al
    resolver una company que ya no está (T-126384). Cualquier caller que
    confíe en el mapeo guardado tiene que chequear esto primero.
    """
    if not mapping or not mapping.get("a"):
        return False
    company_ids = {mapping["a"], *(mapping.get("b") or [])}
    existing = (
        env["res.company"]
        .with_context(active_test=False)
        .search_count([("id", "in", list(company_ids))])
    )
    return existing != len(company_ids)


def get_store_to_company_mapping(env):
    """
    Crea o encuentra el mapeo entre stores y companies.

    El parámetro guardado contiene {'a': parent_id, 'b': [branch_ids],
    'store_mapping': {store_id: company_id}}. store_mapping cubre TODOS los
    stores de res_store_bu, incluido el store raíz (antes se descartaba de
    la migración de campos porque no entraba en 'b' — ver T-125292).

    Reglas:
    - La company parent (A) es la que NO tiene parent_id.
    - Cada store se resuelve, en orden: (1) override manual explícito vía el
      parámetro `migration_19_end_store_overrides` — para casos donde el
      cliente pide agrupar un store bajo una branch puntual que ningún
      heurístico puede adivinar (ej. T-125292: "Casa Central" tiene que
      terminar en la company de la sucursal Decoexpress, no en la parent ni
      en una branch propia); (2) company existente con el mismo nombre —
      primero entre las activas y después incluyendo las archivadas, que se
      reusan tal cual, sin desarchivar (T-75471); (3) el store raíz cae en la
      parent (comportamiento histórico) y cualquier otro store sin match se
      crea como branch nueva.

    Returns:
        dict: {'a': parent_id, 'b': [branch_ids], 'store_mapping': {store_id: company_id}}
    """
    cr = env.cr

    # La tabla de origen puede ser res_store_bu (si aún existe) o res_store_bu (backup)
    source_table = None
    if table_exists(cr, "res_store_bu"):
        source_table = "res_store_bu"
    else:
        return {}

    Company = env["res.company"]

    # Intentar obtener el mapeo guardado. Los parámetros guardados por una
    # versión previa de este script solo traen 'a'/'b' (sin store_mapping);
    # en ese caso los callers hacen fallback al matching legacy por nombre,
    # así que no forzamos una reconstrucción acá.
    saved_mapping = safe_eval(
        env["ir.config_parameter"]
        .sudo()
        .get_param("migration_19_end_store_to_branch", "{}")
    )

    if saved_mapping:
        if _store_mapping_is_stale(env, saved_mapping):
            _logger.warning(
                "migration_19_end_store_to_branch %s references companies that "
                "no longer exist - discarding and rebuilding (T-126384).",
                saved_mapping,
            )
            env["ir.config_parameter"].sudo().set_param(
                "migration_19_end_store_to_branch", "{}"
            )
        else:
            return saved_mapping

    # Override manual opcional: {store_id: company_id}. Se consulta ANTES de
    # construir el mapping automático, para los stores que no se pueden
    # resolver por heurística (ni "match por nombre" ni "el raíz es la
    # parent"). Ejemplo real (T-125292):
    #   migration_19_end_store_overrides = "{123: 45}"
    # mapea el store 123 (res_store_bu.id) directo a la company 45, sin
    # pasar por la búsqueda por nombre ni crear una branch nueva.
    store_overrides = (
        safe_eval(
            env["ir.config_parameter"]
            .sudo()
            .get_param("migration_19_end_store_overrides", "{}")
        )
        or {}
    )
    store_overrides = {int(k): int(v) for k, v in store_overrides.items()}

    # ---- Primera ejecución: construir el mapping ----

    # Leer stores desde la tabla fuente via SQL (funciona aunque el modelo ya no exista)
    cr.execute(
        f"SELECT id, name, parent_id, company_id FROM {source_table} ORDER BY parent_id NULLS FIRST"
    )
    stores_data = cr.fetchall()  # [(id, name, parent_id, company_id), ...]

    if not stores_data:
        return {}

    # El store raíz es el primero sin parent_id. Se resuelve acá arriba porque
    # la detección de la parent company de abajo también lo necesita; el loop
    # del mapping lo usa para el fallback histórico ("el store raíz cae en la
    # parent"). Ya NO se fuerza al store raíz a la parent company al armar el
    # mapping: se resuelve como cualquier otro store (override > match por
    # nombre > fallback a la parent), para no perder de vista sus registros
    # cuando el destino real es otro (ver T-125292: el store raíz "Casa
    # Central" no es la parent ni una branch propia, es parte de otra sucursal
    # ya existente).
    root_store = next((s for s in stores_data if s[2] is None), stores_data[0])
    parent_store_id = root_store[0]

    # Identificar la company parent (la que no tiene parent_id)
    parent_company = False
    # Bases without sale or stock fall back to the root store's company below.
    if table_exists(cr, "sale_order") and table_exists(cr, "stock_warehouse"):
        cr.execute(
            """
                SELECT DISTINCT(so.company_id)
                FROM sale_order so
                JOIN stock_warehouse sw
                    ON sw.company_id=so.company_id
                JOIN res_company rc
                    ON rc.id=sw.company_id
                WHERE rc.parent_id IS NULL AND rc.active = TRUE
            """
        )
        parent_company_query = cr.fetchall()
        if parent_company_query and len(parent_company_query) == 1:
            parent_company = Company.browse(parent_company_query[0][0])

    if not parent_company:
        # La parent sale de la company del STORE RAIZ (root_store). Es el
        # mismo criterio que aplica el loop de abajo ("el store raíz cae en la
        # parent"), solo que resuelto por la company que el store ya tenía
        # en 18.
        #
        # Antes esto era una query con JOIN res_company rc ON rc.id =
        # rsb.parent_id. res_store.parent_id tiene FK a res_store, no a
        # res_company (res_store_parent_id_fkey -> res_store(id)), así que el
        # JOIN no resolvía la company padre de nada: emparejaba el id de un
        # STORE con el de una COMPANY cualquiera que tuviera ese mismo número.
        # En la base canónica el único parent_id no nulo es 4 (los stores
        # "Unidad A/B" cuelgan del store 4) y existe una company 4, así que
        # toda la jerarquía terminaba colgada de "(AR) Exento" por coincidencia
        # de ids.
        #
        # Se resuelve sobre root_store y no con un DISTINCT sobre todos los
        # stores sin parent_id: el store raíz ya quedó elegido arriba, y un
        # DISTINCT que devolviera dos companies tiraría abajo esa elección para
        # caer en una company cualquiera. Tampoco se pide que la company sea
        # raíz: de eso se encarga el `while` de acá abajo, que sube hasta la
        # raíz del árbol. Pedirlo en la condición descartaba el único dato
        # bueno que hay cuando el store raíz cuelga de una branch.
        root_store_company = Company.browse(root_store[3]).exists()
        if root_store_company and root_store_company.active:
            parent_company = root_store_company
        else:
            parent_company = Company.search(
                [("active", "=", True), ("parent_id", "=", False)], limit=1
            )

    # En stores->branches, A siempre debe ser raíz (nunca una branch).
    if parent_company and parent_company.parent_id:
        _logger.warning(
            "Detected branch company %s (ID: %s) as parent candidate; switching to root company",
            parent_company.name,
            parent_company.id,
        )
        while parent_company.parent_id:
            parent_company = parent_company.parent_id

    if not parent_company:
        raise UserError("No se encontró una compañía activa para usar como parent")

    _logger.info(
        "Parent company identified: %s (ID: %s)", parent_company.name, parent_company.id
    )

    store_to_company = {}
    branch_company_ids = []

    for store_id, store_name, store_parent_id, store_original_company_id in stores_data:
        if store_id in store_to_company:
            continue

        is_root_store = store_id == parent_store_id

        if store_id in store_overrides:
            target_company = Company.browse(store_overrides[store_id])
            if not target_company.exists():
                raise UserError(
                    f"migration_19_end_store_overrides mapea el store {store_id} "
                    f"a la company {store_overrides[store_id]}, que no existe."
                )
            store_to_company[store_id] = target_company.id
            if target_company.id != parent_company.id:
                branch_company_ids.append(target_company.id)
            _logger.info(
                "Override manual: store '%s' (ID: %s) -> company '%s' (ID: %s)",
                store_name,
                store_id,
                target_company.name,
                target_company.id,
            )
            continue

            # Buscar company existente por nombre. Dos pasadas a proposito: primero
        # entre las activas (comportamiento historico, y la que gana si hay una
        # homonima de cada tipo) y recien despues incluyendo las archivadas.
        #
        # Sin la segunda pasada, una company archivada homonima no la ve nadie
        # -- `search` filtra `active = true` por default, y eso deja afuera
        # tambien a las que tienen `active` en NULL --, el store se iba por la
        # rama de crear una branch nueva con ese mismo nombre y el `create` de
        # abajo moria contra la constraint de unicidad:
        #
        #   psycopg2.errors.UniqueViolation: duplicate key value violates
        #   unique constraint "res_company_name_uniq"
        #
        # Como esto corre en `end-migration`, esa excepcion no se lleva puesto
        # solo al store: corta el `-u all` entero y el upgrade del cliente
        # queda caido (T-75471).
        #
        # La company archivada se REUSA TAL CUAL: se mapea el store ahi y se
        # cuelga de la parent como cualquier branch, pero NO se desarchiva. Es
        # una decision explicita -- la migracion no cambia por su cuenta la
        # visibilidad de una company que el cliente archivo --, y tiene una
        # contra que hay que saber: los registros de ese store terminan en una
        # company inactiva, invisible en la UI y fuera de los dominios por
        # default hasta que alguien la desarchive a mano. Si el destino tiene
        # que ser otro, para eso esta `migration_19_end_store_overrides`.
        existing_company = Company.search([("name", "=", store_name)], limit=1)
        if not existing_company:
            existing_company = Company.with_context(active_test=False).search(
                [("name", "=", store_name)], limit=1
            )
            if existing_company:
                _logger.warning(
                    "Store '%s' (ID: %s) matched the ARCHIVED company '%s' "
                    "(ID: %s); reusing it as a branch WITHOUT unarchiving it - "
                    "its records will land in an inactive company (T-75471).",
                    store_name,
                    store_id,
                    existing_company.name,
                    existing_company.id,
                )
        if existing_company:
            store_to_company[store_id] = existing_company.id
            branch_company_ids.append(existing_company.id)
            _logger.info(
                "Found existing company '%s' for store '%s'",
                existing_company.name,
                store_name,
            )
        elif is_root_store:
            # Sin override y sin company homónima: comportamiento histórico,
            # el store raíz asume la identidad de la parent (no se crea una
            # branch nueva para él).
            store_to_company[store_id] = parent_company.id
            _logger.info(
                "Mapping root store '%s' (ID: %s) -> parent company '%s' (ID: %s)",
                store_name,
                store_id,
                parent_company.name,
                parent_company.id,
            )
        else:
            # Determinar parent de la nueva branch
            company_parent_id = parent_company.id
            if store_parent_id and store_parent_id in store_to_company:
                company_parent_id = store_to_company[store_parent_id]

            # OJO: NO seteamos parent_id en el create. El override de
            # res.company.create (addon payment) duplica en la company nueva los
            # payment.provider instalados del usuario actual, y el copy() de
            # website_payment copia el website_id del provider del ancestro cuando
            # la nueva company ya cuelga del parent
            # (src.company_id in copy.company_id.parent_ids). Como
            # website._check_company_domain es EXACTO (no parent_of), esa web del
            # parent en un provider de la branch dispara _check_company
            # ("Transferencia bancaria"/Obera vs Website/TOP NEUMATICOS) y rompe
            # el create. Creamos sin parent y asignamos la jerarquía con _write
            # después (write no re-dispara la duplicación de providers).
            new_company = Company.with_context(no_chart_of_accounts=True).create(
                {
                    "name": store_name,
                    "currency_id": parent_company.currency_id.id,
                    "l10n_ar_afip_responsibility_type_id": parent_company.l10n_ar_afip_responsibility_type_id.id,
                }
            )
            if company_parent_id:
                new_company._write({"parent_id": company_parent_id})
            store_to_company[store_id] = new_company.id
            branch_company_ids.append(new_company.id)
            _logger.info(
                "Created new branch company '%s' (ID: %s) for store '%s' (ID: %s)",
                new_company.name,
                new_company.id,
                store_name,
                store_id,
            )

    # Dedup preservando orden: dos stores distintos pueden resolver a la
    # misma company (ej. un override que apunta al id de una branch que otro
    # store ya creó/encontró por nombre — ver caso Casa Central -> Decoexpress
    # en T-125292). migrate_store_to_branch no es tolerante a IDs repetidos
    # en 'b' (re-procesa merge de config dos veces para la misma branch).
    branch_company_ids = list(dict.fromkeys(branch_company_ids))

    # Guardar 'a', 'b' y el store_mapping completo (store raíz incluido) para
    # que migrate_store_fields_to_company pueda mover TODOS los registros
    # store_id-referenciados, no solo los de las branches en 'b'.
    base_mapping = {
        "a": parent_company.id,
        "b": branch_company_ids,
        "store_mapping": store_to_company,
    }
    env["ir.config_parameter"].sudo().set_param(
        "migration_19_end_store_to_branch", str(base_mapping)
    )
    _logger.info("Saved mapping to parameter: %s", base_mapping)

    return base_mapping


def _free_journal_code(cr, base_code):
    """Devuelve un code de diario de <=5 chars que no exista en NINGUNA company.

    El campo account.journal.code es size=5 y tiene UNIQUE(company_id, code).
    Buscamos un code globalmente libre (más estricto que lo necesario, pero
    evita cualquier colisión tanto en la company origen como en la destino
    mientras movemos el diario).
    """
    base = (base_code or "J")[:5]
    cr.execute("SELECT code FROM account_journal")
    taken = {r[0] for r in cr.fetchall()}
    if base not in taken:
        return base
    n = 1
    while True:
        suffix = str(n)
        candidate = base[: 5 - len(suffix)] + suffix
        if candidate not in taken:
            return candidate
        n += 1


def _resolve_journal_code_collisions(
    cr, target_company_id, store_name=None, store_id_bu=None
):
    """Libera colisiones de UNIQUE(company_id, code) antes de mover diarios.

    Al mover los diarios de un store a su branch (UPDATE company_id), la branch
    destino puede terminar con dos diarios del mismo code:
      - uno que ya estaba ahí (re-run, company preexistente, o diario
        auto-creado al dar de alta la branch), y/o
      - dos entrantes con el mismo code provenientes de companies distintas
        (colisión dentro del mismo batch del UPDATE).
    Cualquiera de los dos viola account_journal_code_company_uniq.

    Calculamos el CONJUNTO FINAL de diarios que quedará en target_company_id
    (los que ya están + todos los entrantes del store) y, por cada code
    duplicado, dejamos el code original al diario con MÁS asientos y renombramos
    el resto a un code libre. Así preservamos la continuidad del operativo.

    El store de origen se filtra por `store_id_bu` (preferido: es el id real
    en res_store_bu, sin ambigüedad) o por `store_name` (legacy: solo es
    correcto cuando el nombre de la company destino coincide con el nombre
    del store, que es el caso del camino viejo de matching por nombre — NO
    lo es para el store raíz, cuyo destino puede ser la parent u otra branch
    con un nombre totalmente distinto — ver T-125292, corrió con
    store_name=company del destino y no encontró el store real).
    """
    if store_id_bu is not None:
        store_filter_sql = "j.store_id = %s"
        store_filter_param = store_id_bu
    else:
        store_filter_sql = (
            "j.store_id IN (SELECT id FROM res_store_bu WHERE name ILIKE %s)"
        )
        store_filter_param = store_name

    # Conjunto final que vivirá en target_company_id tras el UPDATE:
    #  - los que ya están en target
    #  - los que se moverán (store coincide y company != target)
    cr.execute(
        f"""
        SELECT j.id, j.code,
               (SELECT count(*) FROM account_move m WHERE m.journal_id = j.id)
          FROM account_journal j
         WHERE j.company_id = %s
            OR (j.company_id IS DISTINCT FROM %s
                AND {store_filter_sql})
        """,
        (target_company_id, target_company_id, store_filter_param),
    )
    rows = cr.fetchall()  # [(id, code, moves), ...]

    by_code = {}
    for jid, code, moves in rows:
        by_code.setdefault(code, []).append((moves, jid))

    for code, journals in by_code.items():
        if len(journals) < 2:
            continue
        # Mayor cantidad de asientos primero (desempate por id); ese conserva
        # el code, el resto se renombran.
        journals.sort(reverse=True)
        keeper_moves, keeper_id = journals[0]
        for moves, jid in journals[1:]:
            new_code = _free_journal_code(cr, code)
            cr.execute(
                "UPDATE account_journal SET code = %s WHERE id = %s",
                (new_code, jid),
            )
            _logger.warning(
                "Colisión de code '%s' al consolidar en company %s: diario id=%s "
                "(%s asientos) renombrado a '%s'. Conserva el code id=%s "
                "(%s asientos). Revisar si deben fusionarse.",
                code,
                target_company_id,
                jid,
                moves,
                new_code,
                keeper_id,
                keeper_moves,
            )


def set_journals_shared_to_branches(env, shared, domain=None):
    """Set account.journal.shared_to_branches tolerating both shapes of the field.

    account_ux turned the flag into a scope in 19.0.1.27.0: it stopped being a
    Boolean and became a Selection (all / legal_entity / none), and its
    pre-migration converts the existing column with True -> 'all' and
    False -> 'none'. That migration runs with the module upgrade, so by the time
    this end-migration runs the column is already a varchar and writing the old
    booleans blows up with

        ValueError: Wrong value for account.journal.shared_to_branches: True

    Resolving the value from the field type keeps the script working against
    both shapes instead of pinning it to one version of account_ux. It matters
    in the boolean direction too: writing the string 'none' on a Boolean field
    would be worse than the crash, because a non-empty string is truthy and
    every journal would end up silently shared.

    'all' is the equivalent of the old True and not 'legal_entity' on purpose,
    same criterion as the account_ux migration: narrowing the scope is a product
    decision, not part of turning a flag into a scope. (T-127216)
    """
    field = env["account.journal"]._fields.get("shared_to_branches")
    if not field:
        return

    if field.type == "selection":
        value = "all" if shared else "none"
    else:
        value = shared

    journals = env["account.journal"].search(domain or [])
    journals.write({"shared_to_branches": value})
    _logger.info(
        "Set shared_to_branches=%r on %s journals",
        value,
        len(journals),
    )


def migrate_store_fields_to_company(cr, env, mapping):
    """
    Migra todos los campos store_id a company_id según el mapeo.

    Args:
        mapping: dict {'a': parent_id, 'b': [branch_ids], 'store_mapping': {store_id: company_id}}

    Camino nuevo (mapping trae 'store_mapping'): un UPDATE por store,
    matcheando por id contra el propio field_name (ej. warehouse.store_id =
    <store_id>). Cubre TODOS los stores resueltos en get_store_to_company_mapping,
    store raíz incluido — antes ese store quedaba afuera porque el loop solo
    recorría mapping['b'] (T-125292: los registros de "Casa Central" nunca se
    tocaban acá y terminaban con el company_id que les hubiera dejado el modo
    COMPANY MERGE previo, generando cruces entre empresas).

    Camino legacy (mapping sin 'store_mapping', param guardado por una
    versión previa de este script): se conserva el matching por nombre para
    no romper una migración ya en curso con ese formato.
    """
    store_mapping = mapping.get("store_mapping") or {}
    if not store_mapping:
        _logger.warning(
            "mapping sin 'store_mapping' (parámetro guardado en formato "
            "viejo) - usando el matching legacy por nombre de company. Los "
            "registros del store raíz no se van a migrar por este camino."
        )

    # Buscar todos los campos que apuntan a res.store
    store_fields = env["ir.model.fields"].search(
        [
            ("relation", "=", "res.store"),
            ("store", "=", True),
            ("state", "=", "base"),
            ("model_id.transient", "=", False),
            ("model_id.abstract", "=", False),
        ]
    )

    # Modelos procesados para no duplicar esfuerzos
    processed_models = set()

    for field in store_fields:
        model_name = field.model
        table = _model_table(env, model_name)
        field_name = field.name

        if model_name in processed_models:
            continue

        # Verificar que el modelo existe
        try:
            Model = env[model_name]
            if not Model._auto:
                continue
        except KeyError:
            if model_name == "res.store":
                # Esperado en STORE TO BRANCH: multi_store no existe en 19
                # a proposito (los stores se convierten en branches), asi que
                # su modelo nunca va a estar en el env destino. INFO, no
                # WARNING: en runbot pinta el build y en un cliente real
                # pasaria exactamente igual.
                _logger.info(
                    f"Model {model_name} not found, skipping (expected: store -> branch)"
                )
            else:
                _logger.warning(f"Model {model_name} not found, skipping")
            continue

        # Verificar si el modelo tiene company_id
        if "company_id" not in Model._fields:
            _logger.info(f"Model {model_name} has {field_name} but no company_id field")
            continue

        if field.ttype == "many2many":
            # Para many2many, esto es más complejo
            # Por ahora lo saltamos ya que store_id suele ser many2one
            _logger.info(
                f"  Skipping many2many field {field_name} (not commonly used for stores)"
            )
            processed_models.add(model_name)
            continue

        # Verificar si el campo es related o computed
        field_obj = Model._fields.get(field_name)
        if field_obj and field_obj.related:
            _logger.info(f"  Skipping related field {field_name}, will be recomputed")
            processed_models.add(model_name)
            continue

        if store_mapping:
            # Camino nuevo: un UPDATE por store (no por branch), matcheando
            # por id contra el propio field_name en vez de por nombre de
            # company. Cubre el store raíz igual que a cualquier branch.
            for store_id_bu, dest_company_id in store_mapping.items():
                dest_company = env["res.company"].browse(dest_company_id)

                if model_name == "account.journal":
                    _resolve_journal_code_collisions(
                        cr, dest_company.id, store_id_bu=store_id_bu
                    )
                    env.cr.commit()

                query = f"""
                    UPDATE {table}
                    SET company_id = %s
                    WHERE {field_name} = %s
                    AND (company_id IS NULL OR company_id != %s)
                """
                cr.execute(query, (dest_company.id, store_id_bu, dest_company.id))

                if cr.rowcount > 0:
                    _logger.info(
                        f"  Updated {cr.rowcount} records ({model_name}.{field_name}) "
                        f"for store {store_id_bu} -> company {dest_company.name}"
                    )
        else:
            # Camino legacy: solo cubre las branches en mapping['b'], matchea
            # por nombre (company.name == store.name). No toca el store raíz.
            for company_id in mapping["b"]:
                company = env["res.company"].browse(company_id)

                if model_name == "account.journal":
                    _resolve_journal_code_collisions(
                        cr, company.id, store_name=company.name
                    )
                    env.cr.commit()

                query = f"""
                    UPDATE {table}
                    SET company_id = %s
                    WHERE store_id in ( SELECT id FROM res_store_bu WHERE name ilike %s)
                    AND (company_id IS NULL OR company_id != %s)
                """
                cr.execute(query, (company.id, company.name, company.id))

                if cr.rowcount > 0:
                    _logger.info(
                        f"  Updated {cr.rowcount} records for store {company.name} -> company {company.name}"
                    )

        processed_models.add(model_name)

    # Invalidar y recomputar campos related que dependen de store_id
    _logger.info("Invalidating and recomputing related store fields")

    # Modelos comunes con campos related de store
    models_to_recompute = [
        "sale.order",  # store_id related to warehouse_id.store_id
        "purchase.order",  # store_id related to picking_type_id.store_id
        "account.move",  # store_id related to journal_id.store_id
        "account.payment",  # store_id related to journal_id.store_id
    ]

    for model_name in models_to_recompute:
        if model_name not in env:
            continue

        Model = env[model_name]
        if "store_id" in Model._fields:
            _logger.info(f"  Recomputing store_id for {model_name}")
            records = Model.search([])
            if records:
                records.invalidate_recordset(["store_id"])
                # No forzamos el compute aquí, se hará cuando se acceda


def migrate_warehouse_stock_to_company(cr, env):
    """
    Alinea ubicaciones, stock y movimientos de cada stock.warehouse con la
    company de ese warehouse.

    migrate_store_fields_to_company solo mueve los modelos que tienen un
    campo store_id PROPIO (no related) apuntando a res.store. stock.warehouse
    es de los pocos que lo tiene (ver stock_multi_store), así que termina con
    el company_id correcto. Pero sus stock.location (view_location_id y todo
    el subárbol: lot_stock_id, wh_input/output/qc/pack_stock_loc_id, ...),
    los stock.quant que viven ahí y los stock.move / stock.move.line /
    stock.picking que los referencian NO tienen store_id propio (stock.picking
    y stock.picking.type solo lo tienen related, y ese paso salta los related
    a propósito porque "se recomputan solos" - pero company_id no depende de
    store_id, no se recomputa). Nunca los toca migrate_store_fields_to_company
    y quedan con el company_id que traían de antes (la parent), aunque el
    warehouse ya haya migrado a su branch.
    T-125292: "AD Interiores casa central" termina con el almacén en su
    branch pero todo el stock y los movimientos en la compañía padre, lo que
    rompe cualquier pedido de venta por incompatibilidad de compañía.

    Lo mismo vale para lo que cuelga del warehouse por warehouse_id: sus
    stock.rule, los stock.picking.type sin store_id (los archivados) con sus
    ir.sequence, y los stock.warehouse.orderpoint. Una regla en la parent crea movimientos en la
    parent hacia ubicaciones de la branch, y Odoo rechaza el cruce al
    confirmar el pedido o validar la entrega. Las reglas sin company quedan
    como están (son compartidas). Una regla y su ruta tienen que tener la
    misma company, así que también se mueven las rutas que son solo de este
    warehouse, con sus reglas sin warehouse; una regla cuya ruta queda en otra
    company (la comparten varios warehouses) no se mueve y se avisa en el log.
    Las stock.putaway.rule siguen a su ubicación de entrada. Una ir.sequence
    se mueve solo si todos los tipos de operación que la usan quedaron en la
    misma company; si no, se avisa en el log.
    """
    if "stock.warehouse" not in env:
        return
    Warehouse = env["stock.warehouse"].with_context(active_test=False)
    Location = env["stock.location"].with_context(active_test=False)

    for warehouse in Warehouse.search([]):
        company = warehouse.company_id
        view_location = warehouse.view_location_id
        if not company or not view_location:
            continue

        location_ids = Location.search([("id", "child_of", view_location.id)]).ids
        if not location_ids:
            continue

        cr.execute(
            """
            UPDATE stock_location
               SET company_id = %s
             WHERE id = ANY(%s)
               AND company_id IS DISTINCT FROM %s
            """,
            (company.id, location_ids, company.id),
        )
        moved_locations = cr.rowcount

        cr.execute(
            """
            UPDATE stock_quant
               SET company_id = %s
             WHERE location_id = ANY(%s)
               AND company_id IS DISTINCT FROM %s
            """,
            (company.id, location_ids, company.id),
        )
        moved_quants = cr.rowcount

        cr.execute(
            """
            UPDATE stock_move
               SET company_id = %s
             WHERE (location_id = ANY(%s) OR location_dest_id = ANY(%s))
               AND company_id IS DISTINCT FROM %s
            """,
            (company.id, location_ids, location_ids, company.id),
        )
        moved_moves = cr.rowcount

        moved_move_lines = 0
        if util.column_exists(cr, "stock_move_line", "company_id"):
            cr.execute(
                """
                UPDATE stock_move_line
                   SET company_id = %s
                 WHERE (location_id = ANY(%s) OR location_dest_id = ANY(%s))
                   AND company_id IS DISTINCT FROM %s
                """,
                (company.id, location_ids, location_ids, company.id),
            )
            moved_move_lines = cr.rowcount

        cr.execute(
            """
            UPDATE stock_picking
               SET company_id = %s
             WHERE picking_type_id IN (
                       SELECT id FROM stock_picking_type WHERE warehouse_id = %s
                   )
               AND company_id IS DISTINCT FROM %s
            """,
            (company.id, warehouse.id, company.id),
        )
        moved_pickings = cr.rowcount

        cr.execute(
            """
            UPDATE stock_picking_type
               SET company_id = %s
             WHERE warehouse_id = %s
               AND company_id IS DISTINCT FROM %s
            """,
            (company.id, warehouse.id, company.id),
        )
        moved_picking_types = cr.rowcount

        moved_putaway_rules = 0
        if util.table_exists(cr, "stock_putaway_rule"):
            cr.execute(
                """
                UPDATE stock_putaway_rule
                   SET company_id = %s
                 WHERE location_in_id = ANY(%s)
                   AND company_id != %s
                """,
                (company.id, location_ids, company.id),
            )
            moved_putaway_rules = cr.rowcount

        # A rule and its route must share the company: move the routes that only
        # serve this warehouse, then the rules whose route allows it. An archived
        # route (the warehouse cross-dock) has no warehouses, only its rules.
        cr.execute(
            """
            UPDATE stock_route r
               SET company_id = %(company)s
             WHERE r.company_id IS NOT NULL
               AND r.company_id != %(company)s
               AND (EXISTS (
                        SELECT 1 FROM stock_route_warehouse rw
                         WHERE rw.route_id = r.id AND rw.warehouse_id = %(warehouse)s
                    )
                    OR EXISTS (
                        SELECT 1 FROM stock_rule sr
                         WHERE sr.route_id = r.id AND sr.warehouse_id = %(warehouse)s
                    ))
               AND NOT EXISTS (
                       SELECT 1 FROM stock_route_warehouse rw
                        WHERE rw.route_id = r.id AND rw.warehouse_id != %(warehouse)s
                   )
               AND NOT EXISTS (
                       SELECT 1 FROM stock_rule sr
                        WHERE sr.route_id = r.id
                          AND sr.warehouse_id IS NOT NULL
                          AND sr.warehouse_id != %(warehouse)s
                   )
         RETURNING r.id
            """,
            {"company": company.id, "warehouse": warehouse.id},
        )
        moved_route_ids = [row[0] for row in cr.fetchall()]
        moved_routes = len(moved_route_ids)

        # Rules without a warehouse follow their route when the route moved.
        cr.execute(
            """
            UPDATE stock_rule sr
               SET company_id = %(company)s
             WHERE (sr.warehouse_id = %(warehouse)s
                    OR (sr.warehouse_id IS NULL AND sr.route_id = ANY(%(routes)s)))
               AND sr.company_id IS NOT NULL
               AND sr.company_id != %(company)s
               AND NOT EXISTS (
                       SELECT 1 FROM stock_route r
                        WHERE r.id = sr.route_id
                          AND r.company_id IS NOT NULL
                          AND r.company_id != %(company)s
                   )
            """,
            {"company": company.id, "warehouse": warehouse.id, "routes": moved_route_ids},
        )
        moved_rules = cr.rowcount

        cr.execute(
            """
            SELECT sr.id
              FROM stock_rule sr
             WHERE sr.warehouse_id = %s
               AND sr.company_id IS NOT NULL
               AND sr.company_id != %s
            """,
            (warehouse.id, company.id),
        )
        kept_rule_ids = [row[0] for row in cr.fetchall()]
        if kept_rule_ids:
            env.invalidate_all()
            kept_rules = env["stock.rule"].with_context(active_test=False).browse(kept_rule_ids)
            details = []
            for rule in kept_rules:
                route = rule.route_id.with_context(active_test=False)
                details.append(
                    "rule %s '%s' (company %s, active %s) on route %s '%s' "
                    "(company %s, active %s, warehouses %s, rule warehouses %s)"
                    % (
                        rule.id,
                        rule.name,
                        rule.company_id.id,
                        rule.active,
                        route.id,
                        route.name,
                        route.company_id.id,
                        route.active,
                        route.warehouse_ids.ids,
                        route.rule_ids.warehouse_id.ids,
                    )
                )
            _logger.warning(
                "Warehouse '%s' (ID: %s): rules stay in another company because "
                "their route also serves other warehouses; review them by hand: %s",
                warehouse.name,
                warehouse.id,
                "; ".join(details),
            )

        moved_orderpoints = 0
        if util.table_exists(cr, "stock_warehouse_orderpoint"):
            cr.execute(
                """
                UPDATE stock_warehouse_orderpoint
                   SET company_id = %s
                 WHERE warehouse_id = %s
                   AND company_id IS DISTINCT FROM %s
                """,
                (company.id, warehouse.id, company.id),
            )
            moved_orderpoints = cr.rowcount

        if (
            moved_locations
            or moved_quants
            or moved_moves
            or moved_move_lines
            or moved_pickings
            or moved_picking_types
            or moved_putaway_rules
            or moved_routes
            or moved_rules
            or moved_orderpoints
        ):
            _logger.info(
                "Warehouse '%s' (ID: %s) -> company '%s' (ID: %s): "
                "%s locations, %s quants, %s moves, %s move lines, %s pickings, "
                "%s picking types, %s putaway rules, %s routes, %s rules, %s orderpoints realigned",
                warehouse.name,
                warehouse.id,
                company.name,
                company.id,
                moved_locations,
                moved_quants,
                moved_moves,
                moved_move_lines,
                moved_pickings,
                moved_picking_types,
                moved_putaway_rules,
                moved_routes,
                moved_rules,
                moved_orderpoints,
            )

    # The picking type rejects a sequence of another company, its parent
    # included. Runs once, after every warehouse moved its picking types, so a
    # shared sequence moves only when all its picking types ended up together.
    cr.execute(
        """
        WITH target AS (
            SELECT pt.sequence_id, MIN(pt.company_id) AS company_id
              FROM stock_picking_type pt
             WHERE pt.sequence_id IS NOT NULL
             GROUP BY pt.sequence_id
            HAVING COUNT(DISTINCT pt.company_id) = 1
        )
        UPDATE ir_sequence s
           SET company_id = t.company_id
          FROM target t
         WHERE s.id = t.sequence_id
           AND s.company_id IS NOT NULL
           AND s.company_id != t.company_id
        """
    )
    if cr.rowcount:
        _logger.info("%s picking type sequences realigned with their company", cr.rowcount)

    cr.execute(
        """
        SELECT pt.sequence_id
          FROM stock_picking_type pt
          JOIN ir_sequence s ON s.id = pt.sequence_id
         WHERE s.company_id IS NOT NULL
         GROUP BY pt.sequence_id
        HAVING COUNT(DISTINCT pt.company_id) > 1
        """
    )
    shared_sequence_ids = [row[0] for row in cr.fetchall()]
    if shared_sequence_ids:
        _logger.warning(
            "Sequences %s are shared by picking types of different companies; "
            "review them by hand",
            shared_sequence_ids,
        )


def migrate_store_to_branch(cr, env):
    """
    Función principal para migrar de multi-store a multi-company branches.

    Esta migración es para casos donde:
    - Se tenía 1 compañía con múltiples stores (res.store)
    - Se quiere migrar a múltiples companies en jerarquía (branches)

    Pasos:
    1. Mapear stores a companies (crear si es necesario)
    2. Establecer jerarquía de companies
    3. Migrar campos store_id a company_id
    3.b Alinear ubicaciones, stock y movimientos de cada warehouse con su
        company (no tienen store_id propio, ver migrate_warehouse_stock_to_company)
    4. Fusionar configuración contable (impuestos, cuentas) en parent
    5. Mantener apuntes contables en sus branches
    """
    mapping = safe_eval(
        env["ir.config_parameter"]
        .sudo()
        .get_param("migration_19_end_store_to_branch", "{}")
    )

    # migrate() llama a esta función directo con el mapping ya guardado en el
    # parámetro (no pasa por get_store_to_company_mapping cuando el parámetro
    # ya existe), así que el chequeo de staleness también tiene que vivir acá
    # — es el punto real donde explotaba T-126384 (MissingError en
    # Company.browse(<id inexistente>).parent_id).
    if _store_mapping_is_stale(env, mapping):
        _logger.warning(
            "migration_19_end_store_to_branch %s references companies that "
            "no longer exist - rebuilding before migrating (T-126384).",
            mapping,
        )
        mapping = get_store_to_company_mapping(env)
        if not mapping:
            _logger.warning(
                "Could not rebuild the store-to-branch mapping (no res_store_bu "
                "data found); skipping STORE TO BRANCH migration."
            )
            return False

    parent_company_id = mapping["a"]
    branch_company_ids = mapping["b"]

    Company = env["res.company"]
    parent_company = Company.browse(parent_company_id)

    _logger.info("Parent company: %s (ID: %s)", parent_company.name, parent_company_id)
    _logger.info("Branch companies: %s", branch_company_ids)

    for store_id in branch_company_ids:
        store_id = Company.browse(store_id)

        # Establecer parent_id si todavía no está seteado. Las branches
        # recién creadas por get_store_to_company_mapping ya lo traen (ver
        # el _write ahí); esto cubre las matcheadas por nombre a una company
        # ya existente, que get_store_to_company_mapping no toca.
        #
        # Antes este chequeo era `and company.id != store_id.company_id` -
        # res.company no tiene campo company_id, así que esa comparación
        # rompía con AttributeError cada vez que se llegaba a evaluarla (le
        # pasó a romymuebles/T-126384 apenas se destrabó el mapping stale).
        if not store_id.parent_id:
            store_id._write({"parent_id": parent_company_id})

    # _write() no reconstruye parent_path, y root_id / parent_ids se computan
    # desde ahi: sin esto la branch se sigue viendo como su propia raiz y todo
    # domain 'child_of' / 'parent_of' sobre res.company lee mal el arbol por el
    # resto de la corrida. Le pego a la company entera porque _parent_store_update
    # reconstruye el subarbol completo.
    # invalidate_all() ANTES: _parent_store_update() agrupa por el parent_id que
    # tiene en cache, y _write() lo dejo stale, con lo cual sin esto agrupa por el
    # padre viejo y no hace nada.
    env.invalidate_all()
    Company.browse(branch_company_ids)._parent_store_update()
    env.invalidate_all()

    # 2.a Stores are branches of the same legal entity as the parent company,
    # so every branch has to carry the parent's VAT and address. Sin el pais no
    # corre la localizacion en la branch (ver sync_branch_address_with_parent).
    # Cada paso commitea con su marca, como en la fusión de compañías
    step = "store:%s:" % parent_company_id
    if step_pending(env, step + "2.a"):
        sync_branch_vat_with_parent(cr, parent_company_id, branch_company_ids)
        # Before the address sync: its flush_all() recomputes legal_entity_root_id
        # with the VAT just set, and that runs _check_legal_entity_delegated_fields
        # (account_ux) against these fields. The whole subtree, for nested stores.
        sync_branch_accounting_policy_with_parent(
            cr,
            env,
            parent_company_id,
            Company.search(
                [("id", "child_of", parent_company_id), ("id", "!=", parent_company_id)]
            ).ids,
        )
        sync_branch_address_with_parent(cr, env, parent_company_id, branch_company_ids)
        create_branch_receiptbooks(env, branch_company_ids)
        step_done(env, step + "2.a")

    # 2.b Defensa para builds re-corridos / companies reutilizadas: si quedó
    # algún payment.provider de una branch apuntando a una website de otra
    # company, lo limpiamos antes de tocar nada por ORM (website tiene check
    # de company EXACTO y haría saltar _check_company más adelante).
    if step_pending(env, step + "2.b"):
        cleanup_branch_provider_websites(env, branch_company_ids)
        step_done(env, step + "2.b")

    # 3. Migrar campos store_id a company_id. Commitea adentro, antes de mover
    # los diarios de cada store: si corta, el paso se repite entero, y tanto
    # los UPDATE como la resolución de códigos de diario se pueden repetir.
    if step_pending(env, step + "3"):
        _logger.info("Migrating store_id fields to company_id")
        migrate_store_fields_to_company(cr, env, mapping)
        step_done(env, step + "3")

    # 3.b Alinear ubicaciones, stock y movimientos de cada warehouse con su
    # company: no tienen store_id propio, así que el paso anterior no los toca.
    if step_pending(env, step + "3.b"):
        _logger.info("Aligning warehouse locations, stock and moves with their company")
        migrate_warehouse_stock_to_company(cr, env)
        step_done(env, step + "3.b")

    # 4. Recalcular parent_path para todas las companies
    _logger.info("Recalculating company parent_path")
    Company._parent_store_compute()
    cr.commit()

    # 5. Fusionar/mover configuración contable a la parent company
    # Para stores, queremos que los impuestos, cuentas, etc. queden en la parent
    _logger.info(
        "Processing accounting configuration (taxes, accounts, fiscal positions)"
    )

    # Procesar MERGE_OR_MOVE para cada branch
    for branch_company_id in branch_company_ids:
        if not step_pending(env, step + "5:%s" % branch_company_id):
            continue
        branch_company = Company.browse(branch_company_id)
        _logger.info(
            f"Processing configuration from branch '{branch_company.name}' to parent"
        )

        # Fusionar impuestos, posiciones fiscales, etc.
        merge_models = [m for m, s in MODEL_STRATEGY.items() if s == "MERGE_OR_MOVE"]

        for model_name in merge_models:
            try:
                handle_merge_or_move(
                    env, model_name, parent_company_id, branch_company.id
                )
            except Exception as e:
                _logger.warning(
                    f"Could not merge {model_name} from {branch_company.name}: {e}"
                )

        # Con los impuestos ya fusionados y archivados, redirigir lo que los
        # documentos vivos y los productos todavía les apuntan.
        replace_inactive_document_taxes(env, parent_company_id, branch_company.id)
        step_done(env, step + "5:%s" % branch_company_id)

    # 6. Archivar cuentas de las branches (opcional, dependiendo de la estrategia)
    # Por ahora no archivamos, las dejamos activas en sus branches

    # 6.b Limpiar diarios de tax returns que el alta de la company haya creado
    # por branch: el cierre fiscal vive solo en el root.
    if step_pending(env, step + "6.b"):
        cleanup_branch_tax_return_journals(env, parent_company_id, branch_company_ids)
        step_done(env, step + "6.b")

    # 7. Dar acceso a los usuarios a las branches que antes tenían vía store_ids
    if step_pending(env, step + "7"):
        _logger.info("Migrating user company access from store_ids to branch companies")
        migrate_store_user_access_to_company(cr, env, mapping)
        step_done(env, step + "7")

    # 8. Alinear sale.order.type con la nueva jerarquía: el order type se
    # comparte desde la parent pero factura con el diario de la sucursal. El que
    # tiene el almacén de una sucursal pasa a esa sucursal.
    if step_pending(env, step + "8"):
        _logger.info("Aligning sale.order.type company references")
        align_order_type_invoice_company(cr)
        move_order_types_to_warehouse_company(cr)
        clean_order_type_inconsistent_refs(cr)
        step_done(env, step + "8")

    # 9. La branch no hereda las properties contables del parent (ir.default no
    # sube por la jerarquía), así que sin esto no resuelve la cuenta a cobrar.
    if step_pending(env, step + "9"):
        _logger.info("Copying parent account defaults to branch companies")
        copy_parent_account_defaults_to_branches(env, parent_company_id, branch_company_ids)
        step_done(env, step + "9")

    return parent_company.id


def cleanup_branch_provider_websites(env, branch_company_ids):
    """Limpia website_id en payment.provider de las branches cuando la website
    pertenece a otra company.

    El override de res.company.create (addon payment) duplica los providers del
    usuario actual en cada company nueva, y el copy() de website_payment copia el
    website_id del provider del ancestro. Como website._check_company_domain es
    EXACTO (no parent_of), un provider de la branch apuntando a la web del parent
    rompe _check_company. El alta nueva ya se evita creando la company sin
    parent_id; esto cubre companies preexistentes / re-runs. Se hace por SQL para
    no disparar _check_company durante la limpieza.
    """
    if not branch_company_ids:
        return

    # Si website no está instalado no existe ni la tabla website ni la columna
    # payment_provider.website_id (la aporta website_payment), así que no hay
    # nada que limpiar.
    if not util.module_installed(env.cr, "website"):
        return

    env.cr.execute(
        """
        UPDATE payment_provider AS pp
           SET website_id = NULL
          FROM website AS w
         WHERE pp.website_id = w.id
           AND pp.company_id = ANY(%s)
           AND w.company_id != pp.company_id
        """,
        (list(branch_company_ids),),
    )
    if env.cr.rowcount:
        _logger.info(
            "Limpiados %s payment.provider de branches con website cross-company",
            env.cr.rowcount,
        )
        env["payment.provider"].invalidate_model(["website_id"])


def cleanup_branch_tax_return_journals(env, parent_company_id, branch_company_ids):
    """Deja el diario de tax returns únicamente en el root.

    Al crear cada branch como company, el override de res.company.create + la
    cadena de generación de returns puede disparar _get_tax_closing_journal()
    sobre la branch (account_reports/models/res_company.py). Ese método SIEMPRE
    escribe company.account_tax_return_journal_id y, si no encuentra un diario
    TAX accesible en el momento, recarga el chart template con with_company(self)
    y crea un 'tax_returns' propio de la branch.

    Esta función revierte eso: vacía el campo en las branches y borra los diarios
    TAX que hayan quedado con company_id = branch (solo si no tienen asientos).
    """
    Company = env["res.company"]
    Move = env["account.move"]

    for branch_id in branch_company_ids:
        branch = Company.browse(branch_id)

        # 1) Resolver el diario que quedó asignado a la branch. Leemos el campo
        # directamente (es lo que devuelve _get_tax_closing_journal cuando ya
        # está resuelto); NO llamamos al método para no re-crearlo si está vacío.
        journal = branch.sudo().account_tax_return_journal_id
        if not journal:
            continue

        # Solo nos interesa si el diario es PROPIO de la branch; si apunta al del
        # root (u otro ancestro) lo dejamos como está, solo vaciamos el campo.
        own_journal = journal if journal.company_id.id == branch.id else False

        # 2) Vaciar el campo en la branch — el cierre se hace en el root.
        branch.sudo().account_tax_return_journal_id = False

        # 3) Borrar el diario propio de la branch (solo si no tiene asientos).
        if own_journal:
            move_count = Move.sudo().search_count([("journal_id", "=", own_journal.id)])
            if move_count:
                _logger.warning(
                    "Branch '%s' (ID: %s): el diario tax returns '%s' (ID: %s) "
                    "tiene %s asientos; no se borra. Revisar manualmente.",
                    branch.name,
                    branch.id,
                    own_journal.code,
                    own_journal.id,
                    move_count,
                )
            else:
                _logger.info(
                    "Branch '%s' (ID: %s): borrando diario tax returns '%s' (ID: %s)",
                    branch.name,
                    branch.id,
                    own_journal.code,
                    own_journal.id,
                )
                own_journal.sudo().unlink()


def migrate_store_user_access_to_company(cr, env, mapping):
    """
    Asigna a cada usuario acceso (company_ids) a las branches que antes
    tenía disponibles mediante el campo store_ids.

    Lee la tabla res_store_user_rel_bu creada por el pre-migration script,
    obtiene el store_mapping del mapping reconstruido en runtime y agrega
    las companies correspondientes al campo company_ids de cada usuario.
    """

    if not table_exists(cr, "res_store_bu"):
        _logger.warning(
            "Backup table res_store_bu not found. "
            "Skipping user access migration because store mapping cannot be rebuilt."
        )
        return

    cr.execute(
        """
        SELECT
            rsu.user_id as user_id,
            rc.id as company_id
        FROM res_store_users_rel_bu rsu
        JOIN res_store_bu rs
            ON rs.id = rsu.cid
        JOIN res_company rc
            ON rs.name = rc.name;
        """
    )
    user_company_rows = cr.fetchall()  # [(user_id, company_id), ...]
    if not user_company_rows:
        _logger.info("No stores found in backup, skipping user access migration")
        return

    # Agrupar company_ids por usuario a partir de la query (user_id, company_id)
    user_to_new_companies = {}
    for user_id, company_id in user_company_rows:
        if not user_id or not company_id:
            continue
        user_to_new_companies.setdefault(int(user_id), set()).add(int(company_id))

    Users = env["res.users"]
    migrated = 0
    for user_id, company_ids_to_add in user_to_new_companies.items():
        user = Users.browse(user_id).exists()
        if not user:
            _logger.warning("User ID %s not found, skipping", user_id)
            continue

        current_company_ids = set(user.company_ids.ids)
        new_company_ids = company_ids_to_add - current_company_ids

        if new_company_ids:
            _logger.info(
                "Granting user '%s' (ID: %s) access to companies: %s",
                user.name,
                user_id,
                list(new_company_ids),
            )
            user.write({"company_ids": [(4, cid) for cid in new_company_ids]})
            migrated += 1
        else:
            _logger.info(
                "User '%s' already has access to all their stores' companies, skipping",
                user.name,
            )

    _logger.info(
        "User access migration complete: %s users updated out of %s",
        migrated,
        len(user_to_new_companies),
    )


# ============================================================================
# ORIGINAL COMPANY MERGE MIGRATION FUNCTIONS
# ============================================================================


def release_duplicated_employee_users(cr, id_a):
    """Frees the user link of the employee files that do not keep it.

    hr.employee has a unique (user_id, company_id): the same person with an
    employee in the parent and a copy in the branch -- the workaround so a
    branch user could see their own HR -- breaks the UPDATE that moves the
    employees to the parent. One file per user keeps the link, and which one
    cannot be left to the planner: the active file of the parent wins, then any
    other active file, and the oldest id breaks the tie. So the file that keeps
    the user is never one that this same function frees.

    user_id is a stored related of resource_id.user_id in 19.0, so the resource
    is freed with it: left behind, the user keeps a second resource in the
    parent and any ORM write on it gives the file its user back.

    Returns (freed, keeper, keeper is the active file of the parent) per file,
    for the archiving that follows.
    """
    cr.execute(
        """
        WITH tree AS (
            SELECT emp.id,
                   emp.user_id,
                   COALESCE(emp.active, true) AS active,
                   emp.company_id = %(parent)s AS in_parent
              FROM hr_employee emp
             WHERE emp.user_id IS NOT NULL
               AND (
                     emp.company_id = %(parent)s
                     OR emp.company_id IN (
                            SELECT id FROM res_company WHERE parent_id = %(parent)s
                     )
                   )
        ), ranked AS (
            SELECT id,
                   user_id,
                   first_value(id) OVER w AS keeper_id,
                   first_value(active AND in_parent) OVER w AS keeper_is_active_parent
              FROM tree
            WINDOW w AS (
                PARTITION BY user_id ORDER BY active DESC, in_parent DESC, id
            )
        )
        SELECT id, keeper_id, keeper_is_active_parent, user_id
          FROM ranked
         WHERE id != keeper_id
         ORDER BY id
        """,
        {"parent": id_a},
    )
    rows = cr.fetchall()
    if not rows:
        return []

    freed_ids = [employee_id for employee_id, _keeper, _parent, _user in rows]
    cr.execute(
        "UPDATE hr_employee SET user_id = NULL WHERE id = ANY(%s)", (freed_ids,)
    )
    cr.execute(
        """
        UPDATE resource_resource res
           SET user_id = NULL
          FROM hr_employee emp
         WHERE emp.resource_id = res.id
           AND emp.id = ANY(%s)
           AND res.user_id IS NOT NULL
        """,
        (freed_ids,),
    )
    for employee_id, keeper_id, _parent_keeper, user_id in rows:
        _logger.warning(
            "COLISIÓN hr.employee: el empleado %s sube a la matriz sin user_id=%s, "
            "que queda en el empleado %s",
            employee_id,
            user_id,
            keeper_id,
        )
    return [
        (employee_id, keeper_id, parent_keeper)
        for employee_id, keeper_id, parent_keeper, _user in rows
    ]


# Una ficha con historia en alguna de estas tablas no se archiva: fusionar
# historia de RRHH es una decisión del consultor, no del script.
EMPLOYEE_HISTORY_TABLES = (
    ("hr_leave", None),
    ("hr_leave_allocation", None),
    ("hr_attendance", None),
    ("hr_expense", None),
    ("account_analytic_line", None),
    ("hr_payslip", None),
    ("hr_version", "contract_date_start IS NOT NULL"),
)

# Lo que apunta a una ficha de empleado como responsable: queda colgado si la
# ficha se archiva, así que pasa a la de la matriz antes del archivado.
EMPLOYEE_MANAGER_REFERENCES = (
    ("hr_employee", "parent_id"),
    ("hr_employee", "coach_id"),
    ("hr_department", "manager_id"),
)


def employees_with_own_history(cr, employee_ids):
    """Ids, among the given ones, whose file carries HR history of its own.

    Each table is optional: it only exists when its module is installed, and
    hr_version is the 19.0 home of the contract, where every employee has a row
    and only a started contract counts.
    """
    with_history = set()
    for table, extra in EMPLOYEE_HISTORY_TABLES:
        if not table_exists(cr, table) or not column_exists(cr, table, "employee_id"):
            continue
        where = "employee_id = ANY(%s)"
        if extra:
            if not column_exists(cr, table, extra.split()[0]):
                continue
            where += " AND " + extra
        cr.execute(
            f"SELECT DISTINCT employee_id FROM {table} WHERE {where}",
            (list(employee_ids),),
        )
        with_history.update(row[0] for row in cr.fetchall())
    return with_history


def archive_duplicated_employee_files(cr, duplicated):
    """Archives the branch copy that just lost its user.

    HR goes up to the parent and the file people work with is the one already
    there, so the copy left behind is archived instead of staying as a second
    active file for the same person. Whoever it was manager or coach of, and
    the departments it led, are pointed at the parent file first: an archived
    employee as a manager leaves the hierarchy hanging. active is a stored
    related of resource_id.active in 19.0, so the resource is archived with it.

    Two cases are NOT archived and go to the log, for the consultant to pick
    up: the copy with history of its own -- merging HR history is their call --
    and the person whose file in the parent is archived, where the file that
    keeps the user is a branch one and archiving would leave them with no
    active file at all.
    """
    if not duplicated:
        return

    with_history = employees_with_own_history(
        cr, [employee_id for employee_id, _keeper, _parent in duplicated]
    )
    for employee_id, keeper_id, keeper_is_active_parent in duplicated:
        if not keeper_is_active_parent:
            _logger.warning(
                "hr.employee %s se queda con el usuario y la ficha %s lo pierde: "
                "la ficha de la matriz no está activa, así que no se archiva "
                "ninguna; el consultor define con cuál se queda la persona",
                keeper_id,
                employee_id,
            )
            continue
        if employee_id in with_history:
            _logger.warning(
                "hr.employee %s tiene historia propia (ausencias, asignaciones, "
                "asistencias, gastos, partes de horas, sueldos o contrato): sube a "
                "la matriz sin archivar; el consultor define cómo se unifica con la "
                "ficha %s",
                employee_id,
                keeper_id,
            )
            continue

        for table, column in EMPLOYEE_MANAGER_REFERENCES:
            if not table_exists(cr, table) or not column_exists(cr, table, column):
                continue
            cr.execute(
                f"""
                UPDATE {table}
                   SET {column} = %s
                 WHERE {column} = %s
                   AND id != %s
                """,
                (keeper_id, employee_id, keeper_id),
            )
            if cr.rowcount:
                _logger.info(
                    "Reapuntados %s %s.%s de la ficha %s a la ficha %s",
                    cr.rowcount,
                    table,
                    column,
                    employee_id,
                    keeper_id,
                )

        cr.execute(
            "UPDATE hr_employee SET active = false WHERE id = %s AND active",
            (employee_id,),
        )
        archived = cr.rowcount
        cr.execute(
            """
            UPDATE resource_resource res
               SET active = false
              FROM hr_employee emp
             WHERE emp.resource_id = res.id
               AND emp.id = %s
               AND res.active
            """,
            (employee_id,),
        )
        if archived:
            _logger.info(
                "Archivada la copia hr.employee %s; queda activa la ficha %s "
                "de la matriz",
                employee_id,
                keeper_id,
            )


def preprocess_unique_move_conflicts(cr, model_name, id_a, id_b):
    """Resuelve colisiones conocidas antes de mover registros de compañía."""
    if model_name == "hr.employee":
        archive_duplicated_employee_files(
            cr, release_duplicated_employee_users(cr, id_a)
        )
    queries = UNIQUE_MOVE_PREPROCESSORS.get(model_name, ())
    for query in queries:
        _logger.info("Preprocesando colisiones UNIQUE para %s", model_name)
        # Contar cuántos placeholders %s tiene la query
        param_count = query.count("%s")
        # Pasar los parámetros correctos según la cantidad
        if param_count == 2:
            cr.execute(query, (id_b, id_a))
        elif param_count == 3:
            cr.execute(query, (id_b, id_a, id_a))
        else:
            _logger.warning(
                f"Query con {param_count} parámetros no soportada para {model_name}"
            )


def migrate_standard_fields(cr, env, id_a, id_b):
    """Movimiento de campos Many2one/Many2many de compañía"""
    # Igual que en handle_merge_or_move: excluimos campos custom / Studio
    # (state='manual'). No movemos relaciones definidas por el cliente y
    # evitamos el UPDATE sin comillas sobre columnas con mayúsculas.
    field_targets = env["ir.model.fields"].search(
        [
            ("relation", "=", "res.company"),
            ("store", "=", True),
            ("state", "=", "base"),
            ("model_id.transient", "=", False),
            ("model_id.abstract", "=", False),
        ]
    )

    # --- sale.order.type / purchase.order.type: invoice_company_id -> sucursal (B) ---
    # Estos order types se comparten en la parent al hacer MOVE_TO_PARENT
    # (company_id -> A), pero la facturación debe seguir emitiéndose en la
    # sucursal. Por eso, ANTES de mover company_id, fijamos invoice_company_id al
    # id de la company B en los registros de la sucursal; y más abajo excluimos
    # invoice_company_id del movimiento genérico a la parent para no pisarlo.
    for order_type_table in ("sale_order_type", "purchase_order_type"):
        if util.column_exists(
            cr, order_type_table, "invoice_company_id"
        ) and util.column_exists(cr, order_type_table, "company_id"):
            cr.execute(
                f"UPDATE {order_type_table} SET invoice_company_id = %s WHERE company_id = %s",
                (id_b, id_b),
            )
            if cr.rowcount:
                _logger.info(
                    "Seteado invoice_company_id=%s (sucursal B) en %s registros de %s",
                    id_b,
                    cr.rowcount,
                    order_type_table,
                )

    align_order_type_invoice_company(cr)

    for field in field_targets:
        model_name = field.model
        table = _model_table(env, model_name)
        if not table:
            _logger.info(f"Model {model_name} not found, skipping")
            continue
        strategy = MODEL_STRATEGY.get(model_name, "CHECK")

        # invoice_company_id de sale.order.type / purchase.order.type NO se mueve
        # a la parent: se fija a la sucursal (B) en el preprocesamiento de arriba.
        if field.name == "invoice_company_id" and model_name in (
            "sale.order.type",
            "purchase.order.type",
        ):
            continue

        # MERGE_OR_MOVE lo manejamos en método separado
        if strategy in ["KEEP", "MERGE_OR_MOVE"]:
            continue

        elif strategy == "KEEP_AND_CHECK":
            check_consistency_keep(env, model_name, id_b)
            continue

        elif strategy == "MOVE_TO_PARENT":
            if field.ttype == "many2one":
                if field.name == "company_id":
                    preprocess_unique_move_conflicts(cr, model_name, id_a, id_b)
                    if model_name in MODELS_WITH_UNIQUE_NAMES:
                        # Renombrar registros de sucursales para evitar colisiones UNIQUE
                        cr.execute(
                            f"""
                            UPDATE {table} SET name = name || '-B'
                             WHERE {field.name} IN (
                                   SELECT id FROM res_company WHERE parent_id = %s
                             )
                            """,
                            [id_a],
                        )
                    # Mover TODOS los registros de cualquier sucursal directa de id_a.
                    # Cubre empresas auxiliares no mapeadas explícitamente porque
                    # en el paso 0 ya se les seteó parent_id = id_a.
                    cr.execute(
                        f"""
                        UPDATE {table} SET {field.name} = %s
                         WHERE {field.name} IN (
                               SELECT id FROM res_company WHERE parent_id = %s
                         )
                        RETURNING id
                        """,
                        (id_a, id_a),
                    )
                    if model_name in FLAG_COMPANY_DEPENDENTS_ON_MOVE:
                        moved_ids = [row[0] for row in cr.fetchall()]
                        if model_name == "hr.employee":
                            clear_past_appraisal_dates(env, moved_ids)
                        flag_remapped_dependents(
                            env, model_name, field.name, moved_ids
                        )
                else:
                    # Otros many2one que apuntan a res.company (no company_id)
                    cr.execute(
                        f"UPDATE {table} SET {field.name} = %s WHERE {field.name} = %s",
                        (id_a, id_b),
                    )
            elif field.ttype == "many2many":
                rel_table = field.relation_table
                cr.execute(
                    f"""
                    UPDATE {rel_table}
                       SET {field.column2} = %s
                     WHERE {field.column2} = %s
                       AND {field.column1} NOT IN (
                            SELECT {field.column1}
                              FROM {rel_table}
                             WHERE {field.column2} = %s
                       )
                    """,
                    (id_a, id_b, id_a),
                )
                cr.execute(
                    f"DELETE FROM {rel_table} WHERE {field.column2} = %s", (id_b,)
                )
        else:
            log_unmapped_model_rows(cr, model_name, table, field, id_b)

    # Los recomputes marcados arriba se escriben ahora: lo que sigue vuelve a ser
    # SQL crudo, que no dispara ningún flush.
    env.flush_all()
    env.invalidate_all()
    clean_order_type_inconsistent_refs(cr)


def move_quotation_documents_to_parent(cr, id_a):
    """Lleva a la parent los encabezados y pies de pagina de las cotizaciones.

    quotation.document (sale_pdf_quote_builder) hace _inherits de ir.attachment, asi
    que su company_id es el del adjunto y no una columna propia: el barrido de
    migrate_standard_fields solo mira campos con relation res.company y store=True,
    y el de ir.attachment es KEEP_AND_CHECK a proposito. Resultado: la plantilla
    sube a la parent (sale.order.template es MOVE_TO_PARENT) y su encabezado o pie
    se queda en la sucursal, donde la cotizacion ya no lo alcanza y se imprime sin
    el.

    Mueve el adjunto de todo quotation.document que haya quedado en una sucursal
    directa de id_a, mismo criterio que usa el barrido para los demas modelos.
    """
    if not table_exists(cr, "quotation_document"):
        return

    cr.execute(
        """
        UPDATE ir_attachment att
           SET company_id = %s
          FROM quotation_document qd
         WHERE qd.ir_attachment_id = att.id
           AND att.company_id IN (SELECT id FROM res_company WHERE parent_id = %s)
        """,
        (id_a, id_a),
    )
    if cr.rowcount:
        _logger.info(
            "Movidos a la company %s los adjuntos de %s quotation.document de sucursales",
            id_a,
            cr.rowcount,
        )


def move_user_defaults_to_parent(cr, id_a):
    """Sube a la parent los predeterminados por usuario de los modelos que se mueven.

    ir.default es KEEP porque sus filas mas comunes son propiedades contables de
    modelos que se quedan donde estan (la cuenta a cobrar de un partner, la
    valoracion de una categoria). Pero cuando el modelo del campo es
    MOVE_TO_PARENT, el registro al que el default aplica se fue a la parent y el
    default se queda en la sucursal, donde ya no lo ve nadie: es el caso de las
    condiciones comerciales predeterminadas de una orden de compra.

    Solo mueve la fila si la parent no tiene ya un default para el mismo campo,
    usuario y condicion, y a lo sumo una por esa terna: _get_model_defaults ordena
    por (user_id, company_id, id) y se queda con la primera, asi que dos filas en la
    misma company resolverian por id y el default de la parent perderia contra el
    que subio de una sucursal.
    """
    move_models = tuple(
        sorted(model for model, strategy in MODEL_STRATEGY.items() if strategy == "MOVE_TO_PARENT")
    )
    cr.execute(
        """
        WITH candidate AS (
            SELECT DISTINCT ON (d.field_id, d.user_id, d.condition) d.id
              FROM ir_default d
              JOIN ir_model_fields f ON f.id = d.field_id
             WHERE f.model IN %(models)s
               AND d.company_id IN (SELECT id FROM res_company WHERE parent_id = %(parent)s)
               AND NOT EXISTS (
                       SELECT 1
                         FROM ir_default p
                        WHERE p.field_id = d.field_id
                          AND p.company_id = %(parent)s
                          AND p.user_id IS NOT DISTINCT FROM d.user_id
                          AND p.condition IS NOT DISTINCT FROM d.condition
                   )
             ORDER BY d.field_id, d.user_id, d.condition, d.id
        )
        UPDATE ir_default
           SET company_id = %(parent)s
         WHERE id IN (SELECT id FROM candidate)
        """,
        {"models": move_models, "parent": id_a},
    )
    if cr.rowcount:
        _logger.info(
            "Movidos a la company %s %s ir.default de sucursales cuyo modelo es MOVE_TO_PARENT",
            id_a,
            cr.rowcount,
        )


def align_order_type_invoice_company(cr):
    """Fija invoice_company_id de sale.order.type y purchase.order.type a la
    company de su diario.

    El order type se comparte desde la parent, pero la factura se emite en la
    company del diario. Si invoice_company_id apunta a otra company, Odoo tira
    _check_company al crear la factura ("Draft Invoice belongs to company X
    while Journal belongs to another company") y la venta no se puede facturar
    (T-126734, romymuebles).

    Vivía inline en migrate_standard_fields, así que solo corría en COMPANY
    MERGE; en STORE TO BRANCH los order types quedaban con el diario de la
    sucursal y invoice_company_id en la parent.

    purchase.order.type pasa lo mismo: purchase_order_type_ux le agrega
    invoice_company_id y lo completa con la company del diario en su migración
    19.0.1.1.0, durante el -u, o sea ANTES de que STORE TO BRANCH mueva el
    diario a la sucursal.
    """
    for order_type_table in ("sale_order_type", "purchase_order_type"):
        if not table_exists(cr, order_type_table):
            continue
        if not (
            util.column_exists(cr, order_type_table, "invoice_company_id")
            and util.column_exists(cr, order_type_table, "journal_id")
        ):
            continue
        cr.execute(
            f"""
            UPDATE {order_type_table} sot
               SET invoice_company_id = aj.company_id
              FROM account_journal aj
             WHERE aj.id = sot.journal_id
               AND sot.journal_id IS NOT NULL
               AND sot.invoice_company_id IS DISTINCT FROM aj.company_id
            """
        )
        _logger.info(
            "Alineado invoice_company_id a la company del diario en %s registros de %s",
            cr.rowcount,
            order_type_table,
        )


def move_order_types_to_warehouse_company(cr):
    """Pasa el sale.order.type a la sucursal de su almacén.

    Una orden de venta solo ofrece los tipos y los almacenes de su propia
    company. Un tipo que queda en la parent con el almacén de una sucursal deja
    la orden en la parent, y ahí el almacén de la sucursal no se puede elegir:
    la mercadería sale de un almacén de la parent. Se mueve solo si lo que el
    tipo referencia sigue valiendo en la sucursal; si no, se queda en la parent,
    clean_order_type_inconsistent_refs le limpia el almacén y se avisa en el log.
    El diario y invoice_company_id no se tocan: la factura sigue saliendo en la
    company del diario.
    """
    if not (
        table_exists(cr, "sale_order_type")
        and util.column_exists(cr, "sale_order_type", "warehouse_id")
    ):
        return

    # Company-checked references that must allow the branch.
    conditions = [
        SQL(
            """
            NOT EXISTS (
                SELECT 1 FROM %(table)s ref
                 WHERE ref.id = sot.%(column)s
                   AND ref.company_id IS NOT NULL
                   AND ref.company_id != sw.company_id
            )
            """,
            table=SQL.identifier(table),
            column=SQL.identifier(column),
        )
        for column, table in (
            ("pricelist_id", "product_pricelist"),
            ("payment_term_id", "account_payment_term"),
            ("team_id", "crm_team"),
            ("fiscal_position_id", "account_fiscal_position"),
            ("picking_type_id", "stock_picking_type"),
            ("sequence_id", "ir_sequence"),
        )
        if util.column_exists(cr, "sale_order_type", column)
        and util.column_exists(cr, table, "company_id")
    ]
    cr.execute(
        """
        SELECT relation_table, column1, column2
          FROM ir_model_fields
         WHERE model = 'sale.order.type' AND name = 'route_ids'
        """
    )
    route_rel = cr.fetchone()
    if route_rel and all(route_rel) and table_exists(cr, route_rel[0]):
        rel_table, type_column, route_column = route_rel
        conditions.append(
            SQL(
                """
                NOT EXISTS (
                    SELECT 1 FROM %(rel)s rel
                      JOIN stock_route r ON r.id = rel.%(route)s
                     WHERE rel.%(type)s = sot.id
                       AND r.company_id IS NOT NULL
                       AND r.company_id != sw.company_id
                )
                """,
                rel=SQL.identifier(rel_table),
                route=SQL.identifier(route_column),
                type=SQL.identifier(type_column),
            )
        )

    cr.execute(
        SQL(
            """
            UPDATE sale_order_type sot
               SET company_id = sw.company_id
              FROM stock_warehouse sw, res_company wc, res_company tc
             WHERE sw.id = sot.warehouse_id
               AND wc.id = sw.company_id
               AND tc.id = sot.company_id
               AND wc.id != tc.id
               AND wc.parent_path LIKE tc.parent_path || '%%'
               AND %s
            RETURNING sot.id
            """,
            SQL(" AND ").join(conditions) if conditions else SQL("TRUE"),
        )
    )
    moved_ids = [row[0] for row in cr.fetchall()]
    _logger.info(
        "Moved %s sale.order.type to the company of their warehouse: %s",
        len(moved_ids),
        moved_ids,
    )

    cr.execute(
        """
        SELECT sot.id, sot.warehouse_id
          FROM sale_order_type sot
          JOIN stock_warehouse sw ON sw.id = sot.warehouse_id
         WHERE sw.company_id != sot.company_id
         ORDER BY sot.id
        """
    )
    kept = cr.fetchall()
    if kept:
        _logger.warning(
            "sale.order.type (id, warehouse) %s stay in their company because a "
            "reference is not valid in the warehouse company; their warehouse is "
            "cleared, review them by hand",
            kept,
        )


def clean_order_type_inconsistent_refs(cr):
    """Limpia journal_id / warehouse_id de los order types que crucen companies.

    - journal_id (sale.order.type y purchase.order.type): solo es problemático
      si su company NO coincide con invoice_company_id. Un diario de la sucursal
      ES consistente cuando align_order_type_invoice_company ya corrió, así que
      se conserva.
    - warehouse_id (solo sale.order.type): company_id del order type queda en la
      parent, pero el almacén puede haber quedado en una sucursal. Ese cruce
      rompe _check_company al crear la OV desde la parent.

    En ambos casos se pone NULL para que Odoo elija el registro por defecto de
    la company activa. Igual que align_order_type_invoice_company, vivía inline
    en migrate_standard_fields y no corría en STORE TO BRANCH.
    """
    for order_type_table in ("sale_order_type", "purchase_order_type"):
        if not (
            table_exists(cr, order_type_table)
            and util.column_exists(cr, order_type_table, "invoice_company_id")
            and util.column_exists(cr, order_type_table, "journal_id")
        ):
            continue
        cr.execute(
            f"""
            UPDATE {order_type_table} sot
               SET journal_id = NULL
             WHERE sot.journal_id IS NOT NULL
               AND sot.invoice_company_id IS NOT NULL
               AND EXISTS (
                   SELECT 1
                     FROM account_journal aj
                    WHERE aj.id = sot.journal_id
                      AND aj.company_id != sot.invoice_company_id
               )
            """
        )
        _logger.info(
            "Limpiado journal_id inconsistente en %s registros de %s",
            cr.rowcount,
            order_type_table,
        )

    if table_exists(cr, "sale_order_type") and util.column_exists(
        cr, "sale_order_type", "warehouse_id"
    ):
        cr.execute(
            """
            UPDATE sale_order_type sot
               SET warehouse_id = NULL
             WHERE sot.warehouse_id IS NOT NULL
               AND EXISTS (
                   SELECT 1
                     FROM stock_warehouse sw
                    WHERE sw.id = sot.warehouse_id
                      AND sw.company_id != sot.company_id
               )
            """
        )
        _logger.info(
            "Limpiado warehouse_id inconsistente en %s sale.order.type", cr.rowcount
        )


# Properties contables que la branch necesita heredar de su parent. Son
# company_dependent y viven en ir.default; ir.default._get_model_defaults filtra
# con "company_id IS NULL OR company_id = %s" -match EXACTO, no sube por la
# jerarquia-, asi que una branch sin fila propia no resuelve nada.
BRANCH_INHERITED_DEFAULTS = (
    ("res.partner", "property_account_receivable_id"),
    ("res.partner", "property_account_payable_id"),
)


def copy_parent_account_defaults_to_branches(
    env, parent_company_id, branch_company_ids
):
    """Copia a cada branch las cuentas por defecto (a cobrar / a pagar) del parent.

    get_store_to_company_mapping crea la branch sin parent_id para que el
    create() de account no le cargue un plan de cuentas entero. El efecto
    colateral es que la branch tampoco recibe las properties contables que ese
    load habria creado, y como ir.default no hereda del ancestro, la company
    queda sin cuenta a cobrar.

    Sin eso, la linea de payment_term de la factura no resuelve una cuenta
    asset_receivable y la constraint _check_payable_receivable revienta con un
    mensaje que despista: "Any journal item on a receivable account must have a
    due date and vice versa" (T-126734, romymuebles).

    Solo rellena lo que falta: si la branch ya tiene un valor propio, se
    respeta.
    """
    if not branch_company_ids:
        return

    Default = env["ir.default"].sudo()
    for model_name, field_name in BRANCH_INHERITED_DEFAULTS:
        if field_name not in env[model_name]._fields:
            continue
        parent_value = Default._get(
            model_name, field_name, company_id=parent_company_id
        )
        if not parent_value:
            _logger.warning(
                "La parent company %s no tiene default para %s.%s: las branches "
                "quedan sin cuenta y no van a poder facturar.",
                parent_company_id,
                model_name,
                field_name,
            )
            continue
        for branch_id in branch_company_ids:
            if Default._get(model_name, field_name, company_id=branch_id):
                continue
            Default.set(model_name, field_name, parent_value, company_id=branch_id)
            _logger.info(
                "Copiado default %s.%s = %s del parent %s a la branch %s",
                model_name,
                field_name,
                parent_value,
                parent_company_id,
                branch_id,
            )


def drop_inactive_branch_companies(env, company_mapping):
    """Drop inactive companies from the B side of the company mapping.

    An archived B would be hung under A like any branch, and its accounts then
    collide with the live ones in the code uniqueness checks. A mapping left
    without B is discarded. Raises if A is inactive. The stored parameter is
    updated when something is dropped and a mapping remains.
    """
    mappings = (
        company_mapping
        if isinstance(company_mapping, (list, tuple))
        else [company_mapping]
    )
    Company = env["res.company"].with_context(active_test=False)
    result = []
    changed = False
    for mapping in mappings:
        id_a = mapping.get("a")
        ids_b = mapping.get("b")
        if not id_a or not ids_b:
            result.append(mapping)
            continue
        b_is_list = isinstance(ids_b, (list, tuple))
        ids_b = list(ids_b) if b_is_list else [ids_b]

        if not Company.search([("id", "=", id_a), ("active", "=", True)]):
            raise UserError(
                "La compañía A (id %s) del mapeo está inactiva. Revisar el parámetro "
                '"migration_19_end_multicompany".' % id_a
            )
        active_ids = set(
            Company.search([("id", "in", ids_b), ("active", "=", True)]).ids
        )
        kept = [id_b for id_b in ids_b if id_b in active_ids]
        dropped = [id_b for id_b in ids_b if id_b not in active_ids]
        if dropped:
            _logger.warning(
                "Compañías B inactivas o inexistentes sacadas del mapeo con A=%s: %s",
                id_a,
                dropped,
            )
            changed = True
        if kept:
            result.append(dict(mapping, b=kept if b_is_list else kept[0]))

    if isinstance(company_mapping, (list, tuple)):
        stored = result
    else:
        stored = result[0] if result else {}
    # A mapping left without B is discarded and the parameter is not rewritten
    # with it, so the stored value never holds an empty B.
    if changed and result:
        env["ir.config_parameter"].sudo().set_param(
            "migration_19_end_multicompany", str(stored)
        )
    return stored


def create_mapping(cr):
    company_mapping = {}
    env = util.env(cr)
    # Outside Argentina we do not build branch schemes other than the native
    # ones, so the a/b tree is never auto detected: without a mapping the
    # companies stay as siblings, which is the expected outcome there.
    cr.execute(
        """
        SELECT DISTINCT country.code
          FROM res_company company
          JOIN res_partner partner ON partner.id = company.partner_id
          LEFT JOIN res_country country ON country.id = partner.country_id
         WHERE company.active
        """
    )
    foreign_codes = sorted({row[0] for row in cr.fetchall() if row[0] and row[0] != "AR"})
    if foreign_codes:
        _logger.info(
            "Compañías fuera de Argentina (%s): no se autodetecta el mapeo a/b, "
            "quedan como hermanas",
            ", ".join(foreign_codes),
        )
        return company_mapping
    query = """
    SELECT COUNT(*) AS sales_with_country_mismatch
    FROM sale_order so
    JOIN res_company rc_so
        ON rc_so.id = so.company_id
    WHERE EXISTS (
            SELECT 1
            FROM sale_order_line sol
            JOIN sale_order_line_invoice_rel rel
                ON rel.order_line_id = sol.id
            JOIN account_move_line aml
                ON aml.id = rel.invoice_line_id
            JOIN account_move inv
                ON inv.id = aml.move_id
            JOIN res_company rc_inv
                ON rc_inv.id = inv.company_id
            WHERE sol.order_id = so.id
              AND inv.move_type IN ('out_invoice', 'out_refund')
              AND sol.company_id
                  <> aml.company_id
      )"""
    cr.execute(query)
    result = cr.fetchone()

    if result[0] > 0:
        # Detectar los pares exactos de companies involucrados en los cruces.
        # Si todos los cruces son consistentemente entre 2 companies específicas
        # (sin importar cuántas companies existan en total), se auto-detecta el mapeo.
        # B = company de la línea de venta (la que tiene el stock)
        # A = company de la factura (la que emite el documento fiscal)
        cr.execute(
            """
            SELECT DISTINCT sol.company_id AS company_b_id, inv.company_id AS company_a_id
              FROM sale_order_line sol
              JOIN sale_order_line_invoice_rel rel ON rel.order_line_id = sol.id
              JOIN account_move_line aml ON aml.id = rel.invoice_line_id
              JOIN account_move inv ON inv.id = aml.move_id
             WHERE inv.move_type IN ('out_invoice', 'out_refund')
               AND sol.company_id <> aml.company_id
            """
        )
        cross_pairs = cr.fetchall()  # [(company_b_id, company_a_id), ...]
        b_ids = {p[0] for p in cross_pairs}
        a_ids = {p[1] for p in cross_pairs}

        if len(b_ids) == 1 and len(a_ids) == 1:
            id_empresa_b = env["res.company"].browse(b_ids.pop())
            id_empresa_a = env["res.company"].browse(a_ids.pop())
            _logger.info(
                "Auto-detectado cruce único: B='%s' (ID: %s) -> A='%s' (ID: %s)",
                id_empresa_b.name,
                id_empresa_b.id,
                id_empresa_a.name,
                id_empresa_a.id,
            )
            company_mapping = {"a": id_empresa_a.id, "b": id_empresa_b.id}
            env["ir.config_parameter"].sudo().set_param(
                "migration_19_end_multicompany", company_mapping
            )
            return company_mapping
        else:
            raise UserError(
                "Cruces entre múltiples pares de compañías: %s. "
                "Ver con Nico Col como se estructura el mapeo manualmente."
                % [
                    (
                        env["res.company"].browse(b).name,
                        env["res.company"].browse(a).name,
                    )
                    for b, a in cross_pairs
                ]
            )

    if (
        result[0] > 0
        and len(
            env["stock.warehouse"]
            .search([("company_id", "!=", False)])
            .mapped("company_id")
            .filtered("active")
        )
        == 1
    ):
        if len(env["res.company"].search([])) != 2:
            raise UserError(
                'Hay más de dos companías y cruces, se debe configurar manualmente el mapeo de compañías con parametro "migration_19_end_multicompany".'
            )
        # Estos IDs deben ser parametrizables según el cliente
        id_empresa_stock = (
            env["stock.warehouse"]
            .search([("company_id", "!=", False), ("company_id.active", "=", True)])
            .mapped("company_id")
        )

        companies = env["res.company"].search([])

        company_without_documents = (
            companies.filtered(
                lambda c: (
                    not env["account.journal"].search_count(
                        [
                            ("company_id", "=", c.id),
                            ("type", "in", ["sale", "purchase"]),
                            ("l10n_latam_use_documents", "=", True),
                        ]
                    )
                )
            )
            or True
        )

        if id_empresa_stock and (
            company_without_documents
            or company_without_documents.id == id_empresa_stock.id
        ):
            id_empresa_b = id_empresa_stock
        else:
            raise UserError(
                "la compañia que tiene el stock, parecer no ser la b ya que tiene diarios de venta/compra que usan documentos. Ver con Nico Col"
            )
        id_empresa_a = env["res.company"].search([("id", "!=", id_empresa_b[0].id)])
        company_mapping = {"a": id_empresa_a[0].id, "b": id_empresa_b[0].id}
        env["ir.config_parameter"].sudo().set_param(
            "migration_19_end_multicompany", company_mapping
        )
    elif (
        result[0] > 0
        and len(
            env["stock.warehouse"]
            .search([("company_id", "!=", False)])
            .mapped("company_id")
            .filtered("active")
        )
        == 2
    ):
        if len(env["res.company"].search([])) != 2:
            raise UserError(
                'Hay más de dos companías y cruces, se debe configurar manualmente el mapeo de compañías con parametro "migration_19_end_multicompany".'
            )
        # B = la company cuyos diarios de venta NO usan documentos LATAM.
        # Si tiene al menos uno con use_documents=True, no puede ser B.
        # Si ambas tienen diarios con use_documents=True, no se puede auto-detectar.
        companies_with_warehouses = (
            env["stock.warehouse"]
            .search([("company_id", "!=", False), ("company_id.active", "=", True)])
            .mapped("company_id")
        )
        id_empresa_b = env["res.company"]
        for company in companies_with_warehouses:
            has_docs_journal = env["account.journal"].search(
                [
                    ("company_id", "=", company.id),
                    ("type", "=", "sale"),
                    ("l10n_latam_use_documents", "=", True),
                ],
                limit=1,
            )
            if not has_docs_journal:
                id_empresa_b = company
                break
        if not id_empresa_b:
            raise UserError(
                "No se pudo detectar automáticamente cuál es la sucursal (B): ambas compañías "
                "tienen diarios de venta con documentos LATAM. Configurar manualmente el "
                'parámetro "migration_19_end_multicompany".'
            )
        id_empresa_a = companies_with_warehouses.filtered(
            lambda c: c.id != id_empresa_b.id
        )
        company_mapping = {"a": id_empresa_a.id, "b": id_empresa_b.id}
        env["ir.config_parameter"].sudo().set_param(
            "migration_19_end_multicompany", company_mapping
        )
    return company_mapping


def set_users_default_company(env, parent_company_id):
    """Deja la compania padre como predeterminada para todos los usuarios (internos y externos)."""
    parent = env["res.company"].browse(parent_company_id)
    if not parent.exists():
        return

    # Buscar TODOS los usuarios (internos y externos), excepto el usuario público
    # El usuario público (login='public') no debe tener company específica
    users = (
        env["res.users"]
        .with_context(active_test=False)
        .search(
            [
                ("login", "!=", "public"),
            ]
        )
    )

    missing_access = users.filtered(
        lambda u: parent_company_id not in u.company_ids.ids
    )
    if missing_access:
        missing_access.write({"company_ids": [(4, parent_company_id)]})
    to_default = users.filtered(lambda u: u.company_id.id != parent_company_id)
    if to_default:
        to_default.write({"company_id": parent_company_id})


def realign_subcontracting_pointers(env):
    """Realign subcontracting_location_id and the property_stock_subcontractor
    ir.default with the location used by the subcontracting rules after the
    branch consolidation. Idempotent; skips companies whose rules point to more
    than one location. Ticket 123085."""
    Company = env["res.company"]
    if "subcontracting_location_id" not in Company._fields:
        return

    Rule = env["stock.rule"]
    Partner = env["res.partner"]
    IrDefault = env["ir.default"]

    companies = Company.search([])
    candidates = companies.mapped("subcontracting_location_id")
    if not candidates:
        return

    for company in companies:
        declared = company.subcontracting_location_id
        rules = Rule.search(
            [
                ("company_id", "=", company.id),
                ("location_dest_id", "in", candidates.ids),
            ]
        )
        used = rules.mapped("location_dest_id")
        if len(used) > 1:
            _logger.warning(
                "SUBCONTRACT REALIGN: %s (id=%s) tiene reglas de subcontratacion "
                "apuntando a mas de una ubicacion (%s); no se corrige, requiere "
                "revision funcional.",
                company.name,
                company.id,
                used.ids,
            )
            continue
        if len(used) != 1 or declared == used:
            continue
        target = used[0]

        company.subcontracting_location_id = target
        IrDefault.set(
            "res.partner",
            "property_stock_subcontractor",
            target.id,
            company_id=company.id,
        )
        if not declared:
            continue

        stragglers = Partner.with_company(company).search(
            [
                ("property_stock_subcontractor", "=", declared.id),
            ]
        )
        if stragglers:
            stragglers.with_company(company).write(
                {"property_stock_subcontractor": target.id}
            )

        orphan_in_use = (
            env["stock.quant"].search_count([("location_id", "child_of", declared.id)])
            or env["stock.move"].search_count(
                [
                    "|",
                    ("location_id", "child_of", declared.id),
                    ("location_dest_id", "child_of", declared.id),
                ]
            )
            or Rule.search_count([("location_dest_id", "=", declared.id)])
        )
        if not orphan_in_use:
            declared.active = False


def _branch_quality_team_ids(cr, id_a):
    """Ids of the quality teams of every direct branch of A, read before they move.

    Same predicate as the MOVE_TO_PARENT update of migrate_standard_fields,
    which moves the records of all the direct branches, not only B's.
    """
    if not table_exists(cr, "quality_alert_team"):
        return []
    cr.execute(
        """
        SELECT id FROM quality_alert_team
         WHERE company_id IN (SELECT id FROM res_company WHERE parent_id = %s)
        """,
        (id_a,),
    )
    return [row[0] for row in cr.fetchall()]


def sync_quality_team_aliases(env, team_ids):
    """Resync the mail alias of quality teams moved to the parent by SQL.

    quality.alert.team.write() rewrites alias_defaults when company_id changes,
    but migrate_standard_fields moves the team by SQL, so the alias would keep
    creating the alerts it receives by email in the branch.
    """
    if not team_ids or "quality.alert.team" not in env:
        return
    env.invalidate_all()
    teams = env["quality.alert.team"].browse(team_ids).exists().filtered("alias_id")
    for team in teams:
        team.alias_defaults = team._alias_get_creation_values().get("alias_defaults")
    _logger.info("Synced the mail alias of %s quality team(s) moved to the parent", len(teams))


def _normalized_vat(vat):
    """Strip formatting so '30-12345678-9' and '30123456789' compare as equal."""
    return re.sub(r"[^A-Z0-9]", "", (vat or "").upper())


def check_branch_vat_matches_parent(cr, parent_company_id, branch_company_id):
    """Log whether a company merged in as a branch shares the parent's VAT.

    Under the legal-entity criterion shipped in task #71642 (same entity =
    literal VAT equality, no fallback), an equal VAT is already enough for B
    to be read as the parent's own entity once it hangs from A — there is
    nothing left to change here. The exception is an auxiliary B that shares
    the VAT but never invoiced with fiscal documents: that one gets its VAT
    cleared later, by `clear_auxiliary_branch_vat`.

    This used to be `clear_branch_vat` and cleared B's VAT when it matched
    A's, relying on the OLD fallback of `_get_branches_with_same_vat` (empty
    VAT -> closest ancestor with one). That fallback is gone: clearing an
    already-matching VAT would now make B read as ITS OWN legal entity
    instead of the parent's — the opposite of the intent, and exactly the
    "branch silently falls out of the parent's VAT book" risk flagged in
    jjs's review on task #72204.

    If the VATs differ, A and B are different legal entities and B keeps its
    own: touching it would silently pull its moves into the parent's tax
    reports.
    """
    cr.execute(
        """
        SELECT c.id, p.vat
          FROM res_company c
          JOIN res_partner p ON p.id = c.partner_id
         WHERE c.id IN %s
        """,
        (tuple({parent_company_id, branch_company_id}),),
    )
    vat_by_company = dict(cr.fetchall())
    branch_vat = vat_by_company.get(branch_company_id)
    parent_vat = vat_by_company.get(parent_company_id)

    if not _normalized_vat(branch_vat):
        return

    if _normalized_vat(branch_vat) != _normalized_vat(parent_vat):
        _logger.info(
            "Branch company %s keeps its VAT (%s): it differs from the parent "
            "company %s (%s), so they are different legal entities",
            branch_company_id,
            branch_vat,
            parent_company_id,
            parent_vat,
        )
        return

    _logger.info(
        "Branch company %s already shares the parent company %s's VAT (%s): "
        "same legal entity under the current criterion, nothing to change",
        branch_company_id,
        parent_company_id,
        parent_vat,
    )


# Company conditions, per fiscal country, that tell the branch invoices
# electronically: ARCA certificate in Argentina, DGI certificate in Uruguay.
AUXILIARY_BRANCH_EDI_DOMAINS = {
    "AR": [("l10n_ar_afip_ws_crt_id", "!=", False)],
    "UY": [("l10n_uy_dgi_crt_id", "!=", False)],
}


def _branch_accounting_policy_fields(cr, env):
    """Stored res.company fields that every company of a legal entity has to share.

    Core delegates them to the root (_get_company_root_delegated_field_names of
    account) and account_ux moves them to the head of the legal entity
    (_get_legal_entity_delegated_field_names): fiscalyear_last_day,
    fiscalyear_last_month, account_storno and tax_exigibility. currency_id is
    left out on purpose: it is set when the branch is created and a
    pre-existing company does not get its currency changed.
    """
    Company = env["res.company"]
    fnames = list(Company._get_company_root_delegated_field_names())
    if hasattr(Company, "_get_legal_entity_delegated_field_names"):
        fnames += Company._get_legal_entity_delegated_field_names()
    return [
        fname
        for fname in dict.fromkeys(fnames)
        if fname != "currency_id"
        and Company._fields[fname].store
        and util.column_exists(cr, "res_company", fname)
    ]


def _branch_has_invoiced(env, branch):
    """Whether the branch posted a sale or a purchase with fiscal documents.

    For the countries in AUXILIARY_BRANCH_EDI_DOMAINS the journal also needs
    electronic invoicing set up on the company.
    """
    domain = [
        ("type", "in", ("sale", "purchase")),
        ("active", "=", True),
        ("l10n_latam_use_documents", "=", True),
        ("company_id", "=", branch.id),
    ]
    for field_name, operator, value in AUXILIARY_BRANCH_EDI_DOMAINS.get(
        branch.account_fiscal_country_id.code, []
    ):
        if field_name in env["res.company"]._fields:
            domain.append((f"company_id.{field_name}", operator, value))
    journals = env["account.journal"].search(domain)
    return bool(
        journals
        and env["account.move"].search_count(
            [
                ("company_id", "=", branch.id),
                ("journal_id", "in", journals.ids),
                ("state", "=", "posted"),
            ],
            limit=1,
        )
    )


def clear_auxiliary_branch_vat(env, parent_company_id, branch_company_ids):
    """Clear the VAT of the branches that share it with the parent but are another entity.

    A branch with the parent's VAT is read as the parent's own legal entity.
    Two things tell it is not, and either one clears its VAT, which makes it
    its own legal entity and keeps its moves out of the parent's VAT books:

    - it never posted a sale or a purchase in a journal with fiscal documents
      (and, for the countries in AUXILIARY_BRANCH_EDI_DOMAINS, with electronic
      invoicing set up): it is an auxiliary B company;
    - its accounting policy (_branch_accounting_policy_fields: fiscal year
      closing, storno, cash basis) differs from the parent's. Every company of
      a legal entity has to share it, so a B that closes its year on another
      date is read as another entity even if it invoiced with that VAT. Left
      as is, _check_legal_entity_delegated_fields (account_ux) rejects it on
      the next write, and its message asks for exactly this: its own Tax ID.
      The contra, known and accepted: the invoices it posted with that VAT
      leave the parent's VAT books.

    The old VAT, and the policy values that differed, are left as a note in
    the chatter of the branch partner.
    """
    Company = env["res.company"]
    parent = Company.browse(parent_company_id)
    parent_vat = _normalized_vat(parent.vat)
    if not parent_vat:
        return
    check_invoiced = "l10n_latam_use_documents" in env["account.journal"]._fields
    policy_fnames = _branch_accounting_policy_fields(env.cr, env)
    branches = Company.browse(branch_company_ids).filtered(
        lambda c: _normalized_vat(c.vat) == parent_vat
    )
    for branch in branches:
        policy_diff = [
            fname for fname in policy_fnames if branch[fname] != parent[fname]
        ]
        if policy_diff:
            reason = (
                "its accounting policy differs from the parent's (%s), and every "
                "company of a legal entity has to share it, so it is treated as "
                "another legal entity"
                % ", ".join(
                    "%s: %s vs %s" % (fname, branch[fname], parent[fname])
                    for fname in policy_diff
                )
            )
        elif check_invoiced and not _branch_has_invoiced(env, branch):
            reason = (
                "it never invoiced with fiscal documents, so it is treated as an "
                "auxiliary company"
            )
        else:
            continue

        old_vat = branch.vat
        branch.vat = False
        branch.partner_id.message_post(
            body=(
                "Upgrade to 19.0: VAT %s cleared. This company became a branch of "
                "%s and %s, kept out of the parent's VAT books."
            )
            % (old_vat, branch.parent_id.name, reason),
            subtype_xmlid="mail.mt_note",
        )
        _logger.info(
            "Branch company %s: VAT %s cleared, %s",
            branch.id,
            old_vat,
            reason,
        )


def fill_pre_existing_branch_vat(env, skip_company_ids=()):
    """Give the parent's VAT to the branches that already existed and invoiced without one.

    Up to 18 the native criterion read a branch with an empty VAT as part of
    its closest parent with one (_get_branches_with_same_vat). From 19 the
    legal entity is a literal VAT match (account_ux, task #71642), so a branch
    created in 17 or 18 that never got a VAT of its own becomes its own legal
    entity, and its invoices silently leave the parent's VAT books and tax
    returns. The merge and store-to-branch paths decide the VAT of the
    companies they turn into branches; this covers the ones nobody touches,
    with the same criterion as clear_auxiliary_branch_vat:

    - it posted a sale or a purchase with fiscal documents
      (_branch_has_invoiced): it gets the VAT, and the identification type, of
      its parent;
    - it never did: it is an auxiliary company and keeps no VAT;
    - it did, but its accounting policy (_branch_accounting_policy_fields)
      differs from the parent's: it keeps no VAT, because every company of a
      legal entity has to share it and _check_legal_entity_delegated_fields
      would reject it;
    - it did, but its parent has no VAT either: it keeps none. Taking the VAT
      of an ancestor further up would break the chain, which
      _check_legal_entity_vat_chain rejects.

    Branches go top down, so a parent that gets the VAT here passes it on to
    its own branches. A VAT of "/" is an explicit declaration and stays. Every
    branch that invoiced gets a note in the chatter of its partner saying what
    was done and why.

    skip_company_ids: the B companies of the company merge, whose VAT is decided
    by check_branch_vat_matches_parent and clear_auxiliary_branch_vat.
    """
    if "l10n_latam_use_documents" not in env["account.journal"]._fields:
        _logger.info(
            "No fiscal documents in this database: the VAT of the existing branches "
            "is left as is"
        )
        return
    Company = env["res.company"]
    policy_fnames = _branch_accounting_policy_fields(env.cr, env)
    with_id_type = "l10n_latam_identification_type_id" in env["res.partner"]._fields
    branches = Company.search(
        [("parent_id", "!=", False), ("id", "not in", list(skip_company_ids))],
        order="parent_path",
    )
    filled = 0
    for branch in branches:
        if (branch.vat or "").strip() or not _branch_has_invoiced(env, branch):
            continue
        parent = branch.parent_id
        policy_diff = [
            fname for fname in policy_fnames if branch[fname] != parent[fname]
        ]
        reason = None
        if not _normalized_vat(parent.vat):
            reason = (
                "its parent has no VAT either, and taking one from further up "
                "would break the chain of the legal entity"
            )
        elif policy_diff:
            reason = (
                "its accounting policy differs from the parent's (%s), and every "
                "company of a legal entity has to share it"
                % ", ".join(
                    "%s: %s vs %s" % (fname, branch[fname], parent[fname])
                    for fname in policy_diff
                )
            )
        else:
            vals = {"vat": parent.partner_id.vat}
            if with_id_type:
                vals["l10n_latam_identification_type_id"] = (
                    parent.partner_id.l10n_latam_identification_type_id.id
                )
            try:
                with env.cr.savepoint():
                    branch.partner_id.write(vals)
            except Exception as error:  # noqa: BLE001 - kept as its own entity, and said so
                reason = "the VAT could not be set (%s)" % error

        if reason:
            body = (
                "Upgrade to 19.0: this branch of %s invoiced with fiscal documents "
                "but has no VAT, so from 19 it is its own legal entity and its "
                "invoices are not in the parent's VAT books. It was left like that "
                "because %s."
            ) % (parent.name, reason)
            _logger.info(
                "Branch company %s invoiced without VAT and keeps none: %s",
                branch.id,
                reason,
            )
        else:
            filled += 1
            body = (
                "Upgrade to 19.0: VAT %s set, taken from the parent %s. This branch "
                "invoiced with fiscal documents and had no VAT: up to 18 it was read "
                "as part of the parent's legal entity, and from 19 that takes the "
                "same VAT, so its invoices stay in the parent's VAT books."
            ) % (parent.vat, parent.name)
        branch.partner_id.message_post(body=body, subtype_xmlid="mail.mt_note")
    _logger.info("Existing branches without VAT: %s got the parent's VAT", filled)


def sync_branch_vat_with_parent(cr, parent_company_id, branch_company_ids):
    """Give every branch created from a res.store the VAT of its parent.

    Stores are branches of the same legal entity, so they share the parent's
    VAT. Setting it explicitly (instead of relying on the empty-VAT fallback of
    _get_branches_with_same_vat) keeps the branch inside the parent's fiscal
    entity even for companies that already existed with a VAT of their own.
    """
    if not branch_company_ids:
        return
    extra_set = ""
    if util.column_exists(cr, "res_partner", "l10n_latam_identification_type_id"):
        extra_set = (
            ", l10n_latam_identification_type_id = pp.l10n_latam_identification_type_id"
        )
    cr.execute(
        f"""
        UPDATE res_partner bp
           SET vat = pp.vat{extra_set}
          FROM res_company bc
          JOIN res_company pc ON pc.id = %s
          JOIN res_partner pp ON pp.id = pc.partner_id
         WHERE bc.partner_id = bp.id
           AND bc.id IN %s
        """,
        (parent_company_id, tuple(branch_company_ids)),
    )
    _logger.info(
        "Synced VAT of %s branch companies with parent company %s",
        cr.rowcount,
        parent_company_id,
    )


def sync_branch_accounting_policy_with_parent(
    cr, env, parent_company_id, branch_company_ids
):
    """Give every branch created from a res.store the accounting policy of its parent.

    fiscalyear_last_day, fiscalyear_last_month, account_storno y
    tax_exigibility tienen que ser iguales en toda la entidad legal: core los
    delega al root (_get_company_root_delegated_field_names de account) y
    account_ux los pasa al head de la entidad
    (_get_legal_entity_delegated_field_names). En los dos casos la copia desde
    el padre la hace el create() cuando trae parent_id, pero
    get_store_to_company_mapping crea la branch SIN parent_id (ver el comentario
    ahi) y lo asigna despues con _write, asi que la branch nace con los
    defaults (31/12, sin storno, sin cash basis). Las companies matcheadas por
    nombre tampoco pasan por ese create y conservan los suyos. Cualquiera de
    las dos queda violando _check_root_delegated_fields /
    _check_legal_entity_delegated_fields, que salta en el proximo write que
    toque parent_id o alguno de estos campos.

    Se pisa sin COALESCE a proposito: a diferencia de la direccion, un valor
    propio de la branch no es mejor que el del padre, es justamente lo que la
    constraint no admite. currency_id queda afuera: ya se setea en el create y
    en una company preexistente no se cambia la moneda por SQL.

    Por SQL, como el resto de los sync: write() propagaria y re-dispararia las
    constraints a mitad de la migracion.
    """
    if not branch_company_ids:
        return

    fnames = _branch_accounting_policy_fields(cr, env)
    if not fnames:
        return

    set_clause = ", ".join(f"{fname} = pc.{fname}" for fname in fnames)
    cr.execute(
        f"""
        UPDATE res_company bc
           SET {set_clause}
          FROM res_company pc
         WHERE pc.id = %s
           AND bc.id IN %s
        """,
        (parent_company_id, tuple(branch_company_ids)),
    )
    _logger.info(
        "Synced accounting policy (%s) of %s branch companies with parent company %s",
        ", ".join(fnames),
        cr.rowcount,
        parent_company_id,
    )
    # No flush: it would run the pending recomputes (and their constraints)
    # against the stale cached values this UPDATE just replaced.
    env["res.company"].invalidate_model(fnames, flush=False)


def sync_branch_address_with_parent(cr, env, parent_company_id, branch_company_ids):
    """Give every branch created from a res.store the address of its parent.

    get_store_to_company_mapping crea la branch solo con nombre, moneda y
    responsabilidad ARCA, y Odoo no le da ningun fallback: la direccion no esta
    delegada al root (_get_company_root_delegated_field_names devuelve
    currency_id mas los cuatro campos fiscales de account) y
    compute_account_tax_fiscal_country solo copia el country_id PROPIO de la
    company. Una branch que nace sin pais se queda sin pais, y con eso se apaga
    todo l10n_ar, que gatea contra
    company_id.account_fiscal_country_id.code == 'AR': no calcula el tipo de
    documento, no valida y no pide CAE (T-126778, romymuebles).

    Se hace por SQL a proposito. res.company.write() dispara
    install_l10n_modules() cuando entra un country_id en una company que no lo
    tenia, y setear el pais en el create() hace que el create() de account cargue
    un plan de cuentas entero en la branch. Ninguna de las dos es aceptable
    dentro de un end-migration.

    COALESCE en todos los campos: una branch matcheada por nombre contra una
    company preexistente puede tener direccion propia, y esa es mejor que la del
    padre.
    """
    if not branch_company_ids:
        return

    address_fields = env["res.company"]._get_company_address_field_names()
    set_clause = ", ".join(
        f"{fname} = COALESCE(bp.{fname}, pp.{fname})" for fname in address_fields
    )
    cr.execute(
        f"""
        UPDATE res_partner bp
           SET {set_clause}
          FROM res_company bc
          JOIN res_company pc ON pc.id = %s
          JOIN res_partner pp ON pp.id = pc.partner_id
         WHERE bc.partner_id = bp.id
           AND bc.id IN %s
        """,
        (parent_company_id, tuple(branch_company_ids)),
    )
    _logger.info(
        "Synced address (%s) of %s branch companies with parent company %s",
        ", ".join(address_fields),
        cr.rowcount,
        parent_company_id,
    )

    # account_fiscal_country_id es columna stored en res_company y su compute
    # solo rellena cuando esta vacio, asi que lo bajamos explicitamente del
    # padre en vez de confiar en que el recompute lo agarre.
    cr.execute(
        """
        UPDATE res_company bc
           SET account_fiscal_country_id = pc.account_fiscal_country_id
          FROM res_company pc
         WHERE pc.id = %s
           AND bc.id IN %s
           AND bc.account_fiscal_country_id IS NULL
           AND pc.account_fiscal_country_id IS NOT NULL
        """,
        (parent_company_id, tuple(branch_company_ids)),
    )
    _logger.info(
        "Set account_fiscal_country_id on %s branch companies from parent %s",
        cr.rowcount,
        parent_company_id,
    )

    # El UPDATE de arriba entra por SQL, asi que el ORM no se entera de que
    # cambio la direccion y deja stale a todo campo stored que dependa de ella.
    # modified() marca para recalculo a los dependientes declarados de los
    # campos de direccion, y flush_all() los corre. En una base AR esto es lo
    # que prende use_payment_pro / use_receiptbook (account_payment_pro, que
    # dependen de partner_id.country_id) y deja currency_provider en afip: sin
    # esto la branch pierde el talonario de recibos y los pagos se numeran con
    # la secuencia generica del diario en vez de la del talonario (T-126734).
    env.invalidate_all()
    branches = env["res.company"].browse(branch_company_ids)
    branches.partner_id.modified(address_fields)
    env.flush_all()
    _logger.info(
        "Retriggered stored computes depending on the address of %s branch companies",
        len(branch_company_ids),
    )

    # domestic_fiscal_position_id es stored y lee country_id, pero NO lo declara
    # en su @api.depends (account/models/company.py), asi que modified() no lo
    # alcanza y hay que recalcularlo a mano.
    if "domestic_fiscal_position_id" in branches._fields:
        branches._compute_domestic_fiscal_position_id()
        branches.flush_recordset(["domestic_fiscal_position_id"])

    missing = branches.filtered(lambda c: not c.account_fiscal_country_id)
    if missing:
        _logger.warning(
            "Branch companies %s still have no account_fiscal_country_id: the "
            "parent company %s has none either. The localization will not run "
            "on them until an address is loaded.",
            missing.ids,
            parent_company_id,
        )


def create_branch_receiptbooks(env, branch_company_ids):
    """Give every branch its own receiptbooks, like any AR company created in 19.

    account.payment.receiptbook viaja como KEEP_AND_CHECK, asi que los
    talonarios se quedan en la company padre y la branch no hereda ninguno:
    _compute_receiptbook busca por company_id exacto y no sube por el arbol. Sin
    talonario el pago cae en la secuencia generica del diario (PCAJA/2026/00001)
    en vez de numerar como recibo (RE-X 0002-00000001) y ni siquiera muestra el
    campo Talonario (T-126734).

    Delegamos en _create_receiptbooks del propio modulo, que es lo que corre al
    crear cualquier company AR: es idempotente (saltea la company que ya tiene
    talonario para ese partner_type) y toma el prefijo libre del arbol via
    _get_free_prefix, con lo cual el padre conserva 0001- y cada branch recibe
    0002-, 0003-, ... Eso es a proposito: en 19 la branch comparte los diarios
    de la padre, y dos talonarios con el mismo (prefix, document_type,
    partner_type) en el mismo arbol chocarian en el nombre del asiento.

    Depende de que sync_branch_address_with_parent haya corrido antes: sin el
    pais del padre la branch tiene use_receiptbook en False y no corresponde
    crearle talonarios.
    """
    if not branch_company_ids or "account.payment.receiptbook" not in env:
        return

    chart_template = env["account.chart.template"]
    for branch in env["res.company"].browse(branch_company_ids):
        if not branch.use_receiptbook:
            continue
        chart_template.with_company(branch)._create_receiptbooks(branch)

    # Red de contencion del propio modulo: reasigna un prefijo libre a los
    # talonarios de branch que hayan quedado chocando con otro del mismo arbol
    # (conserva el de la raiz) y resincroniza la numeracion. Es idempotente, y
    # ademas repara las bases que ya se migraron con todos los talonarios en
    # 0001- por el parent_path stale de arriba.
    Receiptbook = env["account.payment.receiptbook"]
    if hasattr(Receiptbook, "_resolve_branch_prefix_collisions"):
        reassigned = Receiptbook._resolve_branch_prefix_collisions()
        if reassigned:
            _logger.info(
                "Reassigned the prefix of %s colliding branch receiptbooks",
                len(reassigned),
            )

    created = Receiptbook.search([("company_id", "in", branch_company_ids)])
    _logger.info(
        "Branch receiptbooks in place: %s",
        ", ".join(
            "%s -> %s %s" % (r.company_id.name, r.partner_type, r.prefix)
            for r in created
        )
        or "none",
    )


def migrate(cr, version):
    env = util.env(cr)
    # Remapping a leave type recomputes the dates of approved leaves too.
    env = env(context=dict(env.context, leave_skip_state_check=True))
    # Una corrida que retoma necesita las equivalencias de las anteriores: el
    # merge de posiciones fiscales compara contra impuestos ya fusionados.
    load_merged_ids(env)

    if len(env["res.company"].search([])) == 1 and not table_exists(cr, "res_store_bu"):
        return

    # Determinar el modo de migración
    store_mapping = (
        env["ir.config_parameter"].sudo().get_param("migration_19_end_store_to_branch")
    )
    company_mapping = safe_eval(
        env["ir.config_parameter"]
        .sudo()
        .get_param("migration_19_end_multicompany", "{}")
    )
    # ========================================================================
    # MODE 1: COMPANY MERGE (Two companies A and B -> B becomes branch of A)
    # ========================================================================
    if not company_mapping:
        company_mapping = create_mapping(cr)

    if not company_mapping:
        _logger.info("No company mapping found, skipping migration")

    if company_mapping:
        company_mapping = drop_inactive_branch_companies(env, company_mapping)

    if company_mapping and not isinstance(company_mapping, (list, tuple)):
        company_mapping = [company_mapping]

    # Branches that already existed before 19: they keep their parent, but an
    # empty VAT no longer reads as the parent's. Before the merge, which hangs
    # the B companies from A, and before the stores become branches.
    if step_pending(env, "branch_vat:pre_existing"):
        merged_ids = set()
        for mapping in company_mapping or []:
            ids_b = mapping.get("b") or []
            merged_ids.update(ids_b if isinstance(ids_b, (list, tuple)) else [ids_b])
        fill_pre_existing_branch_vat(env, merged_ids)
        step_done(env, "branch_vat:pre_existing")

    for mapping in company_mapping:
        id_a = mapping.get("a")
        ids_b = mapping.get("b")

        if not id_a or not ids_b:
            _logger.warning("Invalid company mapping, skipping migration")
            continue

        if not isinstance(ids_b, (list, tuple)):
            ids_b = [ids_b]

        for id_b in ids_b:
            # Cada paso commitea con su marca: un -u que retoma sigue desde el
            # paso que cortó, sin repetir lo que ya quedó grabado.
            step = "merge:%s:%s:" % (id_a, id_b)

            if step_pending(env, step + "0-1.2"):
                # 0. Establecer Jerarquía Branch
                cr.execute(
                    "UPDATE res_company SET parent_id = %s WHERE id = %s", (id_a, id_b)
                )

                # 0.1 If A and B share the VAT they are already the same legal
                # entity once B hangs from A — nothing to clear, just log it.
                check_branch_vat_matches_parent(cr, id_a, id_b)

                # 1. Movimiento Operativo (SQL)
                quality_team_ids = _branch_quality_team_ids(cr, id_a)
                migrate_standard_fields(cr, env, id_a, id_b)
                sync_quality_team_aliases(env, quality_team_ids)

                # 1.1 quotation.document: su company vive en el adjunto, no en una
                # columna propia, asi que el barrido de arriba no lo ve.
                move_quotation_documents_to_parent(cr, id_a)

                # 1.2 ir.default es KEEP, pero los defaults de un modelo que acaba de
                # subir a la parent tienen que subir con el.
                move_user_defaults_to_parent(cr, id_a)
                step_done(env, step + "0-1.2")

            # 2. Fusión de Configuración (ORM)
            merge_models = [
                m for m, s in MODEL_STRATEGY.items() if s == "MERGE_OR_MOVE"
            ]
            for model_name in merge_models:
                handle_merge_or_move(
                    env, model_name, id_a, id_b, step=step + "2:" + model_name
                )

            if step_pending(env, step + "2.1-2.2"):
                # 2.1 l10n_ar.partner.tax: no está en MODEL_STRATEGY. Va después
                # del merge porque el duplicado lo crea el re-mapeo de tax_id
                # (T-125999).
                dedupe_and_move_partner_tax(cr, env, id_a, id_b)

                # 2.2 Con los impuestos ya fusionados y archivados, redirigir lo que
                # los documentos vivos y los productos todavía les apuntan.
                replace_inactive_document_taxes(env, id_a, id_b)
                step_done(env, step + "2.1-2.2")

            if step_pending(env, step + "3-5.1"):
                # 3. Propiedades JSONB (SQL)
                migrate_json_company_dependent(cr, env, id_a, id_b)

                # 5. Recomputo correcto de parent_path, metodos y campos almacenados relacionados con la jerarquía de compañías
                env["res.company"].browse(id_b)._write({"parent_id": id_a})
                # 5.1. CRÍTICO: Recalcula parent_path para TODAS las compañías desde cero
                env["res.company"]._parent_store_compute()
                step_done(env, step + "3-5.1")

            if step_pending(env, step + "6-7.2"):
                # 6. Consolida el plan de cuentas del árbol
                consolidate_branch_accounts(cr, env, id_a)

                # 7.1. Recomputa campos stored en journals que dependen de la jerarquía
                journals = env["account.journal"].search([])
                journals.invalidate_recordset(["branch_order"])
                journals._compute_branch_order()
                journals.flush_recordset(["branch_order"])

                # 7.2. Recomputa shared_to_branches en payment method lines (related stored)
                pmls = env["account.payment.method.line"].search([])
                if "shared_to_branches" in pmls._fields:
                    pmls.invalidate_recordset(["shared_to_branches"])
                    pmls.flush_recordset(["shared_to_branches"])
                step_done(env, step + "6-7.2")

        # Lo que sigue es por mapeo, una vez fusionadas todas sus branches
        if not step_pending(env, "merge:%s:end" % id_a):
            continue
        for warehouse in env["stock.warehouse"].search([]):
            for id_b in ids_b:
                if warehouse.partner_id.name == env["res.company"].browse(id_b).name:
                    warehouse.partner_id = warehouse.company_id.partner_id
        set_journals_shared_to_branches(env, False)
        parent_id = mapping.get("a")
        if parent_id:
            set_users_default_company(env, parent_id)

        if util.column_exists(cr, "stock_lot", "company_id"):
            cr.execute(
                """
                UPDATE stock_lot sl
                   SET company_id = pt.company_id
                  FROM product_product pp
                  JOIN product_template pt ON pt.id = pp.product_tmpl_id
                 WHERE sl.product_id = pp.id
                   AND sl.company_id IS DISTINCT FROM pt.company_id
                """
            )

        # Branches must sort after their parent company: enterprise intercompany
        # lookup (_find_company_from_partner) takes the first company whose
        # partner is an ancestor of the order partner, ordered by (sequence,
        # name). If the branch sorts first it wins the lookup, and since after
        # the merge branches have no flags nor warehouses, the intercompany
        # flow silently stops triggering.
        cr.execute(
            """
            UPDATE res_company branch
               SET sequence = COALESCE(parent.sequence, 10) + 1
              FROM res_company parent
             WHERE branch.parent_id = parent.id
            """
        )

        if util.column_exists(
            cr, "res_company", "intercompany_generate_purchase_orders"
        ):
            cr.execute(
                """
                UPDATE res_company parent
                   SET intercompany_generate_purchase_orders = parent.intercompany_generate_purchase_orders
                                                               OR branch.intercompany_generate_purchase_orders,
                       intercompany_generate_sales_orders    = parent.intercompany_generate_sales_orders
                                                               OR branch.intercompany_generate_sales_orders
                  FROM res_company branch
                 WHERE branch.parent_id = parent.id
                   AND (branch.intercompany_generate_purchase_orders OR branch.intercompany_generate_sales_orders)
                """
            )
            cr.execute(
                """
                UPDATE res_company
                   SET intercompany_generate_purchase_orders = False,
                       intercompany_generate_sales_orders    = False
                 WHERE parent_id IS NOT NULL
                   AND (intercompany_generate_purchase_orders OR intercompany_generate_sales_orders)
                """
            )

        if util.column_exists(cr, "res_company", "intercompany_warehouse_id"):
            cr.execute(
                """
                UPDATE res_company parent
                   SET intercompany_warehouse_id = COALESCE(
                           parent.intercompany_warehouse_id, branch.intercompany_warehouse_id
                       )
                  FROM res_company branch
                 WHERE branch.parent_id = parent.id
                   AND branch.intercompany_warehouse_id IS NOT NULL
                   AND parent.intercompany_warehouse_id IS NULL
                """
            )
            cr.execute(
                """
                UPDATE res_company
                   SET intercompany_warehouse_id = NULL
                 WHERE parent_id IS NOT NULL
                   AND intercompany_warehouse_id IS NOT NULL
                """
            )

        clear_auxiliary_branch_vat(env, id_a, ids_b)
        step_done(env, "merge:%s:end" % id_a)
    # ========================================================================
    # MODE 1: STORE TO BRANCH (Single company with multi-store -> Multi-company branches)
    # ========================================================================

    if not store_mapping or store_mapping == "{}":
        store_mapping = get_store_to_company_mapping(env)
        env.cr.commit()

    if not store_mapping:
        _logger.info("No store mapping found, skipping store-to-branch migration")
        realign_subcontracting_pointers(env)
        clear_progress(env)
        cr.commit()
        return

    _logger.info("Running STORE TO BRANCH migration")
    parent_company_id = migrate_store_to_branch(cr, env)

    if parent_company_id and step_pending(env, "store:%s:end" % parent_company_id):
        # Después de migrar stores a branches, consolidar el plan de cuentas
        consolidate_branch_accounts(cr, env, parent_company_id)

        # Recomputar campos relacionados con la jerarquía
        journals = env["account.journal"].search([])
        journals.invalidate_recordset(["branch_order"])
        journals._compute_branch_order()
        journals.flush_recordset(["branch_order"])

        pmls = env["account.payment.method.line"].search([])
        if "shared_to_branches" in pmls._fields:
            pmls.invalidate_recordset(["shared_to_branches"])
            pmls.flush_recordset(["shared_to_branches"])

        set_journals_shared_to_branches(
            env, True, [("company_id", "=", parent_company_id)]
        )
        set_users_default_company(env, parent_company_id)
        realign_subcontracting_pointers(env)
        step_done(env, "store:%s:end" % parent_company_id)
    
    env['res.company'].search([('parent_id','!=',False)])._compute_legal_entity_root_id()
    clear_progress(env)
    cr.commit()
