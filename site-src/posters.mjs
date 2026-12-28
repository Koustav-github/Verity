// Photographs the first frame of every scene for the page to show while the real one loads. Run
// `npm run posters` after changing a scene. Needs Chrome; set CHROME if it's somewhere unusual.
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import puppeteer from "puppeteer-core";
import sharp from "sharp";

const SITE = path.join(import.meta.dirname, "../site");
const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".webp": "image/webp", ".woff2": "font/woff2" };
const server = http.createServer((request, response) => {
  const file = path.join(SITE, new URL(request.url, "http://site").pathname);
  if (!file.startsWith(SITE + path.sep) || !fs.existsSync(file)) return response.writeHead(404).end();
  response.writeHead(200, { "content-type": TYPES[path.extname(file)] ?? "application/octet-stream" }).end(fs.readFileSync(file));
}).listen(0, "127.0.0.1");
await new Promise((resolve) => server.on("listening", resolve));

const browser = await puppeteer.launch({
  executablePath: process.env.CHROME ?? "C:/Program Files/Google/Chrome/Application/chrome.exe", args: ["--ignore-gpu-blocklist"],
});
// The wide one is wider than most screens and the tall one covers phones and small tablets, so
// they're nearly always cropped at the sides, where the framing still matches.
const SHAPES = { wide: { width: 2400, height: 1000 }, tall: { width: 800, height: 1000 } };
for (const [page, name] of [["index", "home"], ["models", "models"], ["training", "training"], ["roadmap", "roadmap"], ["docs", "docs"]]) {
  const html = path.join(SITE, `${page}.html`);
  const blurs = [];
  for (const [shape, viewport] of Object.entries(SHAPES)) {
    const tab = await browser.newPage();
    await tab.setViewport(viewport);
    await tab.goto(`http://127.0.0.1:${server.address().port}/${page}.html?still`, { waitUntil: "load" });
    await tab.addStyleTag({ content: ".top, .panel, .track::after, .story::before, .story::after, .view img { visibility: hidden !important } .view { background: none !important } .view canvas { transition: none !important }" });
    await tab.waitForSelector("canvas.ready", { timeout: 60000 });
    await new Promise((resolve) => setTimeout(resolve, 600));
    const shot = await tab.screenshot();
    await sharp(shot).webp({ quality: 68, effort: 6 }).toFile(path.join(SITE, "3d", `${name}-${shape}.webp`));
    const tiny = await sharp(shot).resize({ height: 20 }).blur(0.7).webp({ quality: 40 }).toBuffer();
    blurs.push(`--${shape}: url(data:image/webp;base64,${tiny.toString("base64")})`);
    await tab.close();
  }
  fs.writeFileSync(html, fs.readFileSync(html, "utf8").replace(/(<div class="view" style=")[^"]*"/, `$1${blurs.join("; ")}"`));
}
await browser.close();
server.close();
