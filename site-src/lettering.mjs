// Draws every page's headline as strokes that write themselves: npm run lettering
// The letters are our own, and live in letters.json. font.py makes the site's font from the same
// drawings. Units: baseline 100, x-height 40, capitals 2, all measured on the middle of a stroke 15
// wide. A letter is [width between its outer strokes, its strokes, a box to trim it to].
import fs from "fs";

const LETTERS = JSON.parse(fs.readFileSync(new URL("letters.json", import.meta.url), "utf8"));
// Where each headline breaks is chosen by hand. The dot on its last "i" is the lamp.
const HEADLINES = {
  index: ["Your model is", "trained. Let’s", "get it live."],
  models: ["Different", "models need", "different tests"],
  training: ["You train it.", "Verity tells you", "when to train", "again."],
  roadmap: ["Where Verity", "is going"],
  docs: ["From notebook", "to live model"],
  credits: ["Credits"],
};
const STROKE = 15, GAP = 19, SPACE = 30, PITCH = 142;
const REM = 46 / 903; // the home page's headline is 46rem wide; the rest are at most the same size
// Pairs that would otherwise leave a hole or touch.
const KERN = { Yo: -14, "t’": -8, "’s": -4, "r ": -8, ra: -6, it: 10, "t.": -4, et: 10, " t": 8, ve: -6, iv: -4, Ve: -6, ty: -4, rt: 14, st: 12, ot: 10, nt: 10, ff: -12, fe: -12, if: -6, "l ": 4, ro: -6, re: -6, " f": 4 };

function draw(lines) {
  const clips = {}, groups = [], text = lines.join("\n"), total = text.replace(/\s/g, "").length;
  let widest = 0, order = 0, at = 0;
  lines.forEach((line, row) => {
    let x = STROKE / 2 + (line[0] === "t" ? 9 : 0);
    [...line].forEach((letter, i) => {
      const kern = KERN[letter + line[i + 1]] ?? 0, place = at++;
      if (letter === " ") return void (x += SPACE + kern);
      const [width, strokes, clip] = LETTERS[letter];
      if (clip) clips[letter] = clip;
      const lamp = place === text.lastIndexOf("i");
      const paths = strokes.map((d, s) => `<path${lamp && s ? ' class="lamp"' : ""} pathLength="1" d="${d}"/>`).join("");
      const delay = Math.round((order++ / total) * 650);
      groups.push(`<g transform="translate(${+x.toFixed(1)} ${row * PITCH})"${clip ? ` clip-path="url(#cut-${letter})"` : ""} style="--d:${delay}ms">${paths}</g>`);
      x += width + STROKE + GAP + kern;
      widest = Math.max(widest, x - kern - GAP - STROKE / 2);
    });
    at++; // the line break
  });
  const defs = Object.entries(clips).map(([l, [x, y, w, h]]) => `<clipPath id="cut-${l}"><path d="M${x} ${y}h${w}v${h}h${-w}z"/></clipPath>`).join("");
  const w = Math.ceil(widest), h = (lines.length - 1) * PITCH + 152;
  // No wider than the column, and no taller than leaves room for the paragraph under it.
  const rem = Math.min(w * REM, 46, (23 * w) / h);
  return `<svg class="lettering" viewBox="0 -6 ${w} ${h}" style="--w:${rem.toFixed(1)}rem;--v:${((rem / 46) * 100).toFixed(0)}vh" aria-hidden="true"><defs>${defs}</defs>${groups.join("")}</svg>`;
}

for (const [name, lines] of Object.entries(HEADLINES)) {
  const page = new URL(`../site/${name}.html`, import.meta.url), html = fs.readFileSync(page, "utf8");
  if (!/<h1>.*<\/h1>/.test(html)) throw new Error(`No headline found in ${name}.html`);
  const h1 = `<h1><span class="visually-hidden">${lines.join(" ")}</span>${draw(lines)}</h1>`;
  fs.writeFileSync(page, html.replace(/<h1>.*<\/h1>/, () => h1));
  console.log(name, `${(h1.length / 1024).toFixed(1)} KB`);
}
