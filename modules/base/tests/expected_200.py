# Tests declarativos de los scripts de base en el salto a 20.
#
# == base/0.0.0/end-110-reload_translations.py ==
#
# La transformacion: al final del -u el script recarga las traducciones de los
# idiomas activos desde los .po de la version nueva, pisando las de la base.
#
#   termino que trae un .po, editado a mano  -> vuelve al valor del .po
#   registro del cliente, sin .po            -> no se toca (preservacion)
#
# La siembra edita en es_AR un menu de core, uno nuestro y uno de OCA
# (tests/pre_odu/base/190_200/010-translations_edited_by_hand.py): cada uno trae
# su propio .po, y el script los recarga todos.
#
# Los valores esperados son los de los .po de 20. Si un .po cambia la
# traduccion de uno de estos menus, el check falla aunque el script ande: se
# actualiza el valor declarado.
#
# Y de base/0.0.0/end-220-clean_broken_filters.py: los favoritos que usan un
# campo que no existe en la base nueva pierden esa condicion, el group by y el
# orden sobre ese campo; si no les queda ninguna condicion, se archivan.
#
#   campo roto en un OR, con otra condicion  -> se limpia y sigue activo
#   campo roto en un camino, group by texto  -> se limpia y sigue activo
#   solo el campo roto                       -> se archiva
#   solo el campo roto, con "not =like"      -> se archiva
#   campo roto y una condicion "not =ilike"  -> se limpia y sigue activo
#   todos los campos existen                 -> no se toca (preservacion)
#   favorito de modelo "_unknown"            -> se archiva tal como esta
#
# Los siembra tests/pre_odu/base/190_200/020-filters_with_missing_fields.py,
# con un campo que no existe en ninguna version.
#
# Y de base/0.0.0/end-185-restore_website_custom_views.py: despues de que
# end-180 deprecia las vistas del sitio que el cliente tenia modificadas, cada
# una vuelve al estado que tenia antes de actualizar.
#
#   copia del sitio prendida      -> vuelve prendida, con su key
#   copia del sitio apagada       -> recupera su key y sigue archivada
#   copia con key en IGNORE_KEYS  -> no se toca (preservacion)
#   lista de deseos apagada       -> el website pierde las dos clases de la opcion
#
# Las siembra tests/pre_odu/base/190_200/030-website_custom_views.py, porque
# una copia de website solo nace editando el sitio desde el editor.
#
# Y de base/0.0.0/end-230-followup_levels.py, con lo que respaldo
# scripts/pre_odoo/190_200/030-backup_followup_levels.py antes del pase: el envio
# automatico de recordatorios pasa de cada nivel a un interruptor por compania.
#
#   compania con un nivel automatico usado en 180 dias -> interruptor prendido
#     nivel manual con mail                             -> solo actividad
#     nivel manual con SMS                              -> solo actividad
#     nivel automatico                                  -> no se toca
#     nivel manual sin medios                           -> no se toca
#     nivel manual que ya era solo actividad            -> no se toca
#     nivel manual con mail y su propia actividad,      -> solo actividad, con su
#     con seguidores                                       resumen
#   compania con un automatico sin uso, tras un manual -> interruptor apagado,
#                                                         niveles sin cambios
#   compania que solo uso niveles manuales             -> interruptor apagado,
#                                                         niveles sin cambios
#   sucursal reclamada con los niveles de la matriz    -> interruptor de la matriz
#     factura en cuotas, en un nivel manual de la      -> ultimo recordatorio = primer
#     matriz                                              vencimiento + dias del nivel
#
# Los siembra tests/pre_odu/account_followup/190_200/010-followup_levels.py. La
# factura en cuotas cubre a la vez la copia de los niveles a la sucursal, el paso
# de sus apuntes al nivel copiado y la fecha: el script solo la completa si el
# nivel es de la misma compania que el apunte. Tiene fechas fijas para que la
# fecha se pueda declarar. El uso en 180 dias sale de una factura sembrada hace
# 20 dias: el caso vale mientras la base de origen se siembre de nuevo antes de
# cada pase.
#
# Solo se declara el estado esperado DESPUES del -u (ADR 0007): la base que
# recibimos se da por buena.

