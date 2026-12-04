// Generates the understudy graphics as SVG files in this folder.
// Run: node docs/brand/generate.mjs   (then render PNGs, see README.md here)
//
// Concept: show the result. A distilled SKILL.md passes the leak check, and a
// small local model's success on held-out tasks goes up with it, still well
// short of the Opus ceiling. The numbers come from results/summary.csv, so the
// graphics can't drift from the published results.
//
// Sibling of switchboard's brand kit (same layout, fonts and mark style) with
// its own colour: a deep stage teal, and the "distilled skill" orange from the
// result charts as the accent.

import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const OUT = dirname(fileURLToPath(import.meta.url));
const ROOT = join(OUT, '..', '..');

const C = {
  base: '#17424A',
  onBase: '#FFFFFF',
  onBaseSoft: '#CFE2E2',
  ink: '#0F2A2F',
  muted: '#5B7175',
  line: '#E2E9EA',
  track: '#EEF3F3',
  paper: '#FFFFFF',
  orange: '#EB6834', // distilled skill (results charts, series 2)
  blue: '#2A78D6', // no skill (results charts, series 1)
  ceiling: '#898781', // Opus reference line (results charts)
  green: '#0E7F62',
  greenWash: '#E3F4EE',
};

const DISPLAY = "Bahnschrift, 'DIN Alternate', 'Barlow', 'Segoe UI', sans-serif";
const SANS = "'Segoe UI', 'Inter', 'Helvetica Neue', Arial, sans-serif";
const MONO = "Consolas, 'Cascadia Code', Menlo, monospace";

const URL = 'github.com/cshipleygit/understudy';
const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');

// ---------------------------------------------------------------- data

function summary() {
  const [head, ...rows] = readFileSync(join(ROOT, 'results', 'summary.csv'), 'utf8')
    .trim()
    .split(/\r?\n/)
    .map((l) => l.split(','));
  const out = {};
  for (const r of rows) {
    const o = Object.fromEntries(head.map((h, i) => [h, r[i]]));
    out[`${o.model}|${o.condition}`] = Math.round(Number(o.rate) * 100);
  }
  return out;
}
const S = summary();
const STUDENTS = [
  ['qwen3.5:4b', 'qwen3.5 4B'],
  ['qwen3.5:9b', 'qwen3.5 9B'],
  ['gemma4:12b', 'gemma4 12B'],
];
const OPUS = S['claude-opus-5-5|CEIL'];

// Rough Segoe UI advance widths, for sizing pills.
function textW(t, size) {
  let u = 0;
  for (const ch of t) {
    if ("il.,'’|!:".includes(ch)) u += 0.26;
    else if ('fjrt-'.includes(ch)) u += 0.36;
    else if (ch === ' ') u += 0.27;
    else if ('mwMW'.includes(ch)) u += 0.82;
    else if (/[A-Z0-9]/.test(ch)) u += 0.6;
    else u += 0.53;
  }
  return u * size;
}

// ---------------------------------------------------------------- background

function defs() {
  return `<defs>
  <pattern id="dots" width="28" height="28" patternUnits="userSpaceOnUse">
    <circle cx="14" cy="14" r="1.6" fill="#FFFFFF" fill-opacity="0.10"/>
  </pattern>
  <radialGradient id="fade" cx="0.75" cy="0.5" r="0.75">
    <stop offset="0" stop-color="#FFFFFF" stop-opacity="1"/>
    <stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/>
  </radialGradient>
  <mask id="dotMask"><rect width="100%" height="100%" fill="url(#fade)"/></mask>
  <filter id="shadow" x="-20%" y="-20%" width="140%" height="150%">
    <feGaussianBlur in="SourceAlpha" stdDeviation="20" result="b"/>
    <feOffset in="b" dy="20" result="o"/>
    <feFlood flood-color="#08201F" flood-opacity="0.45"/>
    <feComposite in2="o" operator="in" result="s"/>
    <feMerge><feMergeNode in="s"/><feMergeNode in="SourceGraphic"/></feMerge>
  </filter>
</defs>`;
}

// A soft spotlight from above onto the card: the understudy's moment on stage.
function background(w, h, spotX) {
  return `<radialGradient id="spot" gradientUnits="userSpaceOnUse" cx="${spotX}" cy="${-h * 0.15}" r="${Math.max(h * 1.1, 560)}" gradientTransform="translate(${spotX} 0) scale(0.75 1) translate(${-spotX} 0)">
  <stop offset="0" stop-color="#FFFFFF" stop-opacity="0.14"/>
  <stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/>
</radialGradient>
<rect width="${w}" height="${h}" fill="${C.base}"/>
<rect width="${w}" height="${h}" fill="url(#dots)" mask="url(#dotMask)"/>
<rect width="${w}" height="${h}" fill="url(#spot)"/>`;
}

// ---------------------------------------------------------------- mark

