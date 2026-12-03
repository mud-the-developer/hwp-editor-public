// Source-only HWP5 conversion worker. The caller admits the OLE bytes and verifies
// the pinned local assets before starting this process; stdin is its only input.
import { readFileSync } from 'node:fs';
import { HwpDocument, initSync } from '../native/HWPReview.Native/ViewerAssets/vendor/rhwp/rhwp.js';

const LIMIT = 64 * 1024 * 1024;
const WASM = new URL('../native/HWPReview.Native/ViewerAssets/vendor/rhwp/rhwp_bg.wasm', import.meta.url);

async function convert() {
  const chunks = [];
  let size = 0;
  for await (const chunk of process.stdin) {
    size += chunk.length;
    if (size > LIMIT) throw new Error();
    chunks.push(chunk);
  }
  if (!size) throw new Error();

  // Passing the bytes, rather than a URL, avoids the browser glue's fetch path.
  initSync({ module: readFileSync(WASM) });
  const document = new HwpDocument(Buffer.concat(chunks, size));
  try {
    const result = document.exportHwpxWithReport();
    try {
      const report = JSON.parse(result.contentLoss());
      if (report === null || Object.keys(report).length !== 4 || report.schemaVersion !== 1 ||
          report.outputFormat !== 'hwpx' || report.count !== 0 ||
          !Array.isArray(report.losses) || report.losses.length !== 0) {
        process.exitCode = 2;
        return;
      }
      const output = result.takeBytes();
      if (output.length < 4 || output.length > LIMIT ||
          output[0] !== 0x50 || output[1] !== 0x4b || output[2] !== 3 || output[3] !== 4) {
        throw new Error();
      }
      process.stdout.write(output);
    } finally {
      result.free();
    }
  } finally {
    document.free();
  }
}

try {
  await convert();
} catch {
  // The engine can include document data in diagnostics. Emit no details.
  process.exitCode = 1;
}
