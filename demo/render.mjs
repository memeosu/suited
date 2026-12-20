// Renders demo/index.html to video, one screenshot per frame.
//   node demo/render.mjs                 -> demo/out/suited-demo.mp4 (1920x1080, 30 fps)
//   node demo/render.mjs --stills 2,8,13 -> demo/out/still-<t>.png for a quick look
// Needs Playwright with Chromium, and ffmpeg on the PATH. Set CHROMIUM to use a specific browser.
import { createRequire } from "node:module";
import { existsSync, mkdirSync, rmSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

// Loaded with require so NODE_PATH can point at a global Playwright install.
const { chromium } = createRequire(import.meta.url)("playwright");
const here = dirname(fileURLToPath(import.meta.url));
const out = join(here, "out");
const FPS = 30;
const stillsArg = process.argv.indexOf("--stills");
mkdirSync(out, { recursive: true });

const browser = await chromium.launch(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {});
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
await page.goto(pathToFileURL(join(here, "index.html")).href + "?still");
await page.evaluate(() => window.ready);
const duration = await page.evaluate(() => window.DURATION);

if (stillsArg > -1) {
  for (const t of process.argv[stillsArg + 1].split(",").map(Number)) {
    await page.evaluate((x) => window.render(x), t);
    await page.screenshot({ path: join(out, `still-${t}.png`) });
  }
} else {
  const frames = join(out, "frames");
  rmSync(frames, { recursive: true, force: true });
  mkdirSync(frames, { recursive: true });
  const n = Math.round(duration * FPS);
  for (let i = 0; i < n; i++) {
    await page.evaluate((x) => window.render(x), i / FPS);
    await page.screenshot({ path: join(frames, `${String(i).padStart(5, "0")}.png`) });
    if (i % 150 === 0) console.log(`frame ${i} / ${n}`);
  }
  const mp4 = join(out, "suited-demo.mp4");
  // The soundtrack is optional: without it the video is silent.
  const track = join(here, "audio", "soundtrack.mp3");
  const audio = existsSync(track)
    ? ["-i", track, "-af", `loudnorm=I=-16:TP=-1.5,afade=t=in:d=0.3,afade=t=out:st=${duration - 1.5}:d=1.5`,
       "-c:a", "aac", "-b:a", "160k", "-shortest"]
    : [];
  const r = spawnSync("ffmpeg", ["-v", "error", "-y", "-framerate", String(FPS), "-i", join(frames, "%05d.png"),
    ...audio, "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", mp4],
    { stdio: "inherit" });
  if (r.status !== 0) process.exit(r.status ?? 1);
  console.log("wrote", mp4);
}
await browser.close();
