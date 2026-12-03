// Local, label-only AntV diagrams for report figures. Never evaluate document markup or load URLs.
import { createHash } from 'node:crypto';
import { access, lstat, open, readFile, writeFile } from 'node:fs/promises';
import { constants } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { parseArgs } from 'node:util';

const manifest = new URL('../references/diagram-runtime/package.json', import.meta.url);
const help = 'node render_diagram.mjs --runtime ABSOLUTE_RUNTIME [--browser ABSOLUTE_CHROMIUM] --spec figure.json --output NEW.png';
const templates = { sequence: 'sequence-steps-simple', list: 'list-grid-simple', comparison: 'compare-hierarchy-left-right-circle-node-plain-text' };
const digest = (bytes) => createHash('sha256').update(bytes).digest('hex');
const exact = (obj, keys) => obj !== null && typeof obj === 'object' && !Array.isArray(obj) && Object.keys(obj).length === keys.length && keys.every(k => Object.hasOwn(obj,k));
function label(text) {
  if (typeof text !== 'string' || !text.trim() || text.length > 72 || /[<>\p{Cc}\p{Cf}]/u.test(text)) throw Error('Use 1–72 characters of plain label text, without markup or control characters.');
  return text;
}
function items(values, min, max) {
  if (!Array.isArray(values) || values.length < min || values.length > max) throw Error(`Expected ${min}–${max} items.`);
  return values.map(x => ({label:label(x)}));
}
function specification(input) {
  if (!exact(input,['kind','items']) || !Object.hasOwn(templates,input.kind)) throw Error('Expected {kind: sequence|list|comparison, items: [...]}.');
  const {kind} = input;
  if (kind === 'comparison') {
    if (!Array.isArray(input.items) || input.items.length !== 2) throw Error('A comparison needs two named groups.');
    const compares = input.items.map(group => {
      if (!exact(group,['label','items'])) throw Error('Comparison groups need {label,items}.');
      return {label:label(group.label), children:items(group.items,1,4)};
    });
    return { template:templates[kind], data:{compares}, labels:compares.flatMap(g=>[g.label,...g.children.map(x=>x.label)]), height:360 };
  }
  const rows=items(input.items,2,kind==='sequence'?5:6);
  const height=kind==='sequence'||rows.length<=3?180:300;
  return {template:templates[kind],data:{[kind==='sequence'?'sequences':'lists']:rows},labels:rows.map(x=>x.label),height};
}
async function browserPath(explicit) {
  if (explicit && !path.isAbsolute(explicit)) throw Error('--browser must name a trusted absolute executable path.');
  const candidates = explicit ? [explicit] : process.platform === 'win32' ?
    [process.env.ProgramFiles,process.env['ProgramFiles(x86)']].filter(Boolean).flatMap(root=>['Microsoft/Edge/Application/msedge.exe','Google/Chrome/Application/chrome.exe'].map(s=>path.join(root,s))) : process.platform === 'darwin' ?
    ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome','/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge','/Applications/Chromium.app/Contents/MacOS/Chromium'] :
    ['/usr/bin/chromium','/usr/bin/google-chrome-stable','/usr/bin/microsoft-edge-stable'];
  for(const p of candidates) { try { await access(p,constants.X_OK); return p; } catch { /* try another standard location */ } }
  throw Error('No supported browser found. Pass --browser with the installed Chromium, Chrome or Edge executable.');
}
async function render(runtime, browser, spec) {
  const pins=JSON.parse(await readFile(manifest,'utf8')).dependencies;
  const dependencies=path.join(runtime,'node_modules');
  for(const [name,version] of Object.entries(pins)) {
    const installed=JSON.parse(await readFile(path.join(dependencies,name,'package.json'),'utf8'));
    if(installed.name!==name||installed.version!==version) throw Error(`Install the pinned ${name}@${version} in the separate diagram runtime.`);
  }
  const pp=createRequire(import.meta.url)(path.join(dependencies,'puppeteer-core'));
  const app=await pp.launch({executablePath:browser,headless:true,pipe:true,args:['--disable-background-networking','--disable-extensions','--disable-sync']});
  try {
    const page=await app.newPage();
    await page.setViewport({width:800,height:spec.height,deviceScaleFactor:2});
    await page.setRequestInterception(true);
    let blocked=false;
    page.on('request',r=>{blocked=true;void r.abort();});
    await page.setContent('<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; img-src data:; font-src \'none\'; connect-src \'none\'; base-uri \'none\'; object-src \'none\'"><style>html,body,#figure{width:100%;height:100%;margin:0;background:white;font-family:sans-serif}</style><div id="figure"></div>');
    await page.addScriptTag({path:path.join(dependencies,'@antv/infographic/dist/infographic.min.js')});
    await page.evaluate(async ({template,data,labels,height})=>{
      const el=globalThis.document.getElementById('figure');
      const api=globalThis.AntVInfographic;
      if (!api.getTemplate(template)) throw Error('Template missing from the pinned AntV distribution.');
      const chart=new api.Infographic({container:el,width:800,height,padding:12,editable:false,themeConfig:{colorBg:'#ffffff',colorPrimary:'#344550',palette:['#344550','#596a74'],base:{text:{'font-family':'sans-serif',fill:'#172327'}}}});
      await new Promise((resolve,reject)=>{
        const timer=setTimeout(()=>reject(Error('AntV did not finish rendering.')),10000);
        chart.on('error',e=>{clearTimeout(timer);reject(Error(String(e)));});
        chart.on('warning',()=>{clearTimeout(timer);reject(Error('AntV reported a render warning.'));});
        chart.on('loaded',()=>{clearTimeout(timer);resolve();});
        chart.render({template,data});
      });
      await globalThis.document.fonts.ready;
      const svg=el.querySelector('svg');
      if(!svg||!labels.every(t=>svg.textContent.includes(t))) throw Error('Export omitted a requested label; no PNG written.');
    },spec);
    const bytes=await page.screenshot({type:'png'});
    if (blocked) throw Error('The renderer requested an external resource; no figure was published.');
    return bytes;
  } finally { await app.close(); }
}
async function main() {
  const {values:a}=parseArgs({options:{runtime:{type:'string'},browser:{type:'string'},spec:{type:'string'},output:{type:'string'},help:{type:'boolean'}}});
  if(a.help){console.log(help);return;}
  if(!a.runtime||!path.isAbsolute(a.runtime)||!a.spec||!a.output||path.extname(a.output).toLowerCase()!=='.png') throw Error(help);
  try { await lstat(a.output); throw Error('Output already exists; use a new PNG.'); } catch(e) { if(e.code!=='ENOENT') throw e; }
  const f=await open(a.spec,constants.O_RDONLY | (constants.O_NONBLOCK ?? 0) | (constants.O_NOFOLLOW ?? 0));
  let raw;
  try {
    const max=16384, st=await f.stat();
    if(!st.isFile() || st.size>max) throw Error('Use a regular diagram JSON file up to 16 KiB.');
    const buffer=Buffer.alloc(max+1);
    let used=0;
    while(used<=max){
      const {bytesRead}=await f.read(buffer,used,buffer.length-used,null);
      if(!bytesRead) break;
      used+=bytesRead;
    }
    if(used>max) throw Error('Diagram JSON exceeds 16 KiB.');
    raw=buffer.subarray(0,used);
  } finally { await f.close(); }
  const s=specification(JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw)));
  const bytes=await render(a.runtime,await browserPath(a.browser),s);
  await writeFile(a.output,bytes,{flag:'wx',mode:0o600});
  console.log(JSON.stringify({ok:true,renderer:'@antv/infographic',template:s.template,spec_sha256:digest(raw),sha256:digest(bytes),path:path.resolve(a.output),width:1600,height:s.height*2}));
}
main().catch(e=>{console.error(JSON.stringify({ok:false,error:e.message}));process.exitCode=1;});
