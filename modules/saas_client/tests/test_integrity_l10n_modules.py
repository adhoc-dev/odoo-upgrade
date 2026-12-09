from oba.integrity import IntegrityCase


class TestSaasClientL10nModules(IntegrityCase):
    """An upgrade must keep the saas_client_l10n modules the database had installed."""

    message = "Cambiaron los módulos saas_client_l10n instalados en la actualización"

    def invariant(self):
        self.env.cr.execute(
            """
            SELECT name
              FROM ir_module_module
             WHERE name LIKE %s
               AND state IN ('installed', 'to upgrade')
             ORDER BY name
            """,
            [r"saas\_client\_l10n\_%"],
        )
        return [name for (name,) in self.env.cr.fetchall()]
