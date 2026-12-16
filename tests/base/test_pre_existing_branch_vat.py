#!/usr/bin/env python3
"""fill_pre_existing_branch_vat of modules/base/19.0.0.0/end-migration.py, without Odoo.

The function is taken out of the script with ast and run over fake companies,
so each branch of the decision is checked on its own: the declarative check of
runbot cannot seed a branch that invoiced with an ARCA certificate.

Run by hand, this repo has no test runner:

    python3 tests/base/test_pre_existing_branch_vat.py
"""

import ast
import contextlib
import logging
import os
import re
import unittest

PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "..",
    "..",
    "modules",
    "base",
    "19.0.0.0",
    "end-migration.py",
)

POLICY = "fiscalyear_last_month"


class FakePartner:
    def __init__(self, vat, id_type=None, fail=False):
        self.vat = vat
        self.l10n_latam_identification_type_id = FakeIdType(id_type)
        self.notes = []
        self.fail = fail

    def write(self, vals):
        if self.fail:
            raise ValueError("invalid VAT")
        self.vat = vals["vat"]
        self.l10n_latam_identification_type_id = FakeIdType(
            vals.get("l10n_latam_identification_type_id")
        )

    def message_post(self, body, subtype_xmlid):
        assert subtype_xmlid == "mail.mt_note"
        self.notes.append(body)


class FakeIdType:
    def __init__(self, id_):
        self.id = id_


class FakeCompany:
    def __init__(self, cid, name, vat=None, parent=None, invoiced=False, policy=12, **kw):
        self.id = cid
        self.name = name
        self.partner_id = FakePartner(vat, kw.get("id_type"), kw.get("fail", False))
        self.parent_id = parent
        self.invoiced = invoiced
        self.fiscalyear_last_month = policy

    @property
    def vat(self):
        return self.partner_id.vat

    def __getitem__(self, fname):
        return getattr(self, fname)

    def depth(self):
        return 0 if not self.parent_id else 1 + self.parent_id.depth()


class FakeModel:
    def __init__(self, fields=(), companies=()):
        self._fields = dict.fromkeys(fields)
        self.companies = list(companies)

    def search(self, domain, order=None):
        skip = next(v for f, _, v in domain if f == "id")
        found = [c for c in self.companies if c.parent_id and c.id not in skip]
        assert order == "parent_path"
        return sorted(found, key=FakeCompany.depth)


class FakeCr:
    @contextlib.contextmanager
    def savepoint(self):
        yield


class FakeEnv:
    def __init__(self, companies, latam=True):
        self.cr = FakeCr()
        self.models = {
            "account.journal": FakeModel(["l10n_latam_use_documents"] if latam else []),
            "res.partner": FakeModel(["l10n_latam_identification_type_id"]),
            "res.company": FakeModel(companies=companies),
        }

    def __getitem__(self, model):
        return self.models[model]


def load():
    with open(PATH) as f:
        tree = ast.parse(f.read())
    names = {"fill_pre_existing_branch_vat", "_normalized_vat"}
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    namespace = {
        "re": re,
        "_logger": logging.getLogger("test"),
        "_branch_has_invoiced": lambda env, company: company.invoiced,
        "_branch_accounting_policy_fields": lambda cr, env: [POLICY],
    }
    exec(compile(ast.Module(nodes, []), PATH, "exec"), namespace)
    return namespace["fill_pre_existing_branch_vat"]