// Logo mark: a "u" whose two stems end in the lead (an open ring, the teacher)
// and the understudy (the orange dot, ready to step in).
function markShape() {
  return `<rect width="64" height="64" rx="16" fill="${C.paper}"/>
  <path d="M20 24 V35 C 20 52, 44 52, 44 35 V24" fill="none" stroke="${C.base}" stroke-width="6.5" stroke-linecap="round"/>
  <circle cx="20" cy="17" r="6.5" fill="${C.paper}" stroke="${C.ink}" stroke-width="3.5"/>
  <circle cx="44" cy="17" r="6.5" fill="${C.orange}" stroke="${C.ink}" stroke-width="3.5"/>`;
}
function mark(x, y, s) {
  return `<g transform="translate(${x} ${y}) scale(${s / 64})">${markShape()}</g>`;
}
function lockup(x, y, size = 44) {
  return `${mark(x, y, size)}
<text x="${x + size * 1.3}" y="${y + size * 0.73}" font-family="${DISPLAY}" font-weight="600" font-size="${size * 0.8}" fill="${C.onBase}">understudy</text>`;
}

function lines(x, y, arr, { size, lh, family = SANS, weight = 400, fill = C.ink }) {
  return arr
    .map(
      (t, i) =>
        `<text x="${x}" y="${y + i * lh}" font-family="${family}" font-weight="${weight}" font-size="${size}" fill="${fill}">${esc(t)}</text>`,
    )
    .join('\n');
}

function pill(xRight, cy, label, fg, bg) {
  const size = 13;
  const w = textW(label, size) + 40;
  const x = xRight - w;
  return `<rect x="${x}" y="${cy - 13}" width="${w}" height="26" rx="13" fill="${bg}"/>
<path d="M${x + 12} ${cy} l4 4 l8 -8" fill="none" stroke="${fg}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
<text x="${x + 30}" y="${cy + 4.5}" font-family="${SANS}" font-weight="600" font-size="${size}" fill="${fg}">${esc(label)}</text>`;
}

// ---------------------------------------------------------------- card pieces (640 wide units)

function skillRow(y) {
  const name = 'SKILL.md';
  return `<rect x="24" y="${y}" width="592" height="46" rx="10" fill="#FAFCFC" stroke="${C.line}"/>
<g transform="translate(39 ${y + 12})"><path d="M0 0 H11 L16 5 V22 H0 Z" fill="none" stroke="${C.orange}" stroke-width="2" stroke-linejoin="round"/><path d="M11 0 V5 H16" fill="none" stroke="${C.orange}" stroke-width="2" stroke-linejoin="round"/></g>
<text x="66" y="${y + 28.5}" font-family="${MONO}" font-size="16" fill="${C.ink}">${name}</text>
<text x="${66 + name.length * 8.8 + 12}" y="${y + 28.5}" font-family="${SANS}" font-size="15" fill="${C.muted}">distilled by Opus 5.5</text>
${pill(604, y + 23, 'leakcheck: clean', C.green, C.greenWash)}`;
}

// Two bars for one student (no skill, distilled skill) with the Opus ceiling tick.
function studentBars(y, label, before, after, { x0 = 48, w = 544, labelW = 112 } = {}) {
  const tx = x0 + labelW;
  const tw = w - labelW - 52;
  const bar = (yy, pct, col) =>
    `<rect x="${tx}" y="${yy}" width="${tw}" height="16" rx="4" fill="${C.track}"/>
<rect x="${tx}" y="${yy}" width="${Math.max(6, (tw * pct) / 100)}" height="16" rx="4" fill="${col}"/>
<text x="${tx + tw + 10}" y="${yy + 13}" font-family="${SANS}" font-weight="600" font-size="14" fill="${C.ink}">${pct}%</text>`;
  const ox = tx + (tw * OPUS) / 100;
  return `<text x="${x0}" y="${y + 13}" font-family="${SANS}" font-weight="600" font-size="15" fill="${C.ink}">${label}</text>
${bar(y, before, C.blue)}
${bar(y + 22, after, C.orange)}
<line x1="${ox}" y1="${y - 5}" x2="${ox}" y2="${y + 43}" stroke="${C.ceiling}" stroke-width="2" stroke-dasharray="4 3"/>`;
}

function legend(x, y) {
  const item = (xx, col, t, dash = false) =>
    (dash
      ? `<line x1="${xx}" y1="${y - 5}" x2="${xx + 14}" y2="${y - 5}" stroke="${col}" stroke-width="2" stroke-dasharray="4 3"/>`
      : `<rect x="${xx}" y="${y - 11}" width="14" height="12" rx="3" fill="${col}"/>`) +
    `<text x="${xx + 20}" y="${y}" font-family="${SANS}" font-size="13.5" fill="${C.muted}">${esc(t)}</text>`;
  return (
    item(x, C.blue, 'no skill') +
    item(x + 94, C.orange, 'with the skill') +
    item(x + 222, C.ceiling, `Opus 5.5 ceiling ${OPUS}%`, true)
  );
}

