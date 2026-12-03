import assert from 'node:assert/strict';
import test from 'node:test';
import { existsSync, mkdtempSync, readFileSync, realpathSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import registerNative from '../native/HWPReview.Native/Bridge/omp-hwpx-edit.mjs';
import registerStudio from '../scripts/hwp_studio_hwpx_edit.mjs';

const sha = 'a'.repeat(64);
const sourceSha = 'b'.repeat(64);

function registered(t, responseScript, studio = false) {
  const cwd = realpathSync(mkdtempSync(join(tmpdir(), '한글 & ! 작업 ')));
  t.after(() => rmSync(cwd, { recursive: true }));
  const argvKey = studio ? 'HWP_STUDIO_HWPX_CLI' : 'HWP_REVIEW_HWPX_ARGV';
  const previous = process.env[argvKey];
  const previousWorkspace = process.env.HWP_STUDIO_WORKSPACE;
  if (studio) process.env.HWP_STUDIO_WORKSPACE = cwd;
  const marker = join(cwd, 'cli-spawned');
  process.env[argvKey] = JSON.stringify([process.execPath, '-e',
    `require('node:fs').appendFileSync(${JSON.stringify(marker)}, JSON.stringify(process.argv.slice(1)) + '\\n');\n${responseScript}`, '--']);
  const schema = { min: () => schema, describe: () => schema, optional: () => schema };
  let definition;
  try {
    const register = studio ? registerStudio : registerNative;
    register({ zod: { string: () => schema, object: () => ({ strict: () => schema }) },
      registerTool(tool) { assert.equal(definition, undefined); definition = tool; } });
  } finally {
    if (previous === undefined) delete process.env[argvKey];
    else process.env[argvKey] = previous;
    if (previousWorkspace === undefined) delete process.env.HWP_STUDIO_WORKSPACE;
    else process.env.HWP_STUDIO_WORKSPACE = previousWorkspace;
  }
  assert.equal(definition.name, 'hwpx_edit');
  assert.equal(definition.approval, 'write');
  return { cwd, spawned: () => existsSync(marker),
    invocations: () => existsSync(marker) ? readFileSync(marker, 'utf8').trimEnd().split('\n').map(line => JSON.parse(line)) : [],
    execute: (args, signal, context) => definition.execute('test', args, signal, undefined, { cwd, ...context }) };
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

const target = { file: '-문서 & $ ! %.hwpx', find: '-이전 " & $ ! %', replace: '-다음 " & $ ! %' };
const outputFile = '-새 문서 & %.hwpx';
const defaultCopy = '-문서 & $ ! %-수정.hwpx';
const before = `문장 시작 ${target.find} 문장 끝`;
const after = `문장 시작 ${target.replace} 문장 끝`;
const approve = '이 변경 한 번 적용';
const refusalRecord = JSON.stringify({ error: `문서 오류 "${before}" \\ ${after}`, written: false, ok: false });
const refuse = `console.error(${JSON.stringify(refusalRecord)});`;

function studioResponse(preview = 'console.log(JSON.stringify(result));', edit = preview) {
  return `
    const args = process.argv.slice(1);
    const operation = args[2];
    const written = operation === 'edit';
    const output = args.find(arg => arg.startsWith('--output='));
    const path = require('node:path').resolve(process.cwd(), written && output ? output.slice(9) : args.at(-1));
    const result = {ok:true, command:operation, written, path, sha256:'${sha}', source_sha256:'${sourceSha}'};
    if (operation === 'preview') {
      Object.assign(result, {before:${JSON.stringify(before)}, after:${JSON.stringify(after)}});
      ${preview}
    } else if (written) {
      ${edit}
    } else {
      process.exitCode = 2;
    }
  `;
}

function commandArgs(cwd, operation, output) {
  const args = ['--workspace', cwd, operation, `--find=${target.find}`, `--replace=${target.replace}`];
  if (operation === 'edit') args.push(`--expect-sha256=${sourceSha}`, `--expect-result-sha256=${sha}`,
    `--output=${output ?? defaultCopy}`);
  return [...args, '--', target.file];
}

test('Studio reviews the actual before/after; a grant applies only to the invocation', async t => {
  const { cwd, execute, invocations } = registered(t, studioResponse(), true);
  const pending = [undefined, outputFile, undefined];
  const controller = new AbortController();
  const context = { cwd: join(cwd, 'untrusted context cwd'), hasUI: true, ui: { async select(title, choices, { signal }) {
    const output = pending.shift();
    const expected = { file: resolve(cwd, target.file), output: resolve(cwd, output ?? defaultCopy),
      find: before, replace: after };
    assert.equal(title, `HWP Studio · HWPX 편집 확인\n${JSON.stringify(expected)}`);
    assert.deepEqual(choices, [approve, '거부']);
    assert.equal(signal, controller.signal);
    assert.equal(invocations().length, (2 - pending.length) * 2 + 1);
    assert.deepEqual(invocations().at(-1), commandArgs(cwd, 'preview'));
    return pending.length ? approve : '거부';
  } } };
  const expectedCalls = [];
  for (const output of [undefined, outputFile]) {
    const path = resolve(cwd, output ?? defaultCopy);
    const result = await execute({ ...target, output }, controller.signal, context);
    const receipt = { ok: true, command: 'edit', written: true, path, sha256: sha, source_sha256: sourceSha };
    assert.deepEqual(JSON.parse(result.content[0].text), receipt);
    assert.deepEqual(JSON.parse(result.details.stdout), receipt);
    assert.equal(result.details.stderr, '');
    expectedCalls.push(commandArgs(cwd, 'preview'), commandArgs(cwd, 'edit', output));
    assert.deepEqual(invocations(), expectedCalls);
  }
  await assert.rejects(execute(target, controller.signal, context), /승인되지/);
  assert.equal(pending.length, 0);
  assert.deepEqual(invocations(), [...expectedCalls, commandArgs(cwd, 'preview')]);
});

test('Studio stops without running even preview if the UI is unavailable or already aborted', async t => {
  const { execute, spawned } = registered(t, studioResponse(), true);
  for (const context of [
    {},
    { hasUI: true },
    { hasUI: false, ui: { select: () => assert.fail('headless UI called') } },
  ]) {
    await assert.rejects(execute(target, undefined, context), /화면을 사용할 수 없어/);
    assert.equal(spawned(), false);
  }
  const controller = new AbortController();
  controller.abort();
  await assert.rejects(execute(target, controller.signal, { hasUI: true, ui: {
    select: () => assert.fail('aborted call showed UI'),
  } }), { name: 'AbortError' });
  assert.equal(spawned(), false);
});

test('Studio never runs edit for a declined, mistyped, cancelled or broken select', async t => {
  const { cwd, execute, invocations } = registered(t, studioResponse(), true);
  const previews = [];
  for (const answer of ['거부', undefined, 'Approve', `${approve} `]) {
    const context = { hasUI: true, ui: { select: () => answer } };
    await assert.rejects(execute(target, undefined, context), /승인되지/);
    previews.push(commandArgs(cwd, 'preview'));
    assert.deepEqual(invocations(), previews);
  }
  const controller = new AbortController();
  const context = { hasUI: true, ui: { async select() {
    controller.abort();
    return approve;
  } } };
  await assert.rejects(execute(target, controller.signal, context), { name: 'AbortError' });
  previews.push(commandArgs(cwd, 'preview'));
  context.ui.select = title => { throw new Error(title); };
  await assert.rejects(execute(target, undefined, context), error =>
    /화면을 사용할 수 없어/.test(error.message) && !error.message.includes(before));
  assert.deepEqual(invocations(), [...previews, commandArgs(cwd, 'preview')]);
});

test('Studio aborting just after selection still prevents the write', async t => {
  const { cwd, execute, invocations } = registered(t, studioResponse(), true);
  const controller = new AbortController();
  const context = { hasUI: true, ui: { select() {
    queueMicrotask(() => queueMicrotask(() => controller.abort()));
    return approve;
  } } };
  await assert.rejects(execute(target, controller.signal, context), { name: 'AbortError' });
  assert.deepEqual(invocations(), [commandArgs(cwd, 'preview')]);
});

test('Studio does not preview arguments that cannot be safely approved', async t => {
  const { execute, spawned } = registered(t, studioResponse(), true);
  const context = { hasUI: true, ui: { select: () => assert.fail('unsafe target shown') } };
  for (const override of [
    { file: 'a'.repeat(513) }, { output: 'a'.repeat(513) }, { output: null }, { find: 'x'.repeat(2001) },
    { output: target.file }, { output: 'cannot-write.hwp' },
    { replace: 'x'.repeat(2001) }, { find: 'y'.repeat(1800), replace: 'x'.repeat(1800) },
    { find: 'line\nbreak' }, { output: 'fake\u202e.hwpx' }, { replace: 'zero\u200bwidth' },
    { file: 'lookalike\u00a0space.hwpx' }, { replace: '\ud800' },
  ]) {
    await assert.rejects(execute({ ...target, ...override }, undefined, context), /안전하게 표시할 수 없어/);
    assert.equal(spawned(), false);
  }
});

test('Studio refuses malformed preview receipts without showing text or attempting edit', async t => {
  for (const [name, preview] of Object.entries({
    'not JSON': 'console.log(result.before);',
    'preview refused': 'console.error(result.before); process.exitCode = 1;',
    'preview with edit refusal exit': `${refuse} process.exitCode = 3;`,
    'invalid UTF-8': 'process.stdout.write(Buffer.concat([Buffer.from(JSON.stringify(result)), Buffer.from([255])]));',
    'incomplete JSON': `console.log(JSON.stringify(result).slice(0, -1));`,
    'wrong command': 'console.log(JSON.stringify({...result, command:"edit"}));',
    'wrong source': 'console.log(JSON.stringify({...result, path:process.cwd()}));',
    'claims a write': 'console.log(JSON.stringify({...result, written:true}));',
    'bad hash': `console.log(JSON.stringify({...result, source_sha256:'${sourceSha}' + '\\n'}));`,
    'unchanged hash': 'console.log(JSON.stringify({...result, sha256:result.source_sha256}));',
    'non-string text': 'console.log(JSON.stringify({...result, before:null}));',
    'truncated preview': 'console.log(JSON.stringify({...result, truncated:true}));',
    'duplicate field': `console.log('{"before":"duplicate",' + JSON.stringify(result).slice(1));`,
  })) {
    await t.test(name, async t => {
      const { cwd, execute, invocations } = registered(t, studioResponse(preview), true);
      const context = { hasUI: true, ui: { select: () => assert.fail('invalid preview shown') } };
      await assert.rejects(execute(target, undefined, context), error =>
        /미리보기/.test(error.message) && !error.message.includes(before));
      assert.deepEqual(invocations(), [commandArgs(cwd, 'preview')]);
    });
  }
});

test('Studio refuses long, unsafe, sensitive or unchanged preview text without a partial card', async t => {
  for (const edit of [
    `result.before = 'a'.repeat(2001);`,
    `result.before = 'a'.repeat(1800); result.after = 'b'.repeat(1800);`,
    `result.before += '\\u202e';`,
    `result.before += ' token=example';`,
    `result.after = result.before;`,
  ]) {
    const { cwd, execute, invocations } = registered(t, studioResponse(
      `${edit} console.log(JSON.stringify(result));`), true);
    const context = { hasUI: true, ui: { select: () => assert.fail('unsafe preview shown') } };
    await assert.rejects(execute(target, undefined, context), /안전하게 표시할 수 없어/);
    assert.deepEqual(invocations(), [commandArgs(cwd, 'preview')]);
  }
});

test('Studio reports a closed edit refusal without exposing stderr or retrying', async t => {
  const { cwd, execute, invocations } = registered(t, studioResponse(undefined, `${refuse} process.exitCode = 3;`), true);
  const context = { hasUI: true, ui: { select: () => approve } };
  await assert.rejects(execute({ ...target, output: outputFile }, undefined, context), {
    message: 'HWPX 편집이 거부되어 대상 파일에 쓰지 않았습니다.',
  });
  assert.deepEqual(invocations(), [commandArgs(cwd, 'preview'), commandArgs(cwd, 'edit', outputFile)]);
});

test('Studio does not retry or acknowledge rejected or unbound edit results', async t => {
  for (const [name, edit] of Object.entries({
    'ordinary nonzero even with a refusal record': `${refuse} process.exitCode = 1;`,
    'usage exit even with a refusal record': `${refuse} process.exitCode = 2;`,
    'signal even with a refusal record': `
      require('node:fs').writeSync(2, ${JSON.stringify(refusalRecord)});
      process.kill(process.pid, 'SIGTERM');`,
    'exit 3 with stdout': `${refuse} process.stdout.write(' '); process.exitCode = 3;`,
    'exit 3 without stderr': 'process.exitCode = 3;',
    'exit 3 with invalid UTF-8 inside error': `
      process.stderr.write(Buffer.concat([Buffer.from('{"ok":false,"written":false,"error":"'),
        Buffer.from([255]), Buffer.from('"}')]));
      process.exitCode = 3;`,
    'exit 3 with incomplete JSON': 'console.error(\'{"ok":false,\'); process.exitCode = 3;',
    'exit 3 with multiple records': `${refuse} ${refuse} process.exitCode = 3;`,
    'exit 3 with a duplicate escaped key': `console.error('{"\\\\u006fk":true,"ok":false,"written":false,"error":"x"}'); process.exitCode = 3;`,
    'exit 3 with extra keys': 'console.error(JSON.stringify({ok:false,written:false,error:"x",other:true})); process.exitCode = 3;',
    'exit 3 without written': 'console.error(JSON.stringify({ok:false,error:"x"})); process.exitCode = 3;',
    'exit 3 with a write': 'console.error(JSON.stringify({ok:false,written:true,error:"x"})); process.exitCode = 3;',
    'exit 3 with non-boolean ok': 'console.error(JSON.stringify({ok:0,written:false,error:"x"})); process.exitCode = 3;',
    'exit 3 with non-string error': 'console.error(JSON.stringify({ok:false,written:false,error:0})); process.exitCode = 3;',
    'invalid JSON': 'console.log("not JSON");',
    'wrong command': 'console.log(JSON.stringify({...result, command:"preview"}));',
    'wrong destination': 'console.log(JSON.stringify({...result, path:process.cwd()}));',
    'missing write': 'console.log(JSON.stringify({...result, written:false}));',
    'unbound source hash': `console.log(JSON.stringify({...result, source_sha256:'${sha}'}));`,
    'unbound result hash': `console.log(JSON.stringify({...result, sha256:'${sourceSha}'}));`,
    'unexpected text': `console.log(JSON.stringify({...result, before:${JSON.stringify(before)}}));`,
  })) {
    await t.test(name, async t => {
      const { cwd, execute, invocations } = registered(t, studioResponse(undefined, edit), true);
      const context = { hasUI: true, ui: { select: () => approve } };
      await assert.rejects(execute({ ...target, output: outputFile }, undefined, context), error =>
        /완료 결과/.test(error.message) && !error.message.includes(before) && !error.message.includes(after));
      assert.deepEqual(invocations(), [commandArgs(cwd, 'preview'), commandArgs(cwd, 'edit', outputFile)]);
    });
  }
});
