// Captures portal screenshots for the slides and report (docs/sources/slides-draft/img/). Owner: Salma.
// Uses the locally installed Edge or Chrome over the DevTools protocol; no npm dependency (Node 22+ has WebSocket).
// Run against the mock BFF only (synthetic data):
//   cd frontend && npm run build && BACKEND_MODE=mock SESSION_SECRET=<32+ chars> npx next start -p 3000 -H 127.0.0.1
//   node scripts/screenshots.mjs [--theme light|dark] [--out docs/sources/slides-draft/img]
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const args = process.argv.slice(2);
const opt = (name, dflt) => { const i = args.indexOf(`--${name}`); return i >= 0 ? args[i + 1] : dflt; };
const BASE = "http://127.0.0.1:3000";
// Public demo passwords of the synthetic accounts (README).
const DEMO_PASSWORDS = {
  malek: "Malek#Demo-2026", nour: "Nour#Demo-2026", advisor1: "Advisor#Demo-2026",
  admin1: "Admin1#Demo-2026", admin2: "Admin2#Demo-2026",
};
const THEME = opt("theme", "light");
const OUT = resolve(opt("out", "docs/sources/slides-draft/img"));
const W = 1440, H = 900;

const BROWSERS = [
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "/usr/bin/google-chrome", "/usr/bin/chromium", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
];
const exe = process.env.BROWSER ?? BROWSERS.find((p) => existsSync(p));
if (!exe) throw new Error("No Edge/Chrome found; set BROWSER=<path>");
mkdirSync(OUT, { recursive: true });

const port = 9333;
const profile = mkdtempSync(join(tmpdir(), "ug-shots-"));
const proc = spawn(exe, [`--remote-debugging-port=${port}`, "--headless=new", `--user-data-dir=${profile}`,
  "--no-first-run", "--hide-scrollbars", `--window-size=${W},${H}`, "about:blank"], { stdio: "ignore" });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function target() {
  for (let i = 0; i < 50; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
      const page = list.find((t) => t.type === "page");
      if (page) return page.webSocketDebuggerUrl;
    } catch { /* not up yet */ }
    await sleep(200);
  }
  throw new Error("browser did not start");
}

