// basemap_tiles.py 呼叫：用無頭 Chromium 打開 basemap_tiles.html，依工作清單一塊一塊截圖。
// node basemap_tiles_render.mjs <伺服器網址> <jobs.json>；jobs.json 每項 {theme, z, lon, lat, size, out}（size 是 CSS px 的正方形邊長，z 是 Leaflet 縮放）
// node basemap_tiles_render.mjs --check：fetch.py 檢查工具裝好沒，用和畫圖相同的方式找 playwright、開瀏覽器。
// 結束碼 0 可用；1 找不到 playwright（或套件壞了）；2 開不了瀏覽器
import { createRequire } from "module";
import { readFileSync, existsSync, renameSync } from "fs";
const check = process.argv[2] === "--check";
let chromium;
try {
  ({ chromium } = createRequire(import.meta.url)("playwright"));
} catch (e) {
  if (!check) throw e;
  console.error(e.message);
  process.exit(1);
}
const launch = () => chromium.launch({ args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
if (check) {
  try {
    await (await launch()).close();
    process.exit(0);
  } catch (e) {
    console.error(e.message);
    process.exit(2);
  }
}
const [url, jobsFile] = process.argv.slice(2);
const jobs = JSON.parse(readFileSync(jobsFile, "utf-8")).filter(j => !existsSync(j.out));
const browser = await launch();
const page = await browser.newPage({ viewport: { width: 2048, height: 2048 }, deviceScaleFactor: 2 });
page.on("pageerror", e => console.log("pageerror:", e.message));
await page.goto(url + "/basemap_tiles.html");
let i = 0;
for (const j of jobs) {
  const t0 = Date.now();
  await page.setViewportSize({ width: j.size, height: j.size });
  await page.evaluate(([t, w, lon, lat]) => window.setup(t, w, w, lon, lat), [j.theme, j.size, j.lon, j.lat]);
  // Leaflet 的 256px 圖磚在縮放 z 時，和 MapLibre（512px 向量圖磚）的縮放 z − 1 是同一個比例
  await page.evaluate(([a, b, c]) => window.shot(a, b, c), [j.lon, j.lat, j.z - 1]);
  // 先寫暫存檔再改名：寫到一半被中斷時沒有半張的塊圖，續跑會重畫
  await page.screenshot({ path: j.out + ".part.png", clip: { x: 0, y: 0, width: j.size, height: j.size } });
  renameSync(j.out + ".part.png", j.out);
  console.log(`${++i}/${jobs.length} ${j.theme} z${j.z} ${Math.round((Date.now() - t0) / 1000)}s`);
}
await browser.close();
