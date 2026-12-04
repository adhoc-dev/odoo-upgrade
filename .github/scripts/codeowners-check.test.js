// Run with: node --test .github/scripts/codeowners-check.test.js
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const assert = require('node:assert');
const { parseCodeowners, ruleFor, approvers, evaluate, describe } = require('./codeowners-check.js');

const rules = parseCodeowners(`
# comment
/lib/ @cos @joz
/lib/oba/tests/ @nmr
*.sh @fas
/docs/**/guia.md @vib
/lib/sin_dueno.py
/lib/equipo/ @ingadhoc/upgrade
`);
const ownersFor = (r, p) => ruleFor(r, p)?.owners ?? [];
const check = (files, approved = [], author = 'x', r = rules) => describe(evaluate({ rules: r, files, approved: new Set(approved), author }));

test('patterns', () => {
  for (const [p, owners] of [
    ['lib/oba/gates.py', ['cos', 'joz']],
    ['lib/oba/tests/test_gates.py', ['nmr']],
    ['libs/oba/gates.py', []],
    ['modules/x/lib/oba/gates.py', []],
    ['lib/run.sh', ['fas']],
    ['docs/a/b/guia.md', ['vib']],
    ['docs/guia.md', ['vib']],
    ['lib/sin_dueno.py', []],
  ]) {
    assert.deepStrictEqual(ownersFor(rules, p), owners, p);
  }
});

test('only an approved review of the head commit counts', () => {
  const reviews = [
    { user: { login: 'A' }, state: 'APPROVED', commit_id: 'abc' },
    { user: { login: 'b' }, state: 'APPROVED', commit_id: 'old' },
    { user: { login: 'c' }, state: 'APPROVED', commit_id: 'abc' },
    { user: { login: 'c' }, state: 'CHANGES_REQUESTED', commit_id: 'abc' },
    { user: { login: 'd' }, state: 'APPROVED', commit_id: 'abc' },
    { user: { login: 'd' }, state: 'COMMENTED', commit_id: 'abc' },
    { user: { login: 'e' }, state: 'APPROVED', commit_id: 'abc' },
    { user: { login: 'e' }, state: 'DISMISSED', commit_id: 'abc' },
    { user: { login: 'f' }, state: 'COMMENTED', body: '@roboadhoc r+', commit_id: 'abc' },
  ];
  assert.deepStrictEqual([...approvers({ reviews, headSha: 'abc' })].sort(), ['a', 'd']);
});

test('only files with an owner ask for approval', () => {
  assert.deepStrictEqual(check(['modules/base/0.0.0/end-010-x.py', 'lib/sin_dueno.py', 'README.md']), {
    state: 'success',
    description: 'Sin cambios en rutas con dueño: no pide aprobación.',
  });
  assert.strictEqual(check(['lib/oba/gates.py'], [], 'x', []).state, 'success');
  const res = evaluate({ rules, files: ['README.md', 'lib/oba/gates.py'], approved: new Set(), author: 'x' });
  assert.deepStrictEqual(res.missing.flatMap((m) => m.files), ['lib/oba/gates.py']);
});

test('any owner approves; the author owns their files', () => {
  const files = ['lib/oba/gates.py', 'lib/oba/jump.py'];
  assert.deepStrictEqual(check(files, ['joz']), { state: 'success', description: 'Aprobado por los dueños.' });
  assert.strictEqual(check(files, ['nmr']).state, 'failure');
  assert.strictEqual(check(files, [], 'COS').state, 'success');
  const res = evaluate({ rules, files: [...files, 'lib/oba/tests/test_gates.py'], approved: new Set(), author: 'cos' });
  assert.deepStrictEqual(res.missing.flatMap((m) => m.files), ['lib/oba/tests/test_gates.py']);
});

test('a team owner never matches a login: its files fail closed', () => {
  assert.deepStrictEqual(check(['lib/equipo/a.py'], ['upgrade']), {
    state: 'failure',
    description: 'Falta aprobar: /lib/equipo/ (@ingadhoc/upgrade)',
  });
});

test('the failure says which rule is missing and who can approve it', () => {
  const files = ['lib/oba/gates.py', 'lib/oba/jump.py', 'lib/oba/tests/test_gates.py'];
  assert.strictEqual(check(files).description, 'Falta aprobar: /lib/ (@cos @joz), /lib/oba/tests/ (@nmr)');
  assert.strictEqual(check(files, ['nmr']).description, 'Falta aprobar: /lib/ (@cos @joz)');
});

test('a long list fits in 140 characters and counts the rest', () => {
  const r = parseCodeowners(Array.from({ length: 12 }, (_, i) => `/lib/modulo-numero-${i}/ @dueno-${i}`).join('\n'));
  const files = Array.from({ length: 12 }, (_, i) => `lib/modulo-numero-${i}/x.py`);
  const { description } = check(files, [], 'x', r);
  assert.ok(description.length <= 140, description);
  assert.match(description, /^Falta aprobar: \/lib\/modulo-numero-0\/ \(@dueno-0\), .* y \d+ más$/);
});

test('the CODEOWNERS of this repo guards the library and the checks engine', () => {
  const repo = parseCodeowners(fs.readFileSync(path.join(__dirname, '..', 'CODEOWNERS'), 'utf8'));
  const owned = (p) => ownersFor(repo, p).length > 0;
  for (const p of [
    'lib/oba/gates.py',
    'lib/oba/tests/test_timing.py',
    'tests/post_odu/expected_lib.py',
  ]) {
    assert.ok(owned(p), p);
  }
  for (const p of [
    'modules/base/0.0.0/end-010-x.py',
    'modules/account/tests/expected_190.py',
    'scripts/pre_odoo/always/010-x.py',
    'tests/pre_odu/base/always/010-canary.py',
    'tests/base/test_end_migration_helpers.py',
    '.github/workflows/layout.yml',
    '.github/CODEOWNERS',
    'README.md',
  ]) {
    assert.ok(!owned(p), p);
  }
});
