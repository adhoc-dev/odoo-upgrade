// Decides whether a PR has the approval of the owners of every file it touches, following
// .github/CODEOWNERS (official syntax): a file without owner needs no approval. Pure
// functions are exported for the tests; `run` is the entry point used by actions/github-script.

const fs = require('node:fs');

function patternToRegex(pattern) {
  let p = pattern;
  const anchored = p.startsWith('/') || p.slice(0, -1).includes('/');
  p = p.replace(/^\//, '');
  const dirOnly = p.endsWith('/');
  p = p.replace(/\/$/, '');
  let re = '';
  for (let i = 0; i < p.length; i++) {
    const c = p[i];
    if (c === '*' && p[i + 1] === '*') {
      if (p[i + 2] === '/') {
        re += '(?:.*/)?';
        i += 2;
      } else {
        re += '.*';
        i += 1;
      }
    } else if (c === '*') {
      re += '[^/]*';
    } else if (c === '?') {
      re += '[^/]';
    } else {
      re += c.replace(/[.+^${}()|[\]\\]/g, '\\$&');
    }
  }
  const prefix = anchored ? '^' : '^(?:.*/)?';
  // A pattern matches the path itself or anything below it; a trailing "/" only below it.
  const suffix = dirOnly ? '/.*$' : '(?:/.*)?$';
  return new RegExp(prefix + re + suffix);
}

// Teams and emails stay as owners: they never match a login, so their files fail closed.
function parseCodeowners(text) {
  const rules = [];
  for (const raw of text.split('\n')) {
    const line = raw.replace(/\s+#.*$/, '').trim();
    if (!line || line.startsWith('#')) continue;
    const [pattern, ...owners] = line.split(/\s+/);
    rules.push({ pattern, regex: patternToRegex(pattern), owners: owners.map((o) => o.replace(/^@/, '').toLowerCase()) });
  }
  return rules;
}

// Last matching rule wins, as in GitHub.
function ruleFor(rules, path) {
  let match = null;
  for (const rule of rules) {
    if (rule.regex.test(path)) match = rule;
  }
  return match;
}

// Approvers of the current head: whoever's latest review is an approval of the head commit.
// A push after the approval needs a new one; a later "request changes" or a dismissal revokes it.
function approvers({ reviews, headSha }) {
  const lastReview = new Map();
  for (const r of reviews) {
    if (!r.user || r.state === 'COMMENTED' || r.state === 'PENDING') continue;
    lastReview.set(r.user.login.toLowerCase(), r);
  }
  const result = new Set();
  for (const [login, r] of lastReview) {
    if (r.state === 'APPROVED' && r.commit_id === headSha) result.add(login);
  }
  return result;
}

// The rules still missing an approval, with their files. An owner who opens the PR approves
// their own files: GitHub won't let them approve it.
function evaluate({ rules, files, approved, author }) {
  approved = new Set([...approved, author.toLowerCase()]);
  const missing = new Map();
  let owned = false;
  for (const path of files) {
    const rule = ruleFor(rules, path);
    if (!rule?.owners.length) continue;
    owned = true;
    if (rule.owners.some((o) => approved.has(o))) continue;
    if (!missing.has(rule)) missing.set(rule, { pattern: rule.pattern, owners: rule.owners, files: [] });
    missing.get(rule).files.push(path);
  }
  return { missing: [...missing.values()], owned };
}

const at = (owners) => owners.map((o) => '@' + o).join(' ');

// A commit status description is cut at 140 characters: list what fits and count the rest.
function fit(prefix, parts) {
  let text = prefix;
  for (let i = 0; i < parts.length; i++) {
    const next = (i ? ', ' : '') + parts[i];
    const rest = parts.length - i - 1;
    const tail = rest ? ` y ${rest} más` : '';
    if ((text + next + tail).length > 140) return `${text.trimEnd()} y ${parts.length - i} más`.slice(0, 140);
    text += next;
  }
  return text.slice(0, 140);
}

function describe({ missing, owned }) {
  if (!owned) return { state: 'success', description: 'Sin cambios en rutas con dueño: no pide aprobación.' };
  if (missing.length) {
    return { state: 'failure', description: fit('Falta aprobar: ', missing.map((m) => `${m.pattern} (${at(m.owners)})`)) };
  }
  return { state: 'success', description: 'Aprobado por los dueños.' };
}

async function run({ github, context, core }) {
  const { owner, repo } = context.repo;
  const number = context.payload.pull_request?.number;
  if (!number) return;
  const { data: pr } = await github.rest.pulls.get({ owner, repo, pull_number: number });
  if (pr.state !== 'open') return;

  // From the default branch checkout, so a PR is not judged by its own CODEOWNERS. Without
  // the file the job fails and posts nothing: empty rules would let every PR through.
  const rules = parseCodeowners(fs.readFileSync('.github/CODEOWNERS', 'utf8'));

  const files = (await github.paginate(github.rest.pulls.listFiles, { owner, repo, pull_number: number, per_page: 100 }))
    .flatMap((f) => (f.previous_filename ? [f.filename, f.previous_filename] : [f.filename]));
  const reviews = await github.paginate(github.rest.pulls.listReviews, { owner, repo, pull_number: number, per_page: 100 });

  const result = evaluate({ rules, files, approved: approvers({ reviews, headSha: pr.head.sha }), author: pr.user.login });
  const status = describe(result);

  for (const m of result.missing) core.info(`falta aprobar ${m.pattern}: ${at(m.owners)} (${m.files.join(', ')})`);
  if (result.missing.length) {
    await core.summary
      .addHeading('Falta aprobar', 3)
      .addTable([
        [{ data: 'Ruta', header: true }, { data: 'Pueden aprobar', header: true }, { data: 'Archivos', header: true }],
        ...result.missing.map((m) => [m.pattern, at(m.owners), m.files.join('<br>')]),
      ])
      .write();
  }
  await github.rest.repos.createCommitStatus({
    owner,
    repo,
    sha: pr.head.sha,
    state: status.state,
    context: 'ci/codeowners',
    description: status.description,
    target_url: `${context.serverUrl}/${owner}/${repo}/actions/runs/${context.runId}`,
  });
}

module.exports = { run, parseCodeowners, ruleFor, approvers, evaluate, describe };
