#!/usr/bin/env node
// Fails when a Playwright test under e2e/ is in no CI run (the `just test::pw::*`
// recipes playwright.yml calls) and is not listed in tests/playwright/cicd-exclusions.json.
// Its inputs must stay out of unit-tests.yml's paths-ignore.
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const frontend = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  '..',
);
const root = path.dirname(frontend);
const EXCLUSIONS_REL = 'tests/playwright/cicd-exclusions.json';
const PW_JUST_REL = 'just/test/pw.just';
const WORKFLOW_REL = '.github/workflows/playwright.yml';

function ciRuns() {
  const recipes = new Set();
  const text = fs.readFileSync(path.join(root, WORKFLOW_REL), 'utf8');
  for (const m of text.matchAll(/just test::pw::([\w-]+)/g)) {
    recipes.add(m[1]);
  }
  const just = fs.readFileSync(path.join(root, PW_JUST_REL), 'utf8');
  const runs = [];
  for (const name of [...recipes].sort()) {
    const escaped = name.replace(/[-]/g, '\\-');
    const m = just.match(
      new RegExp(
        `^${escaped}(?:\\s[^\\n]*)?:\\n((?:[ \\t]+[^\\n]*\\n?)+)`,
        'm',
      ),
    );
    if (!m) throw new Error(`test::pw::${name} not found in ${PW_JUST_REL}`);
    const body = m[1];
    // Recipes that do not run Playwright, such as this check's own.
    if (!/\{\{\s*(pw|cicd)\s*\}\}|with-simulator/.test(body)) continue;
    const projects = [...body.matchAll(/--project=([\w-]+)/g)].map((x) => x[1]);
    if (projects.length === 0 || !body.includes('--no-deps')) {
      throw new Error(
        `test::pw::${name} has no --project/--no-deps; teach ${path.basename(
          fileURLToPath(import.meta.url),
        )} how CI selects its tests`,
      );
    }
    const grep = /\{\{\s*cicd\s*\}\}|--grep @cicd/.test(body) ? '@cicd' : null;
    runs.push({ name, projects, grep });
  }
  return runs;
}

function list(args) {
  const out = execFileSync(
    path.join(frontend, 'node_modules/.bin/playwright'),
    ['test', '--list', '--reporter=json', ...args],
    {
      cwd: frontend,
      // --list loads the config, which resolves a base URL; nothing is fetched.
      env: {
        ...process.env,
        DF_BASE_URL: 'https://localhost',
        DF_BASE_URL_SOURCE: 'runner',
      },
      encoding: 'utf8',
      maxBuffer: 512 * 1024 * 1024,
      stdio: ['ignore', 'pipe', 'inherit'],
    },
  );
  const tests = [];
  const walk = (suite, titles) => {
    for (const spec of suite.specs ?? []) {
      const title = [...titles, spec.title].join(' › ');
      for (const t of spec.tests) {
        tests.push({
          project: t.projectName,
          file: spec.file,
          title,
          skipped: t.expectedStatus === 'skipped',
        });
      }
    }
    for (const child of suite.suites ?? []) {
      walk(child, [...titles, child.title]);
    }
  };
  for (const fileSuite of JSON.parse(out).suites) walk(fileSuite, []);
  return tests;
}

const key = (t) => `${t.project}\0${t.file}\0${t.title}`;

const runs = ciRuns();
const covered = new Set();
for (const run of runs) {
  const args = [...run.projects.map((p) => `--project=${p}`), '--no-deps'];
  if (run.grep) args.push('--grep', run.grep);
  for (const t of list(args)) covered.add(key(t));
}

// Statically skipped tests (test.skip / describe.skip) run nowhere; that is not a tag problem.
const uncovered = list(['--no-deps']).filter(
  (t) => t.file.startsWith('e2e/') && !t.skipped && !covered.has(key(t)),
);

const exclusions = JSON.parse(
  fs.readFileSync(path.join(frontend, EXCLUSIONS_REL), 'utf8'),
);
const errors = [];
// An entry covers a whole file, or only the tests in `titles` ("Describe › test").
const usedTitles = exclusions.map(() => new Set());
const missing = new Map();
for (const t of uncovered) {
  const i = exclusions.findIndex(
    (e) => e.file === t.file && (!e.titles || e.titles.includes(t.title)),
  );
  if (i >= 0) {
    usedTitles[i].add(t.title);
    continue;
  }
  const titles = missing.get(t.file) ?? new Set();
  titles.add(`${t.title} [${t.project}]`);
  missing.set(t.file, titles);
}
for (const [file, titles] of [...missing].sort()) {
  errors.push(`${file}\n${[...titles].map((s) => `    ${s}`).join('\n')}`);
}
exclusions.forEach((e, i) => {
  if (!e.reason?.trim()) {
    errors.push(`${EXCLUSIONS_REL}: entry for ${e.file} has no reason`);
    return;
  }
  // Warnings, so a PR that tags an excluded spec does not break another branch.
  const stale = e.titles
    ? e.titles.filter((title) => !usedTitles[i].has(title))
    : usedTitles[i].size
      ? []
      : [null];
  for (const title of stale) {
    console.warn(
      `warning: ${EXCLUSIONS_REL}: ${e.file}${
        title ? ` › ${title}` : ''
      } excludes nothing CI skips; remove it`,
    );
  }
});

if (errors.length) {
  console.error(
    `These e2e tests run in no CI job (${runs
      .map((r) => `test::pw::${r.name}`)
      .join(', ')}).\n` +
      `Put @cicd in the test or describe title, or list them in ${EXCLUSIONS_REL} with a reason:\n\n` +
      errors.join('\n'),
  );
  process.exit(1);
}
console.log(
  `cicd coverage: every e2e test runs in CI or is excluded (${exclusions.length} exclusions, ${runs.length} CI recipes)`,
);
