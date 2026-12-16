# Test declarativo de la migración 18->19 de l10n_ar_ux.
#
# CIT de ARBA con sucursales (l10n_ar_ux/19.0.1.0.0/end-migration.py). Desde 19 el CIT se
# busca subiendo por los padres de la misma entidad fiscal, nunca bajando (#76296):
#   padre sin CIT + sucursal del mismo CUIT con CIT  ->  la padre toma el de la sucursal
#   sucursal de otro CUIT con CIT                    ->  no se copia: es la clave de otro CUIT
#
# Solo se declara el estado esperado DESPUÉS del -u (ADR 0007). La base llega preparada por
# tests/pre_odu/base/180_190/050-pre_existing_branches.py.

EXPECTED = {
    "res.company": {
        # Rama "mismo CUIT": la padre llega sin CIT. Si queda vacía, las retenciones y
        # percepciones de ARBA de la entidad no pueden consultar el padrón. Si aparece
        # "CIT-OTRA-ENTIDAD", el script no está comparando el CUIT.
        ref("upgrade_prepare_demo.company_pre_existing_parent"): {
            "arba_cit": "CIT-SUCURSAL",
        },
        # Preservación: las sucursales conservan su clave. Si llegan vacías, el script la
        # movió en vez de copiarla.
        ref("upgrade_prepare_demo.company_pre_existing_same_vat"): {
            "arba_cit": "CIT-SUCURSAL",
        },
        ref("upgrade_prepare_demo.company_pre_existing_other_vat"): {
            "arba_cit": "CIT-OTRA-ENTIDAD",
        },
    },
}