# == base/20.0.0.0/pre-install-out-of-stock-modules.py ==
#
# La transformacion: en 20 el tratamiento de los productos sin stock del
# eCommerce pasa a venir con la tienda, asi que el script instala
# website_sale_stock_hide_unavailable donde ya hay website_sale, y cada puente
# donde estan sus dependencias. El auto_install del manifiesto no alcanza: la
# auto discovery del pase solo lo dispara para modulos que la base nunca vio, y
# este ya existia en el addons_path de 19.
#
#   base con eCommerce          -> el nucleo queda instalado
#   base con eCommerce + stock  -> tambien el puente de Inventario
#
# Supuesto: la base canonica tiene eCommerce instalado. Si no lo tuviera, lo que
# esta mal es este check y no el script, y hay que anclarlo en otra base.
#
# Solo se declara el estado esperado DESPUES del -u (ADR 0007).

# == base/20.0.0.0/pre-020-currency_rates_one_day_back.py ==
#
# La transformacion: en 20 Odoo usa una cotizacion recien desde el dia siguiente a
# su fecha; en 19 tambien la usaba ese mismo dia. El script le resta un dia a todas
# las cotizaciones para que rijan los mismos dias que en 19.
#
#   cotizacion de una company, con el dia anterior ocupado  -> un dia menos
#   cotizacion sin company                                  -> un dia menos
#
# Los siembra tests/pre_odu/base/190_200/040-currency_rates_one_day_back.py.
#
# Solo se declara el estado esperado DESPUES del -u (ADR 0007).

# == base/0.0.0/end-260-payment_method_line_accounts.py ==
#
# La transformacion: las lineas de metodo de pago sin cuenta de los diarios de
# banco y caja reciben una (reemplaza a la upgrade line 1321 desde el salto a 20).
#
#   banco, ninguna linea con cuenta   -> cuenta "Outstanding <diario>" nueva
#   caja, ninguna linea con cuenta    -> la cuenta por defecto del diario
#   banco, la manual con cuenta       -> esa cuenta en las demas (y la manual
#                                        la conserva)
#
# Los siembra tests/pre_odu/account/190_200/030-payment_method_lines_without_account.py.
#
# Solo se declara el estado esperado DESPUES del -u (ADR 0007).

