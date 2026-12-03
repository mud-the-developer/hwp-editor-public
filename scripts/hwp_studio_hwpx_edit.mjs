import { execFile } from 'node:child_process';
import { isAbsolute, resolve } from 'node:path';
import { promisify } from 'node:util';

const runHelper = promisify(execFile);
const RESULT_LIMIT = 512 * 1024;
const SHA256 = /^[a-f0-9]{64}$/;
const APPLY_ONCE = '이 변경 한 번 적용';
const NO_UI = 'HWPX 편집 확인 화면을 사용할 수 없어 변경하지 않았습니다.';
const UNSAFE_TARGET = 'HWPX 편집 대상을 안전하게 표시할 수 없어 변경하지 않았습니다.';
const BAD_PREVIEW = 'HWPX 편집 미리보기를 확인할 수 없어 변경하지 않았습니다.';
const REFUSED_EDIT = 'HWPX 편집이 거부되어 대상 파일에 쓰지 않았습니다.';
const UNKNOWN_EDIT = 'HWPX 명령의 완료 결과를 확인할 수 없습니다. 작업 파일을 확인하고 자동 재시도하지 마세요.';
// Reject non-visible or reordering characters rather than showing altered arguments.
const UNSAFE_DISPLAY = /[\p{Cc}\p{Cf}\p{Cs}\p{Default_Ignorable_Code_Point}\p{Noncharacter_Code_Point}\p{Zl}\p{Zp}]|[^\S ]/u;
const AUTH_HEADER = /\b(?:authorization|proxy[-_ ]authorization|(?:set[-_ ])?cookie|x[-_](?:auth|access[-_]key)|(?:x[-_])?api[-_ ]?key)\s*[:=]/iu;
const AUTH_NAME = /pass(?:word|wd|phrase)|token|secret|credential|(?:api|access|private)[_-]?key|(?:^|[-_])auth(?:$|[-_])/iu;
const NAMED_ARGUMENT = /(?:^|[^\w.-])([\w.-]+)(?=\s*=)|(?:^|[^\w.-])(--[\w.-]+)(?=[\s"'`]|$)/gu;
const AUTH_FLAG = /(?:^|[\s"'`])(?:(?:-u|--(?:proxy-)?user|--netrc(?:-file)?|--cookie(?:-jar)?)(?=[\s="'`]|$)|-u[^\s"'`]*:)/iu;
const AUTH_URL = /\/\/[^\s/?#]*@/u;
const AUTH_VALUE = /\b(?:bearer|basic)\s+[a-z0-9_.+/=-]{8,}|-----BEGIN [A-Z ]*PRIVATE KEY-----/iu;

export function hasInlineCredential(value) {
  if (AUTH_HEADER.test(value) || AUTH_FLAG.test(value) || AUTH_URL.test(value) || AUTH_VALUE.test(value)) return true;
  for (const [, assignment, flag] of value.matchAll(NAMED_ARGUMENT)) {
    if (AUTH_NAME.test(assignment ?? flag)) return true;
  }
  return false;
}

function displayable(value, maxLength) {
  return typeof value === 'string' && value.length <= maxLength && !UNSAFE_DISPLAY.test(value) && !hasInlineCredential(value);
}

function displayablePath(value, source = false) {
  return displayable(value, 512) && value === value.trim() && (source ? /\.hwpx?$/iu : /\.hwpx$/iu).test(value);
}

function targetTitle(file, output, find, replace) {
  if (!displayablePath(file, true) || !displayablePath(output) || file === output ||
      !displayable(find, 2000) || !displayable(replace, 2000) || find === replace) {
    throw new Error(UNSAFE_TARGET);
  }
  const title = 'HWP Studio · HWPX 편집 확인\n' + JSON.stringify({ file, output, find, replace });
  if (title.length > 3500) throw new Error(UNSAFE_TARGET);
  return title;
}

async function confirmTarget(ctx, signal, title) {
  let answer;
  try {
    answer = await ctx.ui.select(title, [APPLY_ONCE, '거부'], { signal });
  } catch {
    signal?.throwIfAborted();
    throw new Error(NO_UI);
  }
  signal?.throwIfAborted();
  if (answer !== APPLY_ONCE) throw new Error('HWPX 편집이 승인되지 않아 변경하지 않았습니다.');
}

function validHash(value) {
  return typeof value === 'string' && value.length === 64 && SHA256.test(value);
}

function closedReceipt(bytes, keys) {
  const text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes);
  const receipt = JSON.parse(text);
  if (!receipt || Object.keys(receipt).length !== keys.length || !keys.every(key => Object.hasOwn(receipt, key)) ||
      // JSON.parse alone accepts duplicate keys. Only ok and written may be non-string values.
      text.match(/"(?:[^"\\]|\\.)*"/gu)?.length !== 2 * keys.length - 2) return null;
  return receipt;
}

function refusedEdit(error) {
  if (error.code !== 3 || error.signal !== null || error.killed !== false ||
      !Buffer.isBuffer(error.stdout) || error.stdout.length !== 0 || !Buffer.isBuffer(error.stderr)) return false;
  try {
    const receipt = closedReceipt(error.stderr, ['ok', 'written', 'error']);
    return receipt?.ok === false && receipt.written === false && typeof receipt.error === 'string';
  } catch {
    return false;
  }
}

async function studioReceipt(command, args, cwd, operation, path) {
  const written = operation === 'edit';
  const message = written ? UNKNOWN_EDIT : BAD_PREVIEW;
  const keys = ['ok', 'command', 'written', 'path', 'source_sha256', 'sha256'];
  if (!written) keys.push('before', 'after');
  try {
    const { stdout: bytes, stderr } = await runHelper(command, args, {
      cwd, windowsHide: true, shell: false, encoding: 'buffer', maxBuffer: RESULT_LIMIT,
    });
    if (stderr.length) throw new Error(message);
    const receipt = closedReceipt(bytes, keys);
    if (receipt?.ok !== true || receipt.command !== operation || receipt.written !== written ||
        receipt.path !== path || !validHash(receipt.source_sha256) || !validHash(receipt.sha256) ||
        (!written && (typeof receipt.before !== 'string' || typeof receipt.after !== 'string'))) {
      throw new Error(message);
    }
    return receipt;
  } catch (error) {
    // Neither an untrusted receipt nor helper stderr belongs in the model's context.
    throw new Error(written && refusedEdit(error) ? REFUSED_EDIT : message);
  }
}

async function studioEdit(command, prefix, cwd, { file, find, replace, output }, signal, ctx) {
  if (ctx?.hasUI !== true || typeof ctx.ui?.select !== 'function') throw new Error(NO_UI);
  if (!cwd || !isAbsolute(cwd) || !displayablePath(file, true) ||
      (output !== undefined && !displayablePath(output))) throw new Error(UNSAFE_TARGET);
  const source = resolve(cwd, file);
  const copy = output ?? file.replace(/\.hwpx?$/iu, '-수정.hwpx');
  const destination = resolve(cwd, copy);
  // Fail fast on arguments that cannot fit on the exact approval card.
  targetTitle(source, destination, find, replace);
  const base = [...prefix, '--workspace', cwd];
  const phrases = [`--find=${find}`, `--replace=${replace}`];
  const preview = await studioReceipt(command, [...base, 'preview', ...phrases, '--', file],
    cwd, 'preview', source);
  signal?.throwIfAborted();
  if (preview.sha256 === preview.source_sha256) throw new Error(BAD_PREVIEW);
  await confirmTarget(ctx, signal, targetTitle(source, destination, preview.before, preview.after));
  signal?.throwIfAborted();
  const receipt = await studioReceipt(command, [...base, 'edit', ...phrases,
    `--expect-sha256=${preview.source_sha256}`, `--expect-result-sha256=${preview.sha256}`,
    `--output=${copy}`, '--', file], cwd, 'edit', destination);
  if (receipt.source_sha256 !== preview.source_sha256 || receipt.sha256 !== preview.sha256) {
    throw new Error(UNKNOWN_EDIT);
  }
  const stdout = JSON.stringify(receipt);
  return { content: [{ type: 'text', text: stdout }], details: { exit: 0, stdout, stderr: '' } };
}

// Loaded only by source Studio; the packaged WPF extension has a separate contract.
export default function registerHwpxEdit(pi) {
  const [command, ...prefix] = JSON.parse(process.env.HWP_STUDIO_HWPX_CLI);
  const studioWorkspace = process.env.HWP_STUDIO_WORKSPACE;
  const z = pi.zod;
  pi.registerTool({
    name: 'hwpx_edit',
    label: 'HWPX 오프라인 편집',
    description: 'HWP5·HWPX 원본의 일반 본문에서 고유한 한 줄 문구를 교체한 새 HWPX 사본을 만듭니다. 빈 find는 고유한 빈 내부 본문을 채웁니다. 원본과 기존 출력은 바꾸지 않습니다.',
    parameters: z.object({
      file: z.string().min(1).describe('읽을 원본 .hwp 또는 .hwpx 경로'),
      find: z.string().describe('찾을 문구 또는 빈 내부 본문을 지정하는 빈 문자열'),
      replace: z.string().describe('바꿀 문구'),
      output: z.string().min(1).optional().describe('아직 없는 새 .hwpx 경로 (기본: 같은 폴더의 원본이름-수정.hwpx)'),
    }).strict(),
    approval: 'write',
    loadMode: 'essential',
    async execute(_id, change, signal, _update, ctx) {
      signal?.throwIfAborted();
      return studioEdit(command, prefix, studioWorkspace, change, signal, ctx);
    },
  });
}