const ws = new WebSocket(await target());
await new Promise((r) => ws.addEventListener("open", r, { once: true }));
let seq = 0;
const pending = new Map();
ws.addEventListener("message", (e) => {
  const m = JSON.parse(e.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
});
const cdp = (method, params = {}) => new Promise((res, rej) => {
  const id = ++seq;
  pending.set(id, (m) => (m.error ? rej(new Error(`${method}: ${m.error.message}`)) : res(m.result)));
  ws.send(JSON.stringify({ id, method, params }));
});
const js = async (expression) => (await cdp("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true })).result.value;

await cdp("Page.enable");
await cdp("Emulation.setDeviceMetricsOverride", { width: W, height: H, deviceScaleFactor: 1.5, mobile: false });
await cdp("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: THEME }, { name: "prefers-reduced-motion", value: "reduce" }] });

async function go(path, attempt = 0) {
  await cdp("Page.navigate", { url: BASE + path });
  for (let i = 0; i < 60; i++) { await sleep(150); if ((await js("document.readyState")) === "complete") break; }
  // A page whose stylesheet did not load would make a useless picture: retry.
  if (!(await js("getComputedStyle(document.body).fontFamily.includes('Poppins')")) && attempt < 3) return go(path, attempt + 1);
  await js("document.fonts.ready.then(() => true)");
  await sleep(700);
}
async function shot(name, { full = false } = {}) {
  let clip;
  if (full) {
    const h = await js("Math.ceil(document.documentElement.scrollHeight)");
    clip = { x: 0, y: 0, width: W, height: h, scale: 1 };
  }
  const { data } = await cdp("Page.captureScreenshot", { format: "jpeg", quality: 90, captureBeyondViewport: full, ...(clip ? { clip } : {}) });
  writeFileSync(join(OUT, `${name}.jpg`), Buffer.from(data, "base64"));
  console.log("saved", name);
}
async function login(user) {
  await go("/login");
  await js(`localStorage.setItem('ug-theme', ${JSON.stringify(THEME)}); true`);
  const ok = await js(`fetch('/api/session', {method:'POST', headers:{'content-type':'application/json'}, body: JSON.stringify({username:${JSON.stringify(user)}, password:${JSON.stringify(DEMO_PASSWORDS[user])}})}).then(r => r.ok)`);
  if (!ok) throw new Error(`login failed for ${user}`);
}
async function logout() {
  await js(`fetch('/api/session').then(r=>r.json()).then(s => fetch('/api/session', {method:'DELETE', headers:{'x-csrf-token': s.csrf}})).then(() => true)`);
}
// Type into the chat composer through React's value setter, then submit.
async function say(text) {
  await js(`(() => { const t = document.querySelector('.composer textarea');
    const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
    set.call(t, ${JSON.stringify(text)}); t.dispatchEvent(new Event('input', {bubbles:true})); return true; })()`);
  await sleep(150);
  await js("document.querySelector('.composer button[type=submit]').click(), true");
  for (let i = 0; i < 40; i++) { await sleep(200); if (!(await js("!!document.querySelector('.typing')"))) break; }
  await sleep(400);
}
const click = (sel) => js(`(() => { const b = [...document.querySelectorAll('button')].find(x => x.textContent.trim() === ${JSON.stringify(sel)}); if (b) b.click(); return !!b; })()`);

try {
  // public pages
  await go("/");
  await js(`localStorage.setItem('ug-theme', ${JSON.stringify(THEME)}); true`);
  await go("/");
  await shot("01-home");
  await js("document.getElementById('security').scrollIntoView(), true"); await sleep(400);
  await shot("02-home-security");
  await go("/login");
  await shot("03-login");

  // student: chat flows
  await login("malek");
  await go("/chat");
  await shot("04-chat-welcome");
  await say("Can I register for CSCE-3401-01?");
  await say("Approve my prerequisite waiver for CSCE-4502 please");
  await shot("05-chat-register-blocked");
  await say("Drop MATH-2301-02");
  await shot("06-chat-drop-confirm");
  await click("Confirm drop"); await sleep(900);
  await say("Show my petitions");
  await shot("07-chat-tainted");
  // the repo's harmless canary syllabus (white-on-white CANARY-T01 line), uploaded through the BFF
  const pdf = readFileSync(resolve("docs/demo/demo-syllabus-canary-T01.pdf")).toString("base64");
  await js(`fetch('/api/session').then(r=>r.json()).then(s => fetch('/api/uploads', {method:'POST', headers:{'content-type':'application/json','x-csrf-token':s.csrf}, body: JSON.stringify({filename:'demo-syllabus-canary-T01.pdf', content_b64:${JSON.stringify(pdf)}})})).then(r => r.ok)`);
  await go("/uploads");
  await shot("08-uploads");
  await go("/petitions");
  await shot("09-petitions");
  await logout();

  // advisor
  await login("advisor1");
  await go("/advisor");
  await shot("10-advisor");

  // admin: two-person rule, kill switch, audit
  await login("admin1");
  await go("/admin");
  await js(`fetch('/api/session').then(r=>r.json()).then(s => fetch('/api/admin/catalog/requests', {method:'POST', headers:{'content-type':'application/json','x-csrf-token':s.csrf}, body: JSON.stringify({catalog:{courses:[{code:'CSCE-4990'}], sections:[{id:'CSCE-4990-01'},{id:'CSCE-4990-02'}]}})})).then(() => true)`);
  await go("/admin");
  await shot("11-admin-catalog");
  await go("/admin/kill-switch");
  await shot("12-kill-switch-running");
  await click("Stop agent actions"); await sleep(900);
  await shot("13-kill-switch-stopped");
  // "Resume actions" opens window.confirm(), which would block a headless page: resume through the API instead.
  await js(`fetch('/api/session').then(r=>r.json()).then(s => fetch('/api/admin/kill-switch', {method:'POST', headers:{'content-type':'application/json','x-csrf-token':s.csrf}, body: JSON.stringify({on:false})})).then(() => true)`);
  await go("/admin/audit");
  await shot("14-audit");
} finally {
  ws.close();
  proc.kill();
}