EXPECTED = {
    "ir.filters": {
        # La condicion sobre el campo roto queda como siempre falsa: en un OR,
        # el favorito sigue buscando por nombre. El group by sobre el campo se
        # va. Si el dominio sigue con el campo, el script no lo detecto.
        ref("upgrade_prepare_demo.filter_missing_field_in_or"): {
            "domain": "['|', ('name', 'ilike', 'Upgrade'), (0, '=', 1)]",
            "context": "{'group_by': []}",
            "sort": '["name"]',
            "active": True,
        },
        # Sin ninguna condicion real, mostraria todos los contactos: se
        # archiva. Si sigue activo, el script no lo archivo.
        ref("upgrade_prepare_demo.filter_only_missing_field"): {
            "active": False,
        },
        # El campo roto esta en el segundo tramo del camino, y el group by viene
        # como texto: si el dominio sigue con el camino, o el group by quedo
        # partido en letras, el script no lo limpio bien.
        ref("upgrade_prepare_demo.filter_missing_field_in_path"): {
            "domain": "['|', ('name', 'ilike', 'Upgrade'), (0, '=', 1)]",
            "context": "{'group_by': [], 'pivot_measures': []}",
            "sort": "[]",
            "active": True,
        },
        # "not =like" es un operador de condicion: si sigue activo, el script
        # no vio el campo roto.
        ref("upgrade_prepare_demo.filter_missing_field_not_like"): {
            "active": False,
        },
        # En un AND, la condicion sobre el campo roto queda como siempre
        # verdadera, y la de "not =ilike" sigue. Si se archivo, el script no la
        # conto como condicion.
        ref("upgrade_prepare_demo.filter_missing_field_and_not_ilike"): {
            "domain": "['&', (1, '=', 1), ('name', 'not =ilike', 'foo')]",
            "active": True,
        },
        # Preservacion: todos sus campos existen, y "-id" es el formato viejo de
        # orden descendente, no un campo; "__count" tampoco. Si cambia, el script
        # toco un favorito que no estaba roto.
        ref("upgrade_prepare_demo.filter_valid_fields"): {
            "domain": "[('name', 'ilike', 'Upgrade'), ('type', 'in', ['contact', 'invoice', 'delivery'])]",
            "context": "{'group_by': ['country_id']}",
            "sort": '["name desc", "-id", "__count desc"]',
            "active": True,
        },
        # upgrade-util deja en "_unknown" los favoritos del cliente de un modelo
        # que se fue: ninguna vista los abre, asi que se archivan tal como estan.
        # Si cambio el dominio, el script lo trato como un favorito con un campo
        # roto.
        ref("upgrade_prepare_demo.filter_unknown_model"): {
            "model_id": "_unknown",
            "domain": "[('x_upgrade_missing_field', '=', 'a')]",
            "context": "{'group_by': ['x_upgrade_missing_field']}",
            "sort": '["x_upgrade_missing_field desc"]',
            "active": False,
        },
    },
    "ir.module.module": {
        # El nucleo: si queda 'uninstalled', el script no corrio o la marca no
        # llego a la auto discovery, y toda base con tienda que ya existia se
        # queda sin la funcionalidad.
        ref("base.module_website_sale_stock_hide_unavailable"): {
            "state": "installed",
        },
        # El puente de Inventario: es modulo nuevo, asi que su auto_install se
        # evalua antes de que el nucleo este instalado. Si queda 'uninstalled',
        # los movimientos de stock no alimentan el drenaje de 5 minutos y la
        # tienda solo se reconcilia con el barrido nocturno.
        ref("base.module_website_sale_stock_hide_unavailable_stock"): {
            "state": "installed",
        },
        # Precondicion del caso de abajo: la siembra de purchase_request_ux
        # falla si la base no tiene purchase_request, y este FAIL lo nombra.
        ref("base.module_purchase_request"): {
            "state": "installed",
        },
        # auto_install de purchase_request desde 20, que no alcanza a una base
        # que ya tenia purchase_request. La siembra lo desinstala en 19. Si
        # queda 'uninstalled', el script no lo marco y esas bases no reciben el
        # permiso extendido.
        ref("base.module_purchase_request_ux"): {
            "state": "installed",
        },
    },
    "ir.ui.menu": {
        # Core: la siembra dejo "Editado a mano" en es_AR. Si sigue asi, el
        # script no recargo las traducciones, o no las piso.
        ref("sale.sale_menu_root"): {
            "name@es_AR": "Ventas",
        },
        # Un modulo nuestro, con su .po: el script tiene que recargar los .po
        # de todos los modulos instalados, no solo los de Odoo.
        ref("account_ux.menu_customer_ledger"): {
            "name@es_AR": "Mayor de Clientes",
        },
        # Un modulo de OCA: lo mismo, con un .po que no es ni de Odoo ni nuestro.
        ref("sale_order_type.sot_sale_order_type_menu"): {
            "name@es_AR": "Tipos de pedido de venta",
        },
    },
    # base/0.0.0/end-220-fix_mail_templates.py: las plantillas que cambio el
    # cliente se prueban con los ultimos registros del modelo. Siembra en
    # tests/pre_odu/mail/190_200/010-customer_mail_templates.py.
    "mail.template": {
        # No renderiza y no viene de un modulo, asi que no se puede resetear:
        # el script la archiva. Si sigue activa, no la probo o no la detecto.
        ref("upgrade_prepare_demo.mail_template_customer_broken"): {
            "active": False,
        },
        # Preservacion: una plantilla del cliente que renderiza queda activa.
        # Si se archivo, el script marca como rota una que anda.
        ref("upgrade_prepare_demo.mail_template_customer_healthy"): {
            "active": True,
        },
        # Falla solo con la etiqueta archivada: el error es del dato y no se
        # toca. Si se archivo, el script no probo con varios registros.
        ref("upgrade_prepare_demo.mail_template_customer_partial"): {
            "active": True,
        },
        # base/0.0.0/end-240-drop_foreign_model_mail_template_reports.py: el
        # reporte de usuarios se desvincula y el de contactos se queda. Siembra
        # en tests/pre_odu/mail/190_200/020-mail_template_foreign_reports.py.
        # Si sigue el de usuarios, el script no corrio; si falta el de
        # contactos, borro un par sano.
        ref("upgrade_prepare_demo.mail_template_foreign_report"): {
            "report_template_ids": [ref("upgrade_prepare_demo.report_partner_own_model")],
        },
    },
    "res.company": {
        # Uso un nivel automatico en los ultimos 180 dias (la factura sembrada): el
        # interruptor se prende. Si queda apagado, el script no leyo el uso del
        # respaldo y la compania deja de mandar los recordatorios que hoy manda.
        ref("base.main_company"): {
            "automatic_invoice_reminder": True,
        },
        # Su nivel automatico nunca se uso, porque esta detras de uno manual: el
        # interruptor queda apagado. Si se prende, empieza a salir un mail que hoy
        # no sale (el caso de UNIVERSIDAD FASTA en apromark).
        ref("upgrade_prepare_demo.company_followup_blocked"): {
            "automatic_invoice_reminder": False,
        },
        # Sucursal sin niveles propios, reclamada con los de la matriz: recibe el
        # interruptor de la matriz. Apagado, en 20 deja de reclamarse sin error.
        ref("upgrade_prepare_demo.company_followup_branch"): {
            "automatic_invoice_reminder": True,
        },
        # Uso en 180 dias solo un nivel manual: el interruptor queda apagado. Si se
        # prende, el script conto como automatico un uso manual.
        ref("upgrade_prepare_demo.company_followup_manual"): {
            "automatic_invoice_reminder": False,
        },
    },
    "account_followup.followup.line": {
        # Manual con mail, en una compania que pasa a automatico: solo actividad,
        # con el nombre que tenia en 19 de resumen. Si sigue mandando mail, ese
        # mail que hoy dispara una persona empieza a salir solo.
        ref("upgrade_prepare_demo.followup_main_manual_mail"): {
            "send_email": False,
            "create_activity": True,
            "activity_summary": "Aviso previo (seguimiento)",
            "activity_type_id": ref("mail.mail_activity_data_todo"),
        },
        # Manual con SMS, en una compania que pasa a automatico: solo actividad, y la
        # nota dice que hay que mandar el SMS (sin plantilla). Si sigue con el SMS,
        # empieza a salir solo; si la nota esta vacia, nadie sabe que mandar.
        ref("upgrade_prepare_demo.followup_main_manual_sms"): {
            "send_sms": False,
            "create_activity": True,
            "activity_summary": "Aviso por SMS (seguimiento)",
            "activity_note": "Mandar el SMS del recordatorio.",
        },
        # Preservacion: manual que ya creaba solo una actividad, con su resumen. Si
        # cambia el resumen o aparece una nota, el script lo trato como si mandara algo.
        ref("upgrade_prepare_demo.followup_main_activity"): {
            "send_email": False,
            "create_activity": True,
            "activity_summary": "Llamar al cliente",
            "activity_note": None,
        },
        # Manual con mail que ya agendaba su propia actividad («ALERTA», el +1 de
        # electricidadcanning), en una compania que pasa a automatico: deja el mail y
        # conserva su resumen. Si sigue mandando mail, empieza a salir solo; si el
        # resumen pasa a ser el nombre del nivel, el script piso el que habia.
        ref("upgrade_prepare_demo.followup_main_manual_mail_activity"): {
            "send_email": False,
            "create_activity": True,
            "activity_summary": "ALERTA",
        },
        # Preservacion: el nivel automatico sigue mandando su mail como antes.
        ref("upgrade_prepare_demo.followup_main_automatic"): {
            "send_email": True,
            "create_activity": False,
        },
        # Preservacion: manual sin medios queda como estaba (decision del 30/10).
        # Si aparece una actividad, el script convirtio un nivel que no mandaba nada.
        ref("upgrade_prepare_demo.followup_main_no_media"): {
            "send_email": False,
            "create_activity": False,
            "activity_summary": None,
        },
        # Preservacion: en una compania que queda apagada no se convierte nada. Si
        # pasa a actividad, el script miro el nivel y no el interruptor.
        ref("upgrade_prepare_demo.followup_blocked_manual_mail"): {
            "send_email": True,
            "create_activity": False,
        },
        # Preservacion: la compania solo manual sigue mandando su mail a mano. Si pasa
        # a actividad, el script convirtio niveles con el interruptor apagado.
        ref("upgrade_prepare_demo.followup_manual_mail"): {
            "send_email": True,
            "create_activity": False,
        },
    },
    "account.move": {
        # Factura de la sucursal en dos cuotas, que vencen el 15/01 y el 14/02, en
        # el nivel manual de 12 dias de la matriz. Vacia: el script no copio los
        # niveles a la sucursal o no paso sus apuntes al nivel copiado. 2026-02-26:
        # tomo la ultima cuota y no la primera.
        ref("upgrade_prepare_demo.followup_invoice_branch_installments"): {
            "last_auto_reminder": "2026-01-27",
        },
    },
    "product.template": {
        # Preservacion: un registro del cliente con su traduccion, sin .po. Si
        # cambia, el script piso algo que no tenia de donde recargar.
        ref("upgrade_prepare_demo.product_translated_by_hand"): {
            "name@es_AR": "Producto traducido a mano",
        },
    },
    "ir.ui.view": {
        # Estaba prendida antes de actualizar: end-180 la deprecia y end-185 la
        # tiene que dejar como estaba. Si llega con la key terminada en
        # "_depreciada" o archivada, end-185 no la puso de vuelta.
        ref("upgrade_prepare_demo.website_view_on"): {
            "key": "upgrade_prepare_demo.website_view_on",
            "active": True,
        },
        # Estaba apagada: recupera su key y sigue archivada. Si queda prendida,
        # end-185 leyo mal el estado viejo; si queda con la key depreciada, deja
        # de pisar a la generica y la version nueva prende la opcion sola.
        ref("upgrade_prepare_demo.website_view_off"): {
            "key": "upgrade_prepare_demo.website_view_off",
            "active": False,
        },
        # Preservacion: su key esta en IGNORE_KEYS de end-180, asi que nadie la
        # deprecia. Si cambia, end-180 dejo de respetar su lista.
        ref("upgrade_prepare_demo.website_view_ignored"): {
            "key": "website_sale.products_oe_structure_website_sale_products_1",
            "active": True,
        },
        # La copia de la lista de deseos: estaba apagada, asi que recupera su key y
        # sigue archivada, igual que website_view_off. Es la mitad "vista" del caso;
        # la otra mitad la mira el website de abajo. En 20 website_sale_wishlist se
        # fusiona en website_sale y la key cambia de prefijo con el modulo.
        ref("upgrade_prepare_demo.website_view_wishlist"): {
            "key": "website_sale.add_to_wishlist",
            "active": False,
        },
    },
    "website": {
        # La lista de deseos estaba apagada en la base vieja: end-185 le saca las dos
        # clases de la opcion y deja el resto como estaba. Si quedan, la opcion se
        # prende sola en 20, donde ya no depende de la vista; si el campo queda
        # vacio, el script saco de mas. En 20 el website por defecto es de base.
        ref("base.default_website"): {
            "shop_opt_products_design_classes": "o_wsale_products_opt_cc1",
        },
    },
    "res.partner": {
        # De base/0.0.0/end-230-fill_partner_country.py, sembrado por
        # tests/pre_odu/base/always/020-partners_without_country.py.
        # Consumidor final sin pais ni provincia: tiene que quedar en Argentina.
        # Si sigue vacio, Odoo no le aplica ninguna posicion fiscal y la factura
        # sale sin IVA.
        ref("upgrade_prepare_demo.partner_no_country_cf"): {
            "country_id": ref("base.ar"),
        },
        # Cliente del exterior: el script no puede saber su pais y no lo toca.
        # Si viene Argentina, se le cambio la posicion fiscal a un extranjero.
        ref("upgrade_prepare_demo.partner_no_country_ext"): {
            "country_id": None,
        },
        # Sin tipo de responsabilidad: el pais no le cambia nada y no se toca.
        ref("upgrade_prepare_demo.partner_no_country_no_resp"): {
            "country_id": None,
        },
        # Con provincia: Odoo ya toma el pais de la provincia y no se toca.
        ref("upgrade_prepare_demo.partner_no_country_with_state"): {
            "country_id": None,
        },
        # De base/0.0.0/end-230-followup_levels.py, sembrado por
        # tests/pre_odu/account_followup/190_200/010-followup_levels.py.
        # Preservacion: el contacto con recordatorios manuales sigue manual (lo
        # cuenta la customer note). Si pasa a automatico, empieza a recibir
        # recordatorios que hoy no recibe.
        ref("upgrade_prepare_demo.partner_followup_manual"): {
            "followup_reminder_type": "manual",
        },
    },
    # base/0.0.0/end-220-journal_book_groups_to_ledgers.py: pasa los grupos del
    # libro diario a Ledgers, con lo que respaldo antes del pase
    # scripts/pre_odoo/190_200/020-backup_journal_book_groups.py (siembra en
    # tests/pre_odu/account_journal_book_report/190_200/010-book_group_cases.py).
    # El Ledger nuevo no tiene xmlid: se lee desde el diario.
    "account.journal": {
        # Preservacion: el diario no tenia grupo del libro diario. Si queda con
        # un Ledger, el script se lo asigno sin grupo, o el pase a Odoo le dio
        # el Ledger sembrado que lo excluia.
        ref("upgrade_prepare_demo.journal_book_group_none"): {
            "journal_group_id": None,
        },
        # Grupo propio: recibe un Ledger nuevo con el nombre del grupo. Si esta
        # vacio, el script no corrio o no leyo el respaldo, y el libro diario
        # deja de resumir el diario por mes.
        ref("upgrade_prepare_demo.journal_book_group_sales"): {
            "journal_group_id.name": "Upgrade case book group",
        },
        # El grupo se llama como un Ledger que ya existia: recibe uno nuevo, con
        # sufijo. Sin sufijo, el script lo sumo a la contabilidad paralela del
        # Ledger del cliente.
        ref("upgrade_prepare_demo.journal_book_group_clash"): {
            "journal_group_id.name": "Upgrade case ledger clash (Libro diario)",
        },
    },
    "account.journal.group": {
        # Choque de nombre: un grupo se llama como este Ledger, que ya existia.
        # El script crea otro Ledger con sufijo y a este no lo toca. Si cambia
        # el nombre, el script reuso o renombro el Ledger del cliente.
        ref("upgrade_prepare_demo.ledger_book_group_clash"): {
            "name": "Upgrade case ledger clash",
        },
    },
    # base/0.0.0/end-220-account_groups_to_parent_accounts.py: 20 elimina account.group
    # y cada grupo pasa a ser una cuenta padre archivada, con el xmlid del grupo (respaldo
    # en scripts/pre_odoo/always/220-backup_account_groups.py). Companias de la base
    # canonica de 19: 7 Muebleria ARG (ar_ri) y 4 Muebleria ES (es_pymes).
    "account.account": {
        # Rama "grupo raiz": el grupo 1 Activo de ar_ri tiene que quedar como cuenta
        # archivada y sin padre. Si el ref falta, nadie convirtio los grupos; si
        # queda activa, se le pueden cargar asientos. El codigo no se declara: en 20
        # depende de la compania, y el check lee con la del usuario.
        company_ref(7, "account.account_group_activo"): {
            "active": False,
            "parent_id": None,
        },
        # Rama "grupo hijo": 1.1.1 Cajas y Bancos colgaba de 1.1 Activo Corriente.
        # Si el padre no es ese, la jerarquia se armo con otro criterio que el de
        # los grupos de 19.
        company_ref(7, "account.account_group_cajas_y_bancos"): {
            "active": False,
            "parent_id": company_ref(7, "account.account_group_activo_corriente"),
        },
        # Rama "cuenta comun": 1.1.3.01.010 Deudores por ventas estaba en el grupo
        # 1.1.3 Creditos por ventas. Tiene que colgar de esa cuenta padre y seguir
        # activa: si queda archivada, la compania no puede facturar.
        company_ref(7, "account.base_deudores_por_ventas"): {
            "active": True,
            "parent_id": company_ref(7, "account.account_group_creditos_por_ventas"),
        },
        # Rama "plan sin grupos en 20": es_pymes ya no trae grupos, asi que la cuenta
        # 572 sale solo del respaldo. Parte del grupo 572 dentro de 57.
        company_ref(4, "account.account_group_572"): {
            "active": False,
            "parent_id": company_ref(4, "account.account_group_57"),
        },
        # Cuenta comun de ese plan: 572000 Bancos estaba en el grupo 572. Si no
        # cuelga de ahi, el script ignoro los grupos de los planes que 20 no migra.
        company_ref(4, "account.account_common_572"): {
            "active": True,
            "parent_id": company_ref(4, "account.account_group_572"),
        },
    },
    "res.currency.rate": {
        # Parte del 09/03. Si queda en el 09, el script no corrio y en 20 la
        # cotizacion rige desde el 10 en vez del 09.
        ref("upgrade_prepare_demo.rate_one_day_back_company_09"): {
            "name": "2001-03-08",
        },
        # Parte del 10/03, con el 09 ocupado por la otra. Si el -u corta por la
        # unique, el script movio fila por fila sin el paso intermedio.
        ref("upgrade_prepare_demo.rate_one_day_back_company_10"): {
            "name": "2001-03-09",
        },
        # Sin company, parte del 10/03/1990. Si queda en el 10, el script solo movio
        # las cotizaciones de las companies.
        ref("upgrade_prepare_demo.rate_one_day_back_no_company_10"): {
            "name": "1990-03-09",
        },
    },
    "account.payment.method.line": {
        # Banco sin ninguna cuenta: las dos lineas reciben la Outstanding nueva del
        # diario. Si quedan vacias, el script no corrio o no miro los bancos; los
        # pagos de ese diario se registran sin asiento.
        ref("upgrade_prepare_demo.payment_accounts_bank_manual_in"): {
            "payment_account_id.name": "Outstanding Upgrade case payment accounts bank",
        },
        ref("upgrade_prepare_demo.payment_accounts_bank_manual_out"): {
            "payment_account_id.name": "Outstanding Upgrade case payment accounts bank",
        },
        # Caja sin ninguna cuenta: las lineas usan la cuenta por defecto del diario.
        # Si es otra, el script trato la caja como un banco.
        ref("upgrade_prepare_demo.payment_accounts_cash_manual_in"): {
            "payment_account_id": ref("upgrade_prepare_demo.payment_accounts_cash_default"),
        },
        ref("upgrade_prepare_demo.payment_accounts_cash_manual_out"): {
            "payment_account_id": ref("upgrade_prepare_demo.payment_accounts_cash_default"),
        },
        # Preservacion: la manual de entrada ya tenia cuenta. Si cambia, el script
        # piso una cuenta que el cliente habia elegido.
        ref("upgrade_prepare_demo.payment_accounts_bank_manual_manual_in"): {
            "payment_account_id": ref("upgrade_prepare_demo.payment_accounts_manual"),
        },
        # La manual de salida no tenia: toma la de la otra linea del diario. Si
        # recibe una Outstanding nueva, el script no miro las lineas con cuenta.
        ref("upgrade_prepare_demo.payment_accounts_bank_manual_manual_out"): {
            "payment_account_id": ref("upgrade_prepare_demo.payment_accounts_manual"),
        },
    },
}