// One student, the moment that matters (banner).
function resultCard(y, key, label) {
  return `<rect x="24" y="${y}" width="592" height="176" rx="12" fill="${C.paper}" stroke="${C.line}" stroke-width="1.5"/>
<text x="48" y="${y + 36}" font-family="${SANS}" font-weight="700" font-size="18" fill="${C.ink}">Success on 17 held-out tasks</text>
${legend(48, y + 66)}
${studentBars(y + 92, label, S[`${key}|C0`], S[`${key}|C1`])}
<text x="48" y="${y + 158}" font-family="${SANS}" font-size="13.5" fill="${C.muted}">Graded by re-querying a live developer instance after every run.</text>`;
}

function bannerWindow(x, y, scale) {
  const [key, label] = STUDENTS[1]; // the 9B: the clearest effect
  const body = `<rect width="640" height="272" rx="18" fill="${C.paper}"/>
${skillRow(22)}
${resultCard(84, key, label)}`;
  return `<g transform="translate(${x} ${y}) scale(${scale})" filter="url(#shadow)">${body}</g>`;
}

// All three students (social preview).
function fullWindow(x, y, scale) {
  const W = 640;
  const H = 450;
  let bars = '';
  STUDENTS.forEach(([key, label], i) => {
    bars += studentBars(212 + i * 70, label, S[`${key}|C0`], S[`${key}|C1`]);
  });
  const status = 'graded on a live instance';
  const tw = textW(status, 13.5);
  const body = `<rect width="${W}" height="${H}" rx="18" fill="${C.paper}"/>
<text x="24" y="33" font-family="${SANS}" font-weight="600" font-size="15.5" fill="${C.ink}">understudy report</text>
<circle cx="${W - 24 - tw - 12}" cy="28" r="4.5" fill="${C.green}"/>
<text x="${W - 24}" y="33" text-anchor="end" font-family="${SANS}" font-size="13.5" fill="${C.muted}">${status}</text>
<line x1="0" y1="54" x2="${W}" y2="54" stroke="${C.line}"/>
${skillRow(72)}
<text x="26" y="156" font-family="${SANS}" font-weight="700" font-size="18" fill="${C.ink}">Success on 17 held-out tasks</text>
${legend(26, 182)}
${bars}
<text x="26" y="${H - 30}" font-family="${SANS}" font-size="13.5" fill="${C.muted}">Rates over 3 runs per task. Intervals and caveats are in the README.</text>`;
  return `<g transform="translate(${x} ${y}) scale(${scale})" filter="url(#shadow)">${body}</g>`;
}

const svg = (w, h, spotX, body) =>
  `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">
<title>understudy: measuring skill distillation from a frontier model to small local models</title>
${defs()}
${background(w, h, spotX)}
${body}
</svg>
`;

function banner(w, h) {
  const cw = 560;
  const cx = w - 64 - cw;
  const body = `
${lockup(64, 52, 44)}
${lines(62, 176, ['Teach a small model the part.', 'Then grade it.'], { size: 40, lh: 48, family: DISPLAY, weight: 600, fill: C.onBase })}
<text x="64" y="274" font-family="${SANS}" font-size="17" fill="${C.onBaseSoft}">Open-source eval harness for distilled agent skills.</text>
${bannerWindow(cx, 24, cw / 640)}`;
  return svg(w, h, cx + cw / 2, body);
}

function landscape(w, h) {
  const ww = 560;
  const wx = w - 72 - ww;
  const body = `
${lockup(72, 64, 44)}
${lines(70, 214, ['Teach a small', 'model the part.', 'Then grade it.'], { size: 60, lh: 64, family: DISPLAY, weight: 600, fill: C.onBase })}
${lines(72, 416, ['Opus 5.5 distils its own work into skills.', 'Local models run held-out tasks with and without.', 'Every run graded on a live instance.'], { size: 19.5, lh: 30, fill: C.onBaseSoft })}
<text x="72" y="576" font-family="${SANS}" font-weight="600" font-size="17" fill="${C.onBase}">${URL}</text>
${fullWindow(wx, (h - 450 * (ww / 640)) / 2 + 4, ww / 640)}`;
  return svg(w, h, wx + ww / 2, body);
}

function markOnly(s) {
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${s}" height="${s}" viewBox="0 0 64 64">
<title>understudy</title>
${markShape()}
</svg>
`;
}

const files = {
  'github-social-preview.svg': landscape(1280, 640),
  'readme-banner.svg': banner(1280, 320),
  'mark.svg': markOnly(512),
};
for (const [name, content] of Object.entries(files)) {
  writeFileSync(join(OUT, name), content);
}
console.log(`wrote ${Object.keys(files).join(', ')}; Opus ${OPUS}%`);
