// Builds study-guide/UniGuideAI-Study-Book.pdf from chapters/*.md.
// Run from the repo root: node study-guide/build.mjs   (needs frontend/node_modules and Chrome)
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { marked } = await import(
  pathToFileURL(join(here, "../frontend/node_modules/marked/lib/marked.esm.js")).href
);

const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
let seq = 0;
let toc = [];
const files = [];

marked.use({
  renderer: {
    html: (t) => esc(typeof t === "string" ? t : t.text),
    heading({ tokens, depth: level }) {
      const text = this.parser.parseInline(tokens);
      const id = `h${++seq}`;
      if (level <= 2) toc.push({ id, level, text });
      const path = level === 3 && text.match(/<code>([^<]+)<\/code>/);
      if (path) files.push({ id, path: path[1] });
      return `<h${level} id="${id}">${text}</h${level}>\n`;
    },
  },
});

const dir = join(here, "chapters");
const body = readdirSync(dir)
  .filter((f) => f.endsWith(".md"))
  .sort()
  .map((f) => `<section class="chapter">${marked.parse(readFileSync(join(dir, f), "utf8"))}</section>`)
  .join("\n");

const contents = toc
  .map((t) => `<div class="l${t.level}"><a href="#${t.id}">${t.text}</a></div>`)
  .join("\n");
const index = files
  .sort((a, b) => a.path.localeCompare(b.path))
  .map((f) => `<div><a href="#${f.id}">${esc(f.path)}</a></div>`)
  .join("\n");

const css = `
@page { size: A4; margin: 17mm 15mm 18mm;
  @bottom-center { content: counter(page); font: 9pt Helvetica; color: #666; } }
body { font: 10.2pt/1.5 -apple-system, "Helvetica Neue", Arial, sans-serif; color: #17171f; }
h1 { font-size: 21pt; color: #2d2a7a; border-bottom: 3px solid #4f46e5; padding-bottom: 6px; }
h2 { font-size: 14.5pt; color: #2d2a7a; margin-top: 22px; }
h3 { font-size: 11.5pt; background: #eef0ff; border-left: 4px solid #4f46e5; padding: 5px 9px;
  margin-top: 20px; }
h4 { font-size: 10.5pt; margin-bottom: 4px; }
h1, h2, h3, h4 { break-after: avoid; }
code { font: 8.8pt Menlo, Consolas, monospace; background: #f3f3f7; padding: 0 2px; }
h3 code { background: none; font-size: 10.5pt; }
pre { background: #f6f6fa; border: 1px solid #dcdce6; border-radius: 4px; padding: 8px 10px;
  white-space: pre-wrap; overflow-wrap: anywhere; }
pre code { background: none; padding: 0; font-size: 7.9pt; line-height: 1.35; }
table { border-collapse: collapse; width: 100%; font-size: 9pt; margin: 8px 0; }
th, td { border: 1px solid #cfcfdc; padding: 4px 6px; vertical-align: top; text-align: left;
  overflow-wrap: anywhere; }
th { background: #eef0ff; }
tr { break-inside: avoid; }
a { color: #17171f; text-decoration: none; }
.chapter { break-before: page; }
.cover { padding-top: 70mm; }
.cover h1 { font-size: 34pt; }
.toc { break-before: page; }
.toc .l1 { font-weight: 700; margin-top: 9px; }
.toc .l2 { padding-left: 16px; font-size: 9pt; }
.index { columns: 2; font: 8pt Menlo, monospace; overflow-wrap: anywhere; }
`;

const html = `<!doctype html><meta charset="utf-8"><title>UniGuide AI Study Book</title>
<style>${css}</style>
<div class="cover"><h1>UniGuide AI<br>The Team Study Book</h1>
<p>The whole system, every workflow, the security design, and every file in the codebase.</p>
<p>Salma El Marakby · Mikhael Khalil · Kirollos Mounir · Kareem Rashed · Mostafa Abdelwahed</p></div>
<div class="toc"><h1>Contents</h1>${contents}</div>
${body}
<section class="chapter"><h1>Index of files</h1><div class="index">${index}</div></section>`;

const htmlPath = join(here, "book.html");
const pdfPath = join(here, "UniGuideAI-Study-Book.pdf");
writeFileSync(htmlPath, html);
execFileSync(
  process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ["--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--generate-pdf-document-outline",
    `--print-to-pdf=${pdfPath}`, pathToFileURL(htmlPath).href],
  { stdio: "ignore", timeout: 240000 },
);
console.log(`chapters built, ${files.length} file sections -> ${pdfPath}`);
