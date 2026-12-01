// Prints reports/build/report.html to reports/CryptoSentinel_Project_Report.pdf
// with headless Chrome (DevTools protocol): A4 from CSS @page, backgrounds,
// document outline (PDF bookmarks from headings) and tagged PDF.
//   node reports/tools/print_pdf.mjs [output.pdf]
import { spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const REPORTS = resolve(here, '..');
const HTML = join(REPORTS, 'build', 'report.html');
const OUT = resolve(process.argv[2] || join(REPORTS, 'CryptoSentinel_Project_Report.pdf'));
const CHROME = process.env.CHROME || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const sleep = ms => new Promise(r => setTimeout(r, ms));

const port = 9600 + Math.floor(Math.random() * 300);
const profile = mkdtempSync(join(tmpdir(), 'cs-report-'));
const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--allow-file-access-from-files', `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, 'about:blank'], { stdio: 'ignore' });
let target;
for (let i = 0; i < 150 && !target; i++) { try { target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === 'page'); } catch { await sleep(200); } }
if (!target) { console.error('Chrome did not start'); process.exit(1); }
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise(r => ws.addEventListener('open', r));
let id = 0; const pending = new Map(); const events = [];
ws.addEventListener('message', m => { const x = JSON.parse(m.data); if (x.id && pending.has(x.id)) { pending.get(x.id)(x); pending.delete(x.id); } else events.push(x); });
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });

await send('Page.enable'); await send('Runtime.enable');
await send('Page.navigate', { url: pathToFileURL(HTML).href });
for (let i = 0; i < 100; i++) { if (events.some(e => e.method === 'Page.loadEventFired')) break; await sleep(100); }
const ready = await send('Runtime.evaluate', { awaitPromise: true, returnByValue: true, expression: `(async () => {
  await document.fonts.ready;
  await Promise.all([...document.images].map(i => i.complete ? 0 : new Promise(r => { i.onload = i.onerror = r; })));
  const broken = [...document.images].filter(i => !i.naturalWidth).map(i => i.getAttribute('src'));
  return { fonts: [...document.fonts].filter(f => f.status === 'loaded').map(f => f.family + ' ' + f.style), images: document.images.length, broken };
})()` });
console.log('ready:', JSON.stringify(ready.result.result.value));
const errs = events.filter(e => e.method === 'Runtime.exceptionThrown' || (e.method === 'Runtime.consoleAPICalled' && e.params.type === 'error'));
if (errs.length) console.log('page errors:', errs.length);

const pdf = await send('Page.printToPDF', { preferCSSPageSize: true, printBackground: true, displayHeaderFooter: false,
  generateDocumentOutline: true, generateTaggedPDF: true, marginTop: 0, marginBottom: 0, marginLeft: 0, marginRight: 0 });
if (!pdf.result) { console.error('print failed', JSON.stringify(pdf.error)); process.exit(1); }
writeFileSync(OUT, Buffer.from(pdf.result.data, 'base64'));
console.log('wrote', OUT);
ws.close(); chrome.kill();
process.exit(0);