class TestPreExistingBranchVat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fill = staticmethod(load())

    def setUp(self):
        self.parent = FakeCompany(1, "Padre", vat="30-71429569-8", id_type=4)

    def run_fill(self, *branches, skip=(), latam=True):
        self.fill(FakeEnv([self.parent, *branches], latam=latam), skip)

    def test_a_branch_that_invoiced_gets_the_parent_vat(self):
        # The case of the task: up to 18 it was in the parent's VAT books
        branch = FakeCompany(2, "Rosario", parent=self.parent, invoiced=True)
        self.run_fill(branch)
        self.assertEqual(branch.vat, "30-71429569-8")
        self.assertEqual(branch.partner_id.l10n_latam_identification_type_id.id, 4)
        self.assertEqual(len(branch.partner_id.notes), 1)
        self.assertIn("VAT 30-71429569-8 set", branch.partner_id.notes[0])

    def test_an_auxiliary_branch_keeps_no_vat_and_no_note(self):
        branch = FakeCompany(2, "Auxiliar", parent=self.parent)
        self.run_fill(branch)
        self.assertIsNone(branch.vat)
        self.assertEqual(branch.partner_id.notes, [])

    def test_a_branch_with_another_policy_keeps_no_vat(self):
        # Giving it the VAT would make account_ux reject its next write
        branch = FakeCompany(2, "Rosario", parent=self.parent, invoiced=True, policy=6)
        self.run_fill(branch)
        self.assertIsNone(branch.vat)
        self.assertIn("accounting policy differs", branch.partner_id.notes[0])

    def test_the_vat_is_not_taken_across_a_parent_without_one(self):
        # Padre (VAT) -> Intermedia (no VAT, auxiliary) -> Rosario (invoiced):
        # taking the VAT of Padre would break the chain of the legal entity
        middle = FakeCompany(2, "Intermedia", parent=self.parent)
        branch = FakeCompany(3, "Rosario", parent=middle, invoiced=True)
        self.run_fill(branch, middle)
        self.assertIsNone(middle.vat)
        self.assertIsNone(branch.vat)
        self.assertIn("parent has no VAT either", branch.partner_id.notes[0])

    def test_the_vat_goes_down_the_tree(self):
        # Listed bottom up on purpose: the function has to go top down
        middle = FakeCompany(2, "Intermedia", parent=self.parent, invoiced=True)
        branch = FakeCompany(3, "Rosario", parent=middle, invoiced=True)
        self.run_fill(branch, middle)
        self.assertEqual(middle.vat, "30-71429569-8")
        self.assertEqual(branch.vat, "30-71429569-8")

    def test_an_own_vat_or_slash_is_kept(self):
        own = FakeCompany(2, "Servicios", vat="30-71000000-1", parent=self.parent, invoiced=True)
        slash = FakeCompany(3, "Exenta", vat="/", parent=self.parent, invoiced=True)
        self.run_fill(own, slash)
        self.assertEqual(own.vat, "30-71000000-1")
        self.assertEqual(slash.vat, "/")
        self.assertEqual(own.partner_id.notes + slash.partner_id.notes, [])

    def test_the_merged_companies_are_left_to_the_merge(self):
        branch = FakeCompany(2, "Fusionada", parent=self.parent, invoiced=True)
        self.run_fill(branch, skip={2})
        self.assertIsNone(branch.vat)

    def test_a_write_that_fails_is_said_and_does_not_stop_the_rest(self):
        broken = FakeCompany(2, "Rota", parent=self.parent, invoiced=True, fail=True)
        branch = FakeCompany(3, "Rosario", parent=self.parent, invoiced=True)
        self.run_fill(broken, branch)
        self.assertIsNone(broken.vat)
        self.assertIn("could not be set", broken.partner_id.notes[0])
        self.assertEqual(branch.vat, "30-71429569-8")

    def test_a_second_run_changes_nothing(self):
        branch = FakeCompany(2, "Rosario", parent=self.parent, invoiced=True)
        self.run_fill(branch)
        self.run_fill(branch)
        self.assertEqual(len(branch.partner_id.notes), 1)

    def test_without_fiscal_documents_nothing_is_touched(self):
        branch = FakeCompany(2, "Rosario", parent=self.parent, invoiced=True)
        self.run_fill(branch, latam=False)
        self.assertIsNone(branch.vat)


if __name__ == "__main__":
    unittest.main()
