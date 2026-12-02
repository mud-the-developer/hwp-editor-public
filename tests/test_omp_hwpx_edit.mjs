import assert from 'node:assert/strict';
import test from 'node:test';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import register from '../native/HWPReview.Native/Bridge/omp-hwpx-edit.mjs';

const sha = 'a'.repeat(64);
const sourceSha = 'b'.repeat(64);

function registered(t, responseScript) {
  const cwd = mkdtempSync(join(tmpdir(), '한글 & ! 작업 '));
  t.after(() => rmSync(cwd, { recursive: true }));
  const previous = process.env.HWP_REVIEW_HWPX_ARGV;
  process.env.HWP_REVIEW_HWPX_ARGV = JSON.stringify([process.execPath, '-e', responseScript, '--']);
  const schema = { min: () => schema, describe: () => schema, optional: () => schema };
  let definition;
  try {
    register({ zod: { string: () => schema, object: () => ({ strict: () => schema }) },
      registerTool(tool) { assert.equal(definition, undefined); definition = tool; } });
  } finally {
    if (previous === undefined) delete process.env.HWP_REVIEW_HWPX_ARGV;
    else process.env.HWP_REVIEW_HWPX_ARGV = previous;
  }
  assert.equal(definition.name, 'hwpx_edit');
  assert.equal(definition.approval, 'write');
  return { cwd, execute: (args, signal) => definition.execute('test', args, signal, undefined, { cwd }) };
}

test('one argv element per field; exit and receipt hashes survive the adapter', async t => {
  const { cwd, execute } = registered(t, `console.log(JSON.stringify({ok:true,path:process.cwd(),sha256:'${sha}',source_sha256:'${sourceSha}',argv:process.argv.slice(1)}));`);
  const args = { file: '-문서 & % !.hwpx', find: '', replace: '-한글 " & $ ! %', output: '-새 문서.hwpx' };
  const result = await execute(args);
  assert.equal(result.details.exit, 0);
  assert.equal(result.details.stderr, '');
  const body = JSON.parse(result.content[0].text);
  assert.equal(body.path, cwd);
  assert.equal(body.sha256, sha);
  assert.equal(body.source_sha256, sourceSha);
  assert.deepEqual(body.argv, Object.entries(args).map(([name, value]) => `--${name === 'file' ? 'hwpx-edit' : name}=${value}`));
});

test('nonzero CLI refusal is surfaced; no fallback', async t => {
  const { execute } = registered(t, `console.error(JSON.stringify({ok:false,error:'미지원 문서'})); process.exitCode=1;`);
  await assert.rejects(execute({ file: 'toy.hwpx', find: '-원본', replace: '-수정' }), /미지원 문서/);
});

test('zero exit without a hash receipt is not an acknowledged edit', async t => {
  const { execute } = registered(t, `console.log(JSON.stringify({ok:true,path:'toy.hwpx'}));`);
  await assert.rejects(execute({ file: 'toy.hwpx', find: 'old', replace: 'new' }), /확인|일치/);
});
