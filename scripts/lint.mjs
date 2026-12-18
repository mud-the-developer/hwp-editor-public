// Local source checks only. Never opens a document or calls approval/native apply.
import { ESLint } from 'eslint';
import { existsSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

export const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
export const python = join(root, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');

export function browserScript(html) {
  // Keep original HTML line/column offsets; never execute extracted document code.
  const open = /<script(?=[\t\n\f\r />])/gi;
  const close = /<\/script(?=[\t\n\f\r />])/gi;
  const attribute = /[\t\n\f\r ]+([^\t\n\f\r "'<>/=`]+)(?:[\t\n\f\r ]*=[\t\n\f\r ]*(?:"([^"]*)"|'([^']*)'|([^\t\n\f\r "'<>=`]+)))?/y;
  const end = /[\t\n\f\r ]*>/y;
  const chunks = [];
  let cursor = 0;
  while (open.exec(html)) {
    let kind = '', offset = open.lastIndex;
    const names = new Set();
    for (;;) {
      end.lastIndex = attribute.lastIndex = offset;
      if (end.test(html)) break;
      const attr = attribute.exec(html);
      if (!attr) throw new Error('Unsupported review script attributes.');
      const name = attr[1].toLowerCase();
      if (names.has(name)) throw new Error('Unsupported duplicate review script attribute.');
      names.add(name);
      if (name === 'type') kind = (attr[2] ?? attr[3] ?? attr[4] ?? '').toLowerCase();
      offset = attribute.lastIndex;
    }
    const start = end.lastIndex;
    close.lastIndex = start;
    const closing = close.exec(html);
    end.lastIndex = close.lastIndex;
    if (!closing || !end.test(html)) throw new Error('Unsupported or missing review script closing tag.');
    open.lastIndex = end.lastIndex;
    if (names.has('src')) throw new Error('External review scripts need explicit local lint coverage.');
    if (kind === 'application/json' || kind === 'application/ld+json') continue;
    if (kind && kind !== 'text/javascript' && kind !== 'application/javascript') {
      throw new Error('Unsupported review script type; update lint coverage explicitly: ' + kind);
    }
    chunks.push(html.slice(cursor, start).replace(/[^\r\n]/g, ' '), html.slice(start, closing.index));
    cursor = closing.index;
  }
  if (!chunks.length) throw new Error('No executable review script found; cannot claim browser lint passed.');
  chunks.push(html.slice(cursor).replace(/[^\r\n]/g, ' '));
  return chunks.join('');
}

export function run(command, args, timeout = 180000) {
  const result = spawnSync(command, args, { cwd: root, stdio: 'inherit', windowsHide: true, timeout });
  if (result.error) { console.error(result.error.message); return 1; }
  return result.status ?? 1;
}

export async function lint() {
  if (!existsSync(python)) throw new Error('Create the project .venv and install requirements-dev.txt first.');
  const sourceDirs = ['scripts', 'tests', '.agents/skills/hwpx-edit/scripts'];
  if (run(python, ['-X', 'utf8', '-m', 'ruff', 'check', ...sourceDirs])) return 1;
  if (run(python, ['-X', 'utf8', 'scripts/hwp_safety_lint.py', ...sourceDirs])) return 1;
  const engine = new ESLint({ cwd: root, overrideConfigFile: join(root, 'eslint.config.mjs') });
  const results = await engine.lintFiles([
    'eslint.config.mjs',
    'scripts/**/*.mjs',
    'tests/**/*.mjs',
    '.agents/skills/*/scripts/*.mjs',
    'gui/*.{js,mjs}',
    'native/HWPReview.Native/Bridge/*.mjs',
    'native/HWPReview.Native/TerminalAssets/terminal.js',
    'native/HWPReview.Native/ViewerAssets/*.js',
  ]);
  const formatter = await engine.loadFormatter('stylish');
  const output = formatter.format(results);
  if (output) console.log(output);
  if (results.some(result => result.errorCount || result.warningCount)) return 1;
  console.log('PASS: Python correctness + Node/browser JavaScript + native WebView DOM safety lint');
  return 0;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try { process.exitCode = await lint(); }
  catch (error) { console.error(error.message); process.exitCode = 1; }
}