# Los scripts de base/0.0.0 corren en todos los saltos: este EXPECTED verifica
# los de SCRIPTS, y el resto queda en NO_CHECK con su motivo.
SCRIPTS = [
    "end-110-reload_translations.py",
    "end-185-restore_website_custom_views.py",
    "end-220-account_groups_to_parent_accounts.py",
    "end-220-clean_broken_filters.py",
    "end-220-journal_book_groups_to_ledgers.py",
    "end-230-fill_partner_country.py",
    "end-230-followup_levels.py",
    "end-240-drop_foreign_model_mail_template_reports.py",
    "end-260-payment_method_line_accounts.py",
]

IN_MEMORY = "Parchea un metodo en memoria mientras corre el -u: no deja nada en la base para verificar."
ONLY_WARNS = "Solo avisa en el log: no cambia datos."
GONE = "Borra un registro, y el check no puede declarar una ausencia: lo cubre su test en modules/base/tests/."
PENDING = "Pendiente: es de antes de la regla del ADR 0037 de actua-20, falta escribirle el check."
AN_ABSENCE = (
    "Lo que hay que verificar es que un registro NO este, y este carril no declara una ausencia "
    "(tests/post_odu/README.md). Lo cubre el test de modules/base/tests/"
    "test_new_database_upgrade_lines.py, que corre el script contra su propia base. Para traerlo "
    "aca habria que sembrar un xmlid en cada item del menu de un sitio y declarar el conjunto "
    "child_id del menu raiz, y antes confirmar que la base canonica tiene website instalado."
)
CUSTOMER_NOTE = (
    "No cambia datos: avisa en el log y deja los valores que renderiza la customer note con "
    "add_customer_note. Este carril verifica el estado de los modelos, no esa tabla: lo cubre su "
    "test de modules/base/tests/test_document_journals_without_vat.py."
)
TASK_FOR_PROVIDER = (
    "No cambia datos: lee y renderiza, y deja un aviso y una fila para que el proveedor cree una tarea "
    "(create_record_provider). Un EXPECTED declara el valor de un registro y no puede decir eso. Lo cubre "
    "su test de modules/base/tests/test_check_preprinted_remito_templates.py."
)

