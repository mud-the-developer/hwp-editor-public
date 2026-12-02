import { spawn } from 'node:child_process';

const RESULT_LIMIT = 65_536;
const SHA256 = /^[a-f0-9]{64}$/;

function capture(stream) {
  const chunks = [];
  let size = 0;
  stream.on('data', chunk => {
    size += chunk.length;
    if (size <= RESULT_LIMIT) chunks.push(chunk);
  });
  return () => {
    if (size > RESULT_LIMIT) throw new Error('HWPX 명령 결과가 지원 크기를 넘었습니다. 작업 파일을 확인하고 자동 재시도하지 마세요.');
    return Buffer.concat(chunks, size).toString('utf8').trim();
  };
}

function run(command, args, cwd) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      cwd, env: { ...process.env, PYINSTALLER_RESET_ENVIRONMENT: '1' },
      shell: false, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
    });
    const stdout = capture(child.stdout);
    const stderr = capture(child.stderr);
    child.once('error', reject);
    child.once('close', code => {
      try {
        resolve({ exit: code, stdout: stdout(), stderr: stderr() });
      } catch (error) {
        reject(error);
      }
    });
  });
}

// This is only an argv adapter. Document policy and writes belong to the CLI.
export default function registerHwpxEdit(pi) {
  const [command, ...prefix] = JSON.parse(process.env.HWP_REVIEW_HWPX_ARGV);
  const z = pi.zod;
  pi.registerTool({
    name: 'hwpx_edit',
    label: 'HWPX 오프라인 편집',
    description: '작업 폴더의 HWPX에서 일반 본문의 고유한 한 줄 문구를 교체합니다. find가 빈 문자열이면 고유하게 비어 있는 내부 본문 위치를 채웁니다. 미지원은 중단합니다.',
    parameters: z.object({
      file: z.string().min(1).describe('작업할 .hwpx 경로'),
      find: z.string().describe('찾을 문구 또는 빈 내부 본문을 지정하는 빈 문자열'),
      replace: z.string().describe('바꿀 문구'),
      output: z.string().min(1).optional().describe('별도 저장할 새 .hwpx 경로'),
    }).strict(),
    approval: 'write',
    loadMode: 'essential',
    async execute(_id, { file, find, replace, output }, signal, _update, ctx) {
      signal?.throwIfAborted();
      const args = [...prefix, `--hwpx-edit=${file}`, `--find=${find}`, `--replace=${replace}`];
      if (output !== undefined) args.push(`--output=${output}`);
      const details = await run(command, args, ctx.cwd);
      let result;
      try {
        result = JSON.parse(details.exit === 0 ? details.stdout : details.stderr);
      } catch {
        throw new Error('HWPX 명령의 완료 결과를 확인할 수 없습니다. 작업 파일을 확인하고 자동 재시도하지 마세요.');
      }
      if (details.exit === 0 && result?.ok === true && typeof result.path === 'string' && result.path &&
          typeof result.sha256 === 'string' && SHA256.test(result.sha256) &&
          typeof result.source_sha256 === 'string' && SHA256.test(result.source_sha256)) {
        return { content: [{ type: 'text', text: details.stdout }], details };
      }
      if (details.exit !== 0 && result?.ok === false && typeof result.error === 'string') throw new Error(result.error);
      throw new Error('HWPX 명령의 종료 상태와 결과가 일치하지 않습니다. 작업 파일을 확인하고 자동 재시도하지 마세요.');
    },
  });
}