NO_CHECK = {
    "end-020-restore_active_crons.py": PENDING,
    "end-030-restore_manual_related_fields.py": PENDING,
    "end-040-drop_generated_manual_field_xmlids.py": PENDING,
    "end-050-repoint_invoice_lines_analysis_action.py": PENDING,
    "end-060-check_credit_card_journals.py": ONLY_WARNS,
    "end-070-restore_dashboard_groups.py": PENDING,
    "end-080-restore_website_snippet_views.py": PENDING,
    "end-090-drop_upgrade_test_ribbon.py": PENDING,
    "end-100-drop_upgrade_view_copies.py": PENDING,
    "end-120-support_users_all_companies.py": PENDING,
    "end-130-check_orphan_activities.py": ONLY_WARNS,
    "end-140-fix_partner_timezones.py": PENDING,
    "end-150-unify_reconcile_model_labels.py": PENDING,
    "end-160-deactivate_problem_views.py": PENDING,
    "end-170-drop_dashboard_custom_views.py": PENDING,
    "end-180-deprecate_website_custom_views.py": PENDING,
    "end-190-drop_new_website_menus.py": AN_ABSENCE,
    "end-200-replace_success_upgrade_message.py": PENDING,
    "end-210-check_personalizations.py": PENDING,
    "end-230-drop_variant_preselect_parameter.py": GONE,
    "end-250-check_document_journals_without_vat.py": CUSTOMER_NOTE,
    "end-250-check_partner_state_fields.py": ONLY_WARNS,
    "end-250-check_preprinted_remito_templates.py": TASK_FOR_PROVIDER,
    "end-890-check_delayed_views.py": ONLY_WARNS,
    "end-900-uninstall_not_available_modules.py": PENDING,
    "post-01-modules-auto-discovery.py": PENDING,
    "pre-0-disable-check-company.py": IN_MEMORY,
    "pre-0-disable-check-views.py": IN_MEMORY,
    "pre-0-model-checks.py": IN_MEMORY,
}
