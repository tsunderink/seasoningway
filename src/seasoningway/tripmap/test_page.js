// 地圖頁的瀏覽器煙霧測試，由 test_tripmap.py 呼叫：node test_page.js <index.html>
// 桌面與手機檢查初始行程、三個分頁、一張展開的卡片和地圖收合，桌面再檢查已存行程與資料庫同步的優先順序、頁首卡片隨日期的變化。
// 判斷對不對由 test_tripmap.py 做。MapLibre 用和頁面 CDN 相同的版本，由本機套件提供。
const { pathToFileURL } = require('node:url');
const path = require('node:path');
let chromium;
try { ({ chromium } = require('playwright')); } catch (e) { skip('沒有 Node 的 playwright 套件'); }
let maplibre;
try { maplibre = require.resolve('maplibre-gl/dist/maplibre-gl.js'); } catch (e) { skip('沒有 Node 的 maplibre-gl 套件'); }

function skip(why) { console.log(JSON.stringify({ skip: why })); process.exit(0); }

async function launch() {
  try { return await chromium.launch(); } catch (e) {}
  try { return await chromium.launch({ channel: 'chrome' }); } catch (e) {}  // 沒下載 Playwright 的瀏覽器時用系統的 Chrome
  skip('playwright 找不到可以用的 Chromium 或 Chrome');
}

const SIZES = { desktop: { width: 1280, height: 900 }, phone: { width: 390, height: 844 } };
const routeLibs = ctx => ctx.route('https://cdnjs.cloudflare.com/ajax/libs/maplibre-gl/5.24.0/maplibre-gl.js', route => route.fulfill({ path: maplibre, contentType: 'application/javascript' }));
const planCards = page => page.evaluate(() => {
  const cards = kind => Array.from(document.querySelectorAll(`#list .mini[data-kind="${kind}"]`),
    ({ dataset }) => [dataset.day, dataset.id]);
  return { stops: cards('plan'), stays: cards('stay') };
});

async function savedPlans(browser, url) {
  const runScenario = async (local, saved) => {
    const ctx = await browser.newContext({ viewport: SIZES.desktop });
    try {
      await routeLibs(ctx);
      await ctx.addInitScript(({ local, saved }) => {
        if (local !== null) localStorage.setItem('test-plan', JSON.stringify(local));
        window.testPlanWrites = 0;
        window.claude = { use: async () => ({ doc: path => {
          const value = path === 'plan/itinerary' ? saved : null;
          return {
            get: async () => ({ exists: value !== null, data: () => value }),
            onSnapshot: () => {},
            set: async () => { if (path === 'plan/itinerary') window.testPlanWrites++; },
          };
        } }) };
      }, { local, saved });
      const page = await ctx.newPage();
      const errors = [];
      page.on('pageerror', e => errors.push(String(e)));
      await page.goto(url, { waitUntil: 'domcontentloaded' });
      await page.waitForFunction(() => document.querySelector('#plansync')?.textContent.startsWith('已'));
      const cards = await planCards(page);
      const writes = await page.evaluate(() => window.testPlanWrites);
      if (errors.length) throw new Error(errors.join('\n'));
      return { cards, writes };
    } finally {
      await ctx.close();
    }
  };
  const empty = { days: {}, updated: '2099-01-02T00:00:00Z' };
  const remote = { days: { '2099-01-01': { stay: 'inn' } } };
  const { cards: local } = await runScenario(empty, null);
  const { cards: fromDb } = await runScenario(null, remote);
  const { cards: newerLocal } = await runScenario(empty, { ...remote, updated: '2099-01-01T00:00:00Z' });
  // 瀏覽器的晚 0.5 秒，資料庫的沒寫毫秒：照字串比會以為資料庫的較新
  const { cards: halfSecond } = await runScenario({ days: {}, updated: '2099-01-02T00:00:00.500Z' }, { ...remote, updated: '2099-01-02T00:00:00Z' });
  const { cards: fallback, writes: fallbackWrites } = await runScenario(null, null);
  return { local, remote: fromDb, newerLocal, halfSecond, fallback, fallbackWrites };
}

// 資料庫裡的是時鐘較快的裝置寫的：這台之後加星號、改行程、復原，時間都要比它晚。兩邊都沒有時間時，不說已經同步
async function clockSkew(browser, url) {
  const run = async (docs, act) => {
    const ctx = await browser.newContext({ viewport: SIZES.desktop });
    try {
      await routeLibs(ctx);
      await ctx.addInitScript(docs => {
        window.testWrites = [];
        window.claude = { use: async () => ({ doc: path => ({
          get: async () => ({ exists: !!docs[path], data: () => docs[path] }), set: async d => { window.testWrites.push([path, d.updated]); },
          onSnapshot: f => { if (docs[path]) setTimeout(() => f({ exists: true, metadata: { hasPendingWrites: false }, data: () => docs[path] }), 50); },
        }) }) };
      }, docs);
      const page = await ctx.newPage(), errors = [];
      page.on('pageerror', e => errors.push(String(e)));
      await page.goto(url, { waitUntil: 'domcontentloaded' });
      await page.waitForFunction(() => document.querySelector('#plansync')?.textContent.startsWith('已'));
      await page.waitForTimeout(200);
      const r = await act(page);
      if (errors.length) throw new Error(errors.join('\n'));
      return r;
    } finally {
      await ctx.close();
    }
  };
  const updated = '2199-01-01T00:00:00.000Z';
  return {
    ahead: await run({ 'plan/stars': { ids: [], updated }, 'plan/itinerary': { days: { '2099-01-01': { ids: ['temple'] } }, updated } }, async page => {
      await page.evaluate(() => { setStars(['temple'], true); const snap = JSON.stringify(plan); addStop('temple', 2, null); commitPlan('改', snap); });
      const moved = await page.evaluate(() => plan.updated);
      await page.getByRole('button', { name: '復原' }).click();
      const undone = await page.evaluate(() => plan.updated);
      await page.waitForTimeout(1000);
      return { stars: await page.evaluate(() => starAt), moved, undone, writes: await page.evaluate(() => window.testWrites.sort()) };
    }),
    noTime: await run({ 'plan/stars': { ids: ['temple'] } }, page => page.evaluate(() => syncText)),
  };
}

// 外觀存在 artifact 資料庫（prefs/appearance）：瀏覽器沒留住時照資料庫的；瀏覽器裡的比較新就寫回資料庫；在頁面上選了也寫進去
async function savedLooks(browser, url) {
  // fail：每次寫入要丟的錯誤代碼（依序，null 是成功，用完就都成功；'hang' 是一直不回應、'late' 是 2.2 秒後才寫成）；opts.slow：晚一點才連上資料庫；opts.push：最後模擬其他裝置寫入；opts.other：最後模擬其他分頁只改時間（opts.stay：之後這頁不再選）
  const run = async (local, saved, click, fail = [], opts = {}) => {
    const ctx = await browser.newContext({ viewport: SIZES.phone, colorScheme: 'dark' });
    try {
      await routeLibs(ctx);
      if (opts.fast) await ctx.addInitScript(() => { const real = window.setTimeout; window.setTimeout = (f, ms, ...a) => real(f, ms === 15000 ? 300 : ms, ...a); });  // 不真的等到逾時
      await ctx.addInitScript(({ local, saved, fail, slow }) => {
        if (!sessionStorage.getItem('test-init')) {  // 重新整理時不重設
          sessionStorage.setItem('test-init', '1');
          Object.entries(local || {}).forEach(([k, v]) => localStorage.setItem(k, v));
        }
        window.testLooks = [];
        window.claude = { use: async () => ({ doc: path => ({
          get: async () => { if (slow && path === 'prefs/appearance') await new Promise(r => { window.testConnect = r; });
            const v = path === 'prefs/appearance' ? saved : null; return { exists: v !== null, data: () => v }; },
          onSnapshot: f => { if (path === 'prefs/appearance') window.testSnap = f; },
          set: async d => {
            if (path !== 'prefs/appearance') return;
            window.testBusy = (window.testBusy || 0) + 1; window.testMaxBusy = Math.max(window.testMaxBusy || 0, window.testBusy);
            try {
              await new Promise(r => setTimeout(r, 50));
              const code = fail.shift();
              if (code === 'hang') await new Promise(() => {});
              if (code === 'late') await new Promise(r => setTimeout(r, 2200)); else if (code) throw { code };
              window.testLooks.push(d);
            } finally { window.testBusy--; }
          },
        }) }) };
      }, { local, saved, fail, slow: opts.slow });
      const page = await ctx.newPage();
      const errors = [];
      page.on('pageerror', e => errors.push(String(e)));
      await page.goto(url, { waitUntil: 'domcontentloaded' });
      await page.waitForFunction(() => document.querySelector('#plansync')?.textContent.startsWith('已'));
      await page.waitForTimeout(300);
      const note = () => page.evaluate(() => document.getElementById('look-note').textContent), notes = [];
      if (opts.trace) await page.evaluate(() => { window.testNotes = []; new MutationObserver(() => window.testNotes.push([window.testLooks.length, document.getElementById('look-note').textContent]))
        .observe(document.getElementById('look-note'), { childList: true }); });
      if (click) {
        await page.getByRole('button', { name: '外觀' }).click();
        for (const name of [].concat(click)) {
          await page.getByRole('radio', { name }).click();
          notes.push(await note());
          await page.waitForTimeout(opts.gap || 0);
        }
        if (opts.slow) await page.evaluate(() => window.testConnect());
        await page.waitForTimeout(opts.wait || 1200);  // 連按幾下只寫一次，等 700 毫秒才寫
      }
      if (opts.push) { notes.push(await note()); await page.evaluate(d => window.testSnap({ exists: true, metadata: { hasPendingWrites: false }, data: () => d }), opts.push); }
      if (opts.settle) await page.waitForTimeout(opts.settle);
      if (opts.other) {
        await page.evaluate(at => { localStorage.setItem('seasoningway-appearance-at', at);
          dispatchEvent(new StorageEvent('storage', { key: 'seasoningway-appearance-at', newValue: at })); }, opts.other);
        if (!opts.stay) await page.getByRole('radio', { name: '淺色' }).click();
        await page.waitForTimeout(opts.stay || 1200);
      }
      const r = await page.evaluate(() => ({ attr: document.documentElement.getAttribute('data-sw-theme'), tpl: document.documentElement.getAttribute('data-template'),
        savedTpl: localStorage.getItem('seasoningway-template'), note: document.getElementById('look-note').textContent,
        writes: window.testLooks.map(d => [d.theme, d.template]), lastAt: window.testLooks.length ? window.testLooks.at(-1).updated : null }));
      if (opts.trace) r.trace = await page.evaluate(() => window.testNotes);
      if (opts.gap || opts.push || opts.slow || opts.notes) Object.assign(r, { notes, maxBusy: await page.evaluate(() => window.testMaxBusy || 0) });
      if (errors.length) throw new Error(errors.join('\n'));
      return r;
    } finally {
      await ctx.close();
    }
  };
  const remote = { theme: 'auto', template: 'index', updated: '2099-01-02T00:00:00Z' };
  const scenarios = {
    fromDb: () => run(null, remote),
    newerLocal: () => run({ 'seasoningway-theme': 'light', 'seasoningway-appearance-at': '2099-01-03T00:00:00Z' }, remote),
    oldLocal: () => run({ 'seasoningway-theme': 'light' }, null),
    picked: () => run(null, null, '深色'),
    ahead: () => run(null, { ...remote, template: '' }, '深色'),  // 資料庫的時間比這台裝置的時鐘晚：這次選的仍要記成較新的
    failed: () => run(null, null, '深色', ['permission-denied']),
    fresh: () => run(null, null),  // 連上了，還沒選過、資料庫也沒有
    retried: () => run(null, null, '深色', ['unavailable'], { wait: 3600, notes: true }),  // 暫時連不上：再試一次
    pickedWhileRetrying: () => run(null, null, ['深色', '淺色'], ['unavailable'], { gap: 1000, wait: 3600 }),  // 等重試時又選：同時只有一筆寫入
    pickedWhileWriting: () => run(null, null, ['深色', '淺色'], ['late'], { gap: 2500, wait: 1500, trace: true }),  // 第一筆寫入途中又選：第一筆寫完時不說已存
    hung: () => run(null, null, ['深色', '淺色'], ['hang'], { gap: 1300, fast: true }),  // 一直沒回應：逾時後還寫得進去
    late: () => run(null, null, ['深色', '淺色'], ['late'], { gap: 1300, wait: 2500, fast: true }),  // 逾時的那筆晚到、蓋掉新的：再寫一次新的
    lateOnly: () => run(null, null, '深色', ['late'], { wait: 4000, fast: true }),  // 逾時後才寫成，沒有更新的選擇：說明改回已存，不重寫
    slowNetwork: () => run(null, null, ['深色', '淺色'], ['late', 'late', 'late', 'late', 'late', 'late'], { gap: 1300, wait: 8000, fast: true }),  // 每筆都逾時才寫成：最後是新的，不會寫個不停
    lateAfterRemote: () => run(null, null, '深色', ['late'], { wait: 1400, fast: true, push: { ...remote, updated: '2199-01-01T00:00:00Z' }, settle: 3000 }),  // 逾時後換成另一台裝置較新的，舊的才寫成：補寫較新的
    failedThenRemote: () => run(null, null, '深色', ['permission-denied'], { push: { ...remote, updated: '2199-01-01T00:00:00Z' } }),
    early: () => run(null, { ...remote, updated: '2199-01-02T00:00:00Z' }, '深色', [], { slow: true }),  // 還沒連上就選：不被時鐘較快的裝置蓋掉
    otherTab: () => run(null, null, '深色', [], { other: '2199-01-01T00:00:00.000Z' }),  // 其他分頁只改了時間：下次選的比它晚
    otherTabWhileWriting: () => run(null, null, '深色', ['late'], { other: '2199-01-01T00:00:00.000Z', stay: 2500 }),  // 寫入途中其他分頁改了：說明不停在正在存
    numeric: () => run({ 'seasoningway-theme': 'light' }, { theme: 'dark', template: '', updated: 0 }),  // 時間不是字串：當成沒有時間
    bad: () => run(null, { theme: '<b>', template: 'nope', updated: '2099-01-02T00:00:00Z' }),
    migrated: () => run(null, { theme: 'light', template: '', updated: '1970-01-01T00:00:00.000Z' }),  // 另一台裝置寫進去的、這版以前選的
    noTime: () => run({ 'seasoningway-theme': 'light' }, { theme: 'dark', template: '' }),  // 資料庫沒有時間：比這版以前選的還舊
    olderDb: () => run({ 'seasoningway-theme': 'dark', 'seasoningway-appearance-at': '2099-01-02T00:00:00.500Z' }, remote),  // 字串比會以為資料庫的較新
  };
  const out = {}, names = Object.keys(scenarios);
  for (let i = 0; i < names.length; i += 4) await Promise.all(names.slice(i, i + 4).map(async n => { out[n] = await scenarios[n](); }));
  return out;
}

async function transferPlan(browser, url) {
  const source = await browser.newContext({ viewport: SIZES.desktop });
  await routeLibs(source);
  await source.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: async () => { throw new Error('Clipboard unavailable'); } } });
    const days = { '2099-01-04': { ids: ['temple', 'garden'], stay: 'inn' }, '2099-01-05': { ids: [], stay: 'inn' } };
    localStorage.setItem('test-plan', JSON.stringify({ days }));
  });
  const original = await source.newPage();
  await original.goto(url, { waitUntil: 'domcontentloaded' });
  const sourceCards = await planCards(original);
  await original.getByRole('button', { name: '匯出行程', exact: true }).click();
  const fallback = original.getByRole('textbox', { name: '行程字串' });
  await fallback.waitFor();
  const code = await fallback.inputValue();
  await source.close();

  const target = await browser.newContext({ viewport: SIZES.phone });
  try {
    await routeLibs(target);
    const page = await target.newPage();
    await page.goto(url, { waitUntil: 'domcontentloaded' });
    const before = await planCards(page);
    const open = () => page.getByRole('button', { name: '匯入行程', exact: true }).click();
    const input = page.getByRole('textbox', { name: '貼上行程字串' });
    const submit = async value => {
      await input.fill(value);
      await page.getByRole('button', { name: '覆蓋行程' }).click();
    };
    const replaceCode = change => {
      const payload = JSON.parse(code.slice('SWP1:'.length));
      change(payload);
      return 'SWP1:' + JSON.stringify(payload);
    };
    await open();
    await submit('SWP1:{');
    const malformed = await page.getByRole('alert').innerText();
    await submit(replaceCode(payload => { payload.trip[0] = 'other-trip'; }));
    const otherTrip = await page.getByRole('alert').innerText();
    await submit(replaceCode(payload => { payload.days['2099-01-04'].ids.push('missing-spot'); }));
    const missing = await page.getByRole('alert').innerText();
    await page.getByRole('button', { name: '取消', exact: true }).click();
    const rejected = await planCards(page);
    await open();
    await submit('  ' + code + '\n');
    const imported = await planCards(page);
    await page.getByRole('button', { name: '復原' }).click();
    const undone = await planCards(page);
    await open();
    await submit(code);
    await page.reload({ waitUntil: 'domcontentloaded' });
    return { sourceCards, oneLine: code.startsWith('SWP1:') && !code.includes('\n'), before, malformed,
      otherTrip, missing, rejected, imported, undone, reloaded: await planCards(page) };
  } finally {
    await target.close();
  }
}

// 頁首卡片照打開頁面那天的日期變：出發前、前一天、旅途中（按「看今天的行程」跳到那天）、結束後
async function headerCards(browser, url) {
  const out = {};
  for (const today of ['2098-11-01', '2098-12-22', '2098-12-23', '2098-12-29', '2098-12-30', '2098-12-31', '2099-01-02', '2099-02-10']) {
    const ctx = await browser.newContext({ viewport: SIZES.desktop });
    await routeLibs(ctx);
    const page = await ctx.newPage();
    await page.clock.setFixedTime(new Date(today + 'T10:00:00'));
    await page.goto(url, { waitUntil: 'domcontentloaded' });
    const r = await page.evaluate(() => ({ text: document.getElementById('summary').textContent, hidden: document.getElementById('summary').hidden,
      links: Array.from(document.querySelectorAll('#summary .todo a'), a => [a.textContent, a.getAttribute('href')]),
      order: Array.from(document.querySelectorAll('#summary .sc:not(.roads) .todo .by'), e => e.textContent),
      late: Array.from(document.querySelectorAll('#summary .late'), e => e.textContent) }));
    const go = page.getByRole('button', { name: '看今天的行程' });
    if (await go.count()) { await go.click(); Object.assign(r, await page.evaluate(() => ({ activeDay, focused: document.activeElement.id }))); }
    if (today === '2098-12-31') {  // 開著過夜：回到頁面時重算
      await page.clock.setFixedTime(new Date('2099-01-02T08:00:00'));
      r.nextDay = await page.evaluate(() => { document.dispatchEvent(new Event('visibilitychange')); return document.getElementById('summary').textContent; });
    }
    out[today] = r;
    await ctx.close();
  }
  return out;
}

// 窄畫面的頁首：收成一行摘要，點開（滑鼠、鍵盤）才有卡片；旅途中按左邊跳到那天；封路和今明到期的免費取消收起時也寫出來。寬畫面沒有摘要
async function phoneHeader(browser, url) {
  const run = async (today, size, roads) => {
    const ctx = await browser.newContext({ viewport: size, timezoneId: 'Asia/Tokyo' });  // 路況過了多久照時區算：固定時區
    try {
      await routeLibs(ctx);
      const page = await ctx.newPage();
      await page.clock.setFixedTime(new Date(today + 'T10:00:00+09:00'));
      await page.goto(url, { waitUntil: 'domcontentloaded' });
      if (roads) await page.evaluate(d => remoteRoads(d), roads);
      const state = () => page.evaluate(() => { const box = s => document.querySelector(s).getBoundingClientRect(), on = e => !!e.offsetParent, more = document.getElementById('sum-more');
        return { line: on(document.getElementById('sumline')), day: on(document.getElementById('sum-day')) ? document.getElementById('sum-day').textContent : '', rows: [...document.querySelectorAll('#sum-text .row')].map(e => e.textContent),
          cards: on(document.getElementById('summary')), expanded: more.getAttribute('aria-expanded'), height: more.getBoundingClientRect().height,
          tabs: box('#views').bottom <= innerHeight, map: box('#map').bottom <= innerHeight, plan: box('#planhead .day-title').bottom <= innerHeight }; });
      const r = { closed: await state() };
      if (!r.closed.line) return r;
      await page.focus('#sum-more'); await page.keyboard.press('Enter');
      r.open = await state();
      await page.evaluate(() => summaryUI());  // 重畫卡片：焦點、展開都留著
      r.kept = await page.evaluate(() => document.activeElement.id + ' ' + document.getElementById('top-more').classList.contains('open'));
      await page.keyboard.press('Space');
      r.again = await state();
      if (r.closed.day) { await page.click('#sum-day'); r.jumped = await page.evaluate(() => [activeDay, document.activeElement.id]); }
      return r;
    } finally {
      await ctx.close();
    }
  };
  const phone = { width: 390, height: 664 }, road = { road: '甲道', points: [[35, 135], [35, 135.01]] };
  const roads = { checked: '2098-12-29T09:00:00+09:00', items: [{ ...road, state: 'closed' }, { ...road, state: 'restricted' }] };
  return { stale: await run('2098-12-29', phone, { checked: '2098-12-26T09:00:00+09:00', items: [] }), before: await run('2098-12-10', phone), due: await run('2098-12-29', phone, roads), during: await run('2099-01-02', phone), after: await run('2099-02-10', phone),
    se: await run('2098-12-29', { width: 375, height: 667 }), wide: await run('2098-12-29', SIZES.desktop) };
}

// 搜尋景點：和篩選一起生效、地圖跟著篩、收合的地區展開又恢復、組字時不算、沒結果的說明；操作說明的「？」
async function searchAndHelp(browser, url) {
  const ctx = await browser.newContext({ viewport: SIZES.phone });
  try {
    await routeLibs(ctx);
    const page = await ctx.newPage(), r = {}, errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    await page.addInitScript(() => localStorage.setItem('test-plan', JSON.stringify({ updated: '2099-01-01T00:00:00Z', days: { '2099-01-02': { ids: [], stay: 'inn' } } })));
    await page.goto(url, { waitUntil: 'domcontentloaded' });
    await page.click('#view-list');
    const state = () => page.evaluate(() => ({ rows: [...document.querySelectorAll('#list .mini')].filter(e => e.offsetParent).map(e => e.dataset.id).sort(), pool: marks.filter(m => m.kind === 'near').map(m => m.id).sort(),
      saved: localStorage.getItem('test-folded'), empty: (document.querySelector('.near-empty') || {}).textContent || '', clear: !document.getElementById('q-x').hidden }));
    const search = async v => { await page.fill('#q', v); await page.waitForTimeout(250); return state(); };
    r.all = await state();
    await page.click('.grp-h');
    r.folded = await state();
    for (const [k, v] of Object.entries({ name: 'ｓｈｉｎｓｅｋａｉ', local: '寺 本堂', region: '測試県', cat: '景点', both: '測試 observatory', none: '查無此地', hotel: 'inn' })) r[k] = await search(v);
    await search('temple');
    await page.click('.grp-h');  // 搜尋途中收合：不存
    r.searchFold = await state();
    await page.click('#q-x');
    r.cleared = { ...await state(), focus: await page.evaluate(() => document.activeElement.id) };
    await page.click('.grp-h');
    await page.evaluate(() => setTier(5));
    r.filtered = await search('temple');
    await page.click('[data-clear="others"]');
    r.othersCleared = await state();
    await page.evaluate(() => setTier(3));
    await page.click('#shown button');
    r.allCleared = { ...await state(), q: await page.inputValue('#q') };
    // 組字中的字不算，選好字才算
    r.composing = await page.evaluate(async () => {
      const q = document.getElementById('q'), wait = () => new Promise(f => setTimeout(f, 250)), type = (v, isComposing) => { q.value = v; q.dispatchEvent(new InputEvent('input', { isComposing, bubbles: true })); };
      q.dispatchEvent(new CompositionEvent('compositionstart')); type('ㄇ', true); await wait();
      const during = [...qTerms]; type('temple', true); q.dispatchEvent(new CompositionEvent('compositionend')); await wait();
      return [during, qTerms];
    });
    // 打完字馬上換分頁：字照樣套用，新的分頁不重畫、不跳走
    await page.evaluate(() => setQuery(''));
    r.switched = await page.evaluate(async () => {
      const q = document.getElementById('q'); q.value = 'temple'; q.dispatchEvent(new InputEvent('input', { bubbles: true }));
      document.getElementById('view-hotels').click();
      const el = document.getElementById('lvhead'), y = scrollY; await new Promise(f => setTimeout(f, 300));
      const same = el.isConnected && scrollY === y;
      q.value = 'x'; q.dispatchEvent(new CompositionEvent('compositionend')); await new Promise(f => setTimeout(f, 300));  // 換了分頁才選好字
      const still = el.isConnected && scrollY === y; setQuery('temple'); document.getElementById('view-list').click();
      return [same, still, [...document.querySelectorAll('#list .mini')].map(e => e.dataset.id)];
    });
    // 從頁首開始搜尋：清除後回到頁首
    r.top = await page.evaluate(() => { setQuery(''); document.getElementById('list').style.minHeight = '3000px'; scrollTo(0, 0); setQuery('temple'); const down = scrollY > 0; setQuery(''); return [down, scrollY]; });
    await page.evaluate(() => { document.getElementById('list').style.minHeight = ''; });
    r.same = await page.evaluate(() => [['稻荷', '稲荷'], ['姬路', '姫路'], ['関ヶ原', '関ケ原'], ['樹冰', '樹氷'], ['豬鼻', '猪鼻'], ['五ヵ所', '五カ所'], ['貓', '猫']].every(([a, b]) => foldText(a) === foldText(b)));
    r.size = await page.evaluate(() => parseFloat(getComputedStyle(document.getElementById('q')).fontSize));
    await page.focus('#q'); await page.keyboard.press('Escape');
    r.esc = await page.inputValue('#q');
    // 說明：排過行程時收起，按一下打開、再按或 Esc 關；住宿的說明照樣顯示
    r.help = {};
    // 「？」看得見的圓圈要和標題字相稱：三種版型各量一次（直接改屬性，量完還原）
    r.helpSize = await page.evaluate(() => { const root = document.documentElement, was = root.getAttribute('data-template');
      const got = ['', 'town', 'index'].map(t => { if (t) root.setAttribute('data-template', t); else root.removeAttribute('data-template');
        const b = document.querySelector('.helpbtn'), q = b.getBoundingClientRect(); return [q.width, q.height, parseFloat(getComputedStyle(b.parentElement).fontSize)]; });
      if (was === null) root.removeAttribute('data-template'); else root.setAttribute('data-template', was);
      return got; });
    for (const v of ['view-days', 'view-list', 'view-hotels']) {
      await page.click('#' + v);
      const b = page.getByRole('button', { name: '操作說明' }), shown = () => page.evaluate(() => [!document.getElementById('help').hidden, document.querySelector('[data-help]').getAttribute('aria-expanded')].join());
      const got = [await shown()];
      await b.click(); got.push(await shown()); await b.click(); got.push(await shown());
      await b.click(); await page.keyboard.press('Escape'); got.push(await shown());
      r.help[v] = got;
    }
    r.lodgingNote = await page.evaluate(() => document.querySelector('#lvhead .day-note').textContent === PAGE.texts.lodging_note);
    r.emptyPlan = await page.evaluate(() => { delete helpOn[view]; plan = cleanPlan({ days: {} }); render(); return !document.getElementById('help').hidden; });
    // 空行程排進第一個點：說明還開著，按一下就關
    r.firstStop = await page.evaluate(() => { const snap = JSON.stringify(plan); addStop('temple', 1, null); commitPlan('改', snap); document.querySelector('[data-help]').click(); return document.getElementById('help').hidden; });
    r.errors = errors;
    return r;
  } finally {
    await ctx.close();
  }
}

// 路況：沒有資料時只列連結；有資料時列封路、畫線，壞掉的欄位略過、文字跳脫；太久沒更新、旅程結束後
async function roadStatus(browser, url) {
  const run = async (now, saved) => {
    const ctx = await browser.newContext({ viewport: SIZES.phone, timezoneId: 'Asia/Tokyo' });
    try {
      await routeLibs(ctx);
      await ctx.addInitScript(saved => {
        window.claude = { use: async () => ({ doc: path => ({
          get: async () => ({ exists: false, data: () => null }), set: async () => {},
          onSnapshot: next => { if (path === 'live/roads') { window.testRoads = d => next({ exists: d !== null, data: () => d, metadata: {} }); window.testRoads(saved); } },
        }) }) };
      }, saved);
      const page = await ctx.newPage(), errors = [];
      page.on('pageerror', e => errors.push(String(e)));
      await page.clock.setFixedTime(new Date(now));
      await page.goto(url, { waitUntil: 'domcontentloaded' });
      await page.waitForFunction(() => NET !== null && window.testRoads);
      await page.waitForTimeout(100);
      const state = () => page.evaluate(() => {
        const card = document.querySelector('.sc.roads');
        return { text: card ? card.textContent : '', links: card ? Array.from(card.querySelectorAll('a'), a => a.getAttribute('href')) : [],
          late: card ? card.querySelectorAll('.late').length : 0, lines: Array.from(document.querySelectorAll('path.closure'), p => p.getAttribute('stroke-dasharray')),
          drawn: roadDoc ? roadDoc.items.map(x => x.line || null) : [], legend: document.getElementById('legend').textContent.includes('封閉'),
          injected: !!document.querySelector('.roads img'), wider: document.documentElement.scrollWidth - document.documentElement.clientWidth };
      });
      const r = await state();
      // 接在路段中間、短到兩端在同一段、路網只有繞遠路的替代道路
      r.cut = await page.evaluate(() => closureLine([[35.0, 135.002], [35.0, 135.008]], false).map(p => p.map(v => +v.toFixed(4))));
      r.back = await page.evaluate(() => closureLine([[35.0, 135.008], [35.0, 135.002]], false).map(p => p.map(v => +v.toFixed(4))));
      r.across = await page.evaluate(() => closureLine([[35.0, 135.2025], [35.0, 135.2175]], false).map(p => p.map(v => +v.toFixed(4))));
      const line = pts => page.evaluate(p => closureLine(p, false).map(q => q.map(v => +v.toFixed(4))), pts);
      r.beside = await line([[35.4, 135.0], [35.4, 135.05]]);  // 旁邊有平行的路
      r.via = await line([[35.4, 135.1], [35.41, 135.125], [35.4, 135.15]]);  // 平行的路比較短：靠中途點
      r.missing = await line([[35.407, 135.0], [35.407, 135.02]]);  // 封閉的路不在路網裡，旁邊有別的路
      r.hairpin = await line([[35.6, 135.0], [35.602, 135.0]]);
      const along = (pts, express) => page.evaluate(([p, x]) => { const l = closureLine(p, x);
        return { km: l.slice(1).reduce((a, q, i) => a + hav(l[i], q), 0), road: !!roadPath(p[0], p[1], x) }; }, [pts, express]);
      r.carriageways = await along([[35.8, 135.0], [35.80036, 135.06098]], true);
      r.fork = await along([[35.90036, 135.0], [35.9, 135.0333]], false);
      r.dual = await along([[36.0, 135.0], [36.0004, 135.03335]], false);
      r.junction = await along([[35.8, 135.05987], [35.8, 135.06431]], true);
      r.pastJunction = await along([[35.9, 134.9778], [35.9, 134.995]], false);
      r.crossing = await along([[35.70018, 135.00028], [35.69281, 135.0]], false);
      r.crossingFast = await along([[35.7509, 135.00277], [35.73381, 135.0]], true);
      r.loop = await along([[35.65022, 135.00006], [35.65, 134.99115]], false);
      r.sameJunction = await along([[35.7009, 134.99889], [35.7009, 135.00111]], false);
      r.nearLimit = await along([[36.20049, 135.0], [36.2, 135.02228]], false);
      r.detour = await page.evaluate(() => closureLine([[35.0, 135.3], [35.0, 135.32]], false));
      if (saved) {
        r.popup = await page.evaluate(() => { const l = closureLayer && closureLayer.getLayers()[1]; if (!l) return ''; l.openPopup(); return document.querySelector('.rc-pop').textContent; });
        await page.evaluate(() => window.testRoads(null));
        r.removed = await state();
      }
      r.errors = errors;
      return r;
    } finally {
      await ctx.close();
    }
  };
  const item = { road: '甲高速', section: '東～西', state: 'closed', express: true, reason: '大雪', period: '1/1 20:00 起', days: ['2099-01-02', '2099-12-31'],
    points: [[35.0, 135.1], [35.0, 135.12]], source: { title: '公告', url: 'https://example.com/notice' } };
  const saved = { checked: '2099-01-02T07:05:00+09:00', note: '乙縣的網站讀不到', items: [item,
    { ...item, road: '乙道', state: 'restricted', express: false, points: [[35.0, 135.0], [35.0, 135.01]], source: { title: 'x', url: 'javascript:alert(1)' } },
    { road: '<img src=x>', points: [[35.5, 135.5], [35.6, 135.6]] },  // 離路網太遠：畫直線
    { road: '沒座標', points: [['a', 1], [35, 135]] }, { section: '沒路名' }, null] };
  return {
    early: await run('2098-12-20T10:00:00+09:00', null),
    soon: await run('2098-12-28T10:00:00+09:00', null),
    fresh: await run('2099-01-02T09:00:00+09:00', saved),
    stale: await run('2099-01-03T09:00:00+09:00', { ...saved, items: [] }),
    unnamed: await run('2099-01-02T09:00:00+09:00', { ...saved, items: [{ section: '丙～丁' }] }),
    bad: await run('2099-01-02T09:00:00+09:00', { checked: 'x', items: 'y' }),
    after: await run('2099-02-10T09:00:00+09:00', saved),
  };
}

// 外部網站全部連不到（CDN、字體）：行程和地圖上的圖釘照樣看得到
async function offlineCdn(browser, url) {
  const ctx = await browser.newContext({ viewport: SIZES.phone });
  try {
    await ctx.route(/^https?:/, route => route.abort());
    const page = await ctx.newPage(), errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    await page.goto(url, { waitUntil: 'load' });
    return { plan: await planCards(page), pins: await page.locator('.leaflet-marker-icon.mk').count(), errors };
  } finally {
    await ctx.close();
  }
}

// 範圍極大的行程：手機上開頁時預讀的底圖圖磚，縮放要和地圖實際的起始縮放一致（受最小縮放 4 限制）。
// 索引裡每一級圖磚的位置相隔 99999，從 Range 看得出讀的是哪一級；繪圖程式擋掉，只剩預讀的請求
async function preloadZoom(browser, file) {
  const ctx = await browser.newContext({ viewport: SIZES.phone });
  try {
    const read = new Set(), index = {}, world = { north: 85, south: -85, west: -180, east: 180 };
    for (let z = 0; z < 5; z++) for (let x = 0; x < 2 ** z; x++) for (let y = 0; y < 2 ** z; y++) index[`w/${z}/${x}/${y}`] = [z * 99999, 3];
    const html = require('node:fs').readFileSync(file, 'utf8').replace(/^const BASE = (.*);$/m, (_, base) =>
      'const BASE = ' + JSON.stringify({ ...JSON.parse(base), wide: world, start: [-170, -60, 170, 75], sets: { w: [0, 4] }, index }) + ';');
    await ctx.route(/^https?:/, route => {
      const { pathname } = new URL(route.request().url()), range = /^bytes=(\d+)/.exec(route.request().headers().range || '');
      if (pathname === '/index.html') return route.fulfill({ contentType: 'text/html', body: html });
      if (range) read.add(Math.floor(Number(range[1]) / 4 * 3 / 99999));
      return route.abort();
    });
    const page = await ctx.newPage();
    await page.goto('http://page.test/index.html', { waitUntil: 'load' });
    await page.waitForTimeout(300);
    return { read: [...read], zoom: await page.evaluate(spots => { map.fitBounds(spots, { animate: false }); return Math.floor(map.getZoom() - 1); }, [[-60, -170], [75, 170]]) };
  } finally {
    await ctx.close();
  }
}

// 很窄的手機（320 點）：英文名稱只在一行真的放不下時才從字中間斷開，頁面不比視窗寬
async function narrowNames(browser, url) {
  const ctx = await browser.newContext({ viewport: { width: 320, height: 568 } });
  try {
    await routeLibs(ctx);
    await ctx.addInitScript(() => localStorage.setItem('test-plan', JSON.stringify({ updated: '2099-01-01T00:00:00Z', days: { '2099-01-02': { ids: ['garden'], stay: 'inn' } } })));
    const page = await ctx.newPage(), r = { split: [], wider: 0, seen: 0 };
    await page.clock.setFixedTime(new Date('2099-01-02T10:00:00'));  // 旅途中：頁首卡片也有地點名稱
    await page.goto(url, { waitUntil: 'domcontentloaded' });
    for (const id of ['view-list', 'view-hotels', 'view-days']) {
      await page.click('#' + id);
      const got = await page.evaluate(() => {
        const split = [], walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); let n, seen = 0;
        while ((n = walk.nextNode())) {
          if (!n.parentElement.offsetParent) continue;
          for (const m of n.data.matchAll(/Observatory|Residence|Shinsekai/g)) {
            const range = document.createRange(); range.setStart(n, m.index); range.setEnd(n, m.index + m[0].length); seen++;
            if (new Set(Array.from(range.getClientRects(), b => Math.round(b.top))).size > 1) split.push(n.parentElement.outerHTML.slice(0, 120));
          }
        }
        return { split, seen, wider: document.documentElement.scrollWidth - document.documentElement.clientWidth };
      });
      r.split.push(...got.split); r.seen += got.seen; r.wider = Math.max(r.wider, got.wider);
    }
    return r;
  } finally {
    await ctx.close();
  }
}

// 外觀：系統是深色時選淺色，重新整理後照舊、比 claude.ai 檢視器的 data-theme 優先；選回跟隨系統就清掉設定；
// 選只有淺色的版型就固定淺色、藏起深淺開關，選回標準恢復原本的深淺
async function appearance(browser, url) {
  const ctx = await browser.newContext({ viewport: SIZES.phone, colorScheme: 'dark' });
  try {
    await routeLibs(ctx);
    const page = await ctx.newPage();
    await page.goto(url, { waitUntil: 'domcontentloaded' });
    const state = () => page.evaluate(() => ({ dark: isDark(), attr: document.documentElement.getAttribute('data-sw-theme'),
      saved: localStorage.getItem('seasoningway-theme'), bg: getComputedStyle(document.body).backgroundColor,
      open: !document.getElementById('appear-pop').hidden, tpl: document.documentElement.getAttribute('data-template'),
      savedTpl: localStorage.getItem('seasoningway-template'), fonts: [...document.querySelectorAll('link[id^="font-"]')].map(l => l.id),
      modes: !!document.querySelector('[data-mode="light"]').offsetParent, loNote: !document.getElementById('lo-note').hidden }));
    const btn = page.getByRole('button', { name: '外觀' });
    const box = await btn.boundingBox();
    const r = { system: await state(), button: box && box.x >= 0 && box.x + box.width <= SIZES.phone.width };
    await btn.click();
    await page.getByRole('radio', { name: '淺色' }).click();
    r.light = await state();
    await page.keyboard.press('Escape');
    r.closed = await state();
    await page.reload({ waitUntil: 'domcontentloaded' });
    await page.evaluate(() => document.documentElement.setAttribute('data-theme', 'dark'));
    r.reloaded = await state();
    await btn.click();
    await page.getByRole('radio', { name: '跟隨系統' }).click();
    r.auto = await state();
    await page.getByRole('radio', { name: '小鎮插畫' }).click();  // 版型只有淺色：固定淺色、藏起深淺開關、這時才載入字體
    r.town = await state();
    await page.reload({ waitUntil: 'domcontentloaded' });
    r.townReloaded = await state();
    await btn.click();
    await page.getByRole('radio', { name: '標準' }).click();
    r.standard = await state();
    r.popup = await btn.getAttribute('aria-haspopup');
    await page.focus('#maptoggle');  // 用 Tab 移出選單就關
    r.tabbedOut = await state();
    await btn.click();
    await btn.focus();
    await page.keyboard.press('Escape');  // 焦點在按鈕上也能用 Esc 關
    r.escOnButton = await state();
    const other = await ctx.newPage();  // 另一個分頁改了外觀：這頁跟著換
    await other.goto(url, { waitUntil: 'domcontentloaded' });
    await other.getByRole('button', { name: '外觀' }).click();
    await other.getByRole('radio', { name: '淺色' }).click();
    await page.waitForFunction(() => document.documentElement.getAttribute('data-sw-theme') === 'light', null, { timeout: 5000 }).catch(() => {});
    r.synced = await state();
    await other.close();
    // 瀏覽器不讓網頁存資料：選深色、換版型再選回標準，仍是這次選的深色
    await page.evaluate(() => { Storage.prototype.setItem = Storage.prototype.removeItem = () => { throw new Error('blocked'); }; });
    await btn.click();
    await page.getByRole('radio', { name: '深色' }).click();
    await page.getByRole('radio', { name: '彩色索引' }).click();
    await page.getByRole('radio', { name: '標準' }).click();
    r.blocked = await state();
    return r;
  } finally {
    await ctx.close();
  }
}

// 看過的照片和底圖存在瀏覽器：再開一次頁面不再下載；這一版不用的會被整理掉，別的旅程的檔案不動。
// 照片、底圖要用 fetch 取得，file:// 不行，所以用假的 http 網址提供整個資料夾；底圖只讀一部分（HTTP Range，回 206）
async function photoCache(browser, file) {
  const fs = require('node:fs'), dir = path.dirname(file), served = [];
  let noRange = false, failBase = 0, noBase = false, badPhoto = false, sea = false;  // 主機不支援 Range（回整個檔）；底圖前幾次請求失敗；照片檔壞掉；畫面上全是海
  const ctx = await browser.newContext({ viewport: SIZES.phone });
  try {
    await routeLibs(ctx);
    await ctx.route('http://page.test/**', route => {
      const p = decodeURIComponent(new URL(route.request().url()).pathname), range = route.request().headers().range;
      served.push(p);
      const file = path.join(dir, p);  // 其他測試的頁面沒有照片、底圖：沒有的檔回 404
      if (!fs.existsSync(file) || (noBase && p.startsWith('/base/'))) return route.fulfill({ status: 404, body: '' });
      if (p.startsWith('/base/') && failBase > 0) { failBase--; return route.fulfill({ status: 503, body: '' }); }
      if (badPhoto && p.startsWith('/photos/')) return route.fulfill({ body: 'broken', contentType: 'image/webp' });
      if (sea && p === '/index.html') return route.fulfill({ contentType: 'text/html', body: fs.readFileSync(file, 'utf8').replace('"f/8/224/101":', '"rail":').replace('"h/8/224/101":', '"-":') });  // 索引裡沒有圖磚，只有鐵路那一段會請求（內容不是真的鐵路）
      const m = !noRange && range && /^bytes=(\d+)-(\d+)$/.exec(range);
      if (!m) return route.fulfill({ path: file });
      const body = fs.readFileSync(file).subarray(Number(m[1]), Number(m[2]) + 1);
      return route.fulfill({ status: 206, body, headers: { 'Content-Range': `bytes ${m[1]}-${m[2]}/${fs.statSync(file).size}` } });
    });
    const page = await ctx.newPage();
    const open = async () => {
      await page.goto('http://page.test/index.html', { waitUntil: 'domcontentloaded' });
      await page.evaluate(() => { const card = document.getElementById('card-temple'); fillMini(card); card.open = true; });
      await page.waitForFunction(() => document.querySelector('#card-temple img')?.src.startsWith('blob:'), null, { timeout: 5000 }).catch(() => {});
      // 向量底圖畫好：「載入地圖中⋯」和預覽圖都收掉
      await page.waitForFunction(() => !document.getElementById('maploading') && !document.querySelector('.pvimg'), null, { timeout: 15000 }).catch(() => {});
      return [await page.evaluate(() => document.querySelector('#card-temple img')?.src.slice(0, 5)),
        await page.evaluate(() => (SWB ? { gl: !!(glLayer && glLayer._gl.loaded()), drawn: SWB.T.drawn > 0, hit: SWB.T.hit, fail: SWB.T.fail } : null))];
    };
    const count = dir => served.filter(p => p.startsWith(dir)).length;
    const r = { first: await open(), firstDownloads: [count('/photos/'), count('/base/')] };
    r.second = await open();
    r.secondDownloads = [count('/photos/') - r.firstDownloads[0], count('/base/') - r.firstDownloads[1]];
    // 太久沒有任何一版用到的才刪；別一版頁面剛用過的（還沒記過時間的）留著。底圖的每一段跟著整份底圖（同一個雜湊）記
    r.keys = await page.evaluate(async () => {
      const mine = DATA.page.storage + ':', stale = mine + 'photos/old.webp#0', fresh = mine + 'photos/new.webp#0', other = 'other-trip:photos/a.webp#0';
      const oldTiles = mine + 'base/data.txt#old/f/1/0/0';
      await fileStore('readwrite', s => { [stale, fresh, other, oldTiles].forEach(k => s.put(new Blob(['x']), k));
        return s.put({ [stale]: 1, [mine + 'base/data.txt#old']: 1 }, mine + '#seen'); });
      pruneFiles();
      await new Promise(res => setTimeout(res, 300));
      const keys = await fileStore('readonly', s => s.getAllKeys());
      return [...new Set(keys.map(k => k.replace(/#.*/, '')))].sort().concat(keys.some(k => k.startsWith(mine + 'base/data.txt#old')) ? ['old tiles kept'] : []);
    });
    // 存著的照片壞了（解碼失敗）：重新下載一次並蓋掉
    if (r.first[0] === 'blob:') r.broken = await (async () => {
      await page.evaluate(() => fileStore('readwrite', s => s.getAllKeys().onsuccess = e => e.target.result
        .filter(k => k.includes(':photos/temple')).forEach(k => s.put(new Blob(['broken'], { type: 'image/webp' }), k))));
      const had = count('/photos/');
      await open();
      await page.waitForFunction(() => document.querySelector('#card-temple img')?.naturalWidth > 0, null, { timeout: 5000 }).catch(() => {});
      const width = await page.evaluate(() => document.querySelector('#card-temple img').naturalWidth), downloads = count('/photos/') - had;
      await open();
      return { width, downloads, again: count('/photos/') - had };
    })();
    // 主機上的照片本身就壞了：只重新下載一次，之後再畫卡片不再下載
    if (r.first[0] === 'blob:') r.badPhoto = await (async () => {
      badPhoto = true;
      await page.evaluate(() => fileStore('readwrite', s => s.getAllKeys().onsuccess = e => e.target.result.filter(k => k.includes(':photos/')).forEach(k => s.delete(k))));
      const had = count('/photos/');
      await open();
      for (let i = 0; i < 3; i++) {
        await page.waitForTimeout(200);
        await page.evaluate(() => { const card = document.getElementById('card-temple'); card.querySelector('.mbody').replaceChildren(); fillMini(card); });
      }
      await page.waitForTimeout(200);
      badPhoto = false;
      return count('/photos/') - had;
    })();
    // 在地圖上拖曳、放大後，向量底圖和 Leaflet（圖釘、路線）對齊：中心相同、縮放差 1，動畫留下的縮放已清掉
    if (!(await page.evaluate(() => !!glLayer))) return r;  // 沒有底圖的頁面
    await page.evaluate(() => map.setView([35.0, 135.0], 9, { animate: false }));
    await page.evaluate(() => map.zoomIn());  // 有動畫的放大
    await page.waitForTimeout(600);
    r.sync = await page.evaluate(() => { const g = glLayer._gl, c = map.getCenter(), d = g.getCenter();
      return { dz: map.getZoom() - g.getZoom(), dc: Math.abs(c.lat - d.lat) + Math.abs(c.lng - d.lng) < 1e-9, scaled: /scale/.test(glLayer._el.style.transform) }; });
    // 主機不支援 Range、第一次讀底圖失敗：等一下再讀，整個檔下載一次，讀到的圖磚存起來；再開頁面不再下載
    await page.evaluate(() => fileStore('readwrite', s => s.getAllKeys().onsuccess = e => e.target.result
      .filter(k => k.includes(':base/')).forEach(k => s.delete(k))));
    noRange = true; failBase = 1;
    const before = count('/base/');
    r.whole = (await open())[1];
    r.whole.times = await page.evaluate(() => SWB.T.whole);  // 整個讀完的次數；同時送出的其他請求收到回應就取消，不算
    const after = count('/base/');
    r.whole.again = (await open())[1].hit > 0 && count('/base/') === after && after - before >= 2;
    // 畫面上全是海、有請求失敗過（重試後成功）：照樣算畫好，預覽圖淡出
    await page.evaluate(() => fileStore('readwrite', s => s.clear()));
    noRange = false; sea = true; failBase = 1;
    await page.goto('http://page.test/index.html', { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => SWB.T.fail > 0, null, { timeout: 5000 }).catch(() => {});
    r.sea = await page.waitForFunction(() => !document.querySelector('.pvimg'), null, { timeout: 8000 }).then(() => true, () => false)
      && await page.evaluate(() => SWB.T.fail > 0 && SWB.T.drawn === 0);
    sea = false;
    // 沒有底圖檔（只上傳了 index.html）：不一再重試，很快收起「載入地圖中⋯」
    await page.evaluate(() => fileStore('readwrite', s => s.clear()));
    noBase = true;
    await page.goto('http://page.test/index.html', { waitUntil: 'domcontentloaded' });
    r.gone = await page.waitForFunction(() => !document.getElementById('maploading'), null, { timeout: 5000 }).then(() => true, () => false)
      && await page.evaluate(() => !!document.querySelector('.pvimg:not(.gone)'));  // 模糊的預覽圖留著，不變成空白
    return r;
  } finally {
    await ctx.close();
  }
}

// 按得到的範圍：從每個按鈕的中心往四邊找，不到 44×44、或中心被別的東西蓋住的列出來。放大到 200%（畫面寬度減半）時，三個分頁和展開的卡片都不能比視窗寬
async function hitAreas(browser, url) {
  const small = [], seen = new Set(), options = [], edges = [];
  const runs = [['iPhone SE', 375, 667, ''], ['iPhone SE', 375, 667, 'town'], ['iPhone SE', 375, 667, 'index'], ['iPad', 834, 1194, ''], ['iPad 橫放', 1194, 834, '']];
  const wide = await Promise.all(runs.map(async ([name, width, height, template]) => {
    const ctx = await browser.newContext({ viewport: { width, height }, hasTouch: true, isMobile: true });
    try {
      await routeLibs(ctx);
      await ctx.addInitScript(t => { if (t) localStorage.setItem('seasoningway-template', t); }, template);
      const page = await ctx.newPage();
      await page.goto(url, { waitUntil: 'domcontentloaded' });
      await page.addStyleTag({ content: 'footer { padding-bottom: 100vh !important; } .tray { position: static !important; }' });  // 最後幾列也捲得到畫面中間，不被固定的列蓋住
      const measure = async where => {
        const got = await page.evaluate(() => {
          const out = { all: [], small: [] };
          const scope = document.querySelector('dialog[open], .sheet, .appear-pop:not([hidden])') || document;
          for (const el of scope.querySelectorAll('button:not(:disabled), select, input, .gdir, .acts a')) {
            if (el.matches('.grip') || !el.getClientRects().length) continue;  // 拖曳把手刻意較窄（tripmap-ui.md）
            el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
            if (!el.closest('.toolbar, .fbar, .mapwrap')) scrollBy(0, -90);  // iPhone SE 的畫面正中間剛好是篩選列下緣
            const b = el.getBoundingClientRect(), x = b.x + b.width / 2, y = b.y + b.height / 2;
            const own = (dx, dy) => { const hit = document.elementFromPoint(x + dx, y + dy); return !!hit && el.contains(hit); };
            const reach = (dx, dy) => { let n = 0; while (n < 60 && own(dx * (n + .5), dy * (n + .5))) n += .5; return n; };
            const w = reach(-1, 0) + reach(1, 0), h = reach(0, -1) + reach(0, 1);
            const key = el.id && !/\d/.test(el.id) ? '#' + el.id : [...el.classList].join('.') || el.parentElement.classList[0] + ' ' + (el.dataset.act || el.textContent);
            if (!own(0, 0)) { out.small.push(`${key} 中心被蓋住`); continue; }
            out.all.push(key);
            if (w < 43 || h < 43) out.small.push(`${key} ${w}×${h}`);  // 四捨五入到半個像素，留 1px
          }
          return out;
        });
        got.all.forEach(k => seen.add(k));
        new Set(got.small).forEach(s => small.push(`${name} ${template || 'standard'} ${where}：${s}`));
      };
      await measure('我的行程');
      await page.evaluate(() => { const c = document.querySelector('#list .mini'); c.open = true; fillMini(c); });
      await measure('展開的卡片');
      await page.evaluate(() => document.querySelector('.morebtn').click());
      await measure('排進哪一天');
      await page.evaluate(() => document.querySelector('.sh-x').click());
      await page.evaluate(() => { const snap = JSON.stringify(plan); addStop('temple', 5, null); commitPlan('改', snap); clearTimeout(toastT); });  // 提示不自動收起
      await measure('復原');
      await page.evaluate(() => { document.querySelector('.toast button').click(); document.querySelector('[data-act="import-plan"]').click(); });
      await measure('匯入行程');
      await page.evaluate(() => document.getElementById('plan-import-cancel').click());
      for (const id of ['view-list', 'view-hotels']) { await page.evaluate(i => document.getElementById(i).click(), id); await measure(id); }
      await page.evaluate(() => { document.getElementById('view-list').click(); setTier(5); });
      await page.evaluate(() => setQuery('查無此地'));
      await measure('清除篩選');
      await page.evaluate(() => { setQuery(''); setTier(1); });
      // 按鈕加大的範圍不蓋到展開箭頭；按在星號範圍的最外緣也按得住
      const star = await page.evaluate(() => { const s = document.querySelector('#card-temple .star'), c = s.closest('summary').querySelector('.chev');
        s.scrollIntoView({ block: 'center' }); scrollBy(0, -90);
        const b = c.getBoundingClientRect(), hit = document.elementFromPoint(b.left + .5, b.top + b.height / 2), a = s.getBoundingClientRect();
        return { chev: !hit.closest('button'), x: a.left - 9.5, y: a.top + a.height / 2 }; });
      await page.mouse.move(star.x, star.y); await page.mouse.down();
      await page.waitForTimeout(250);
      const pressed = await page.evaluate(([x, y]) => !!document.elementFromPoint(x, y).closest('.star'), [star.x, star.y]);
      await page.mouse.up();
      edges.push([star.chev, pressed]);
      await page.evaluate(() => { scrollTo(0, 0); document.getElementById('appear-btn').click(); });
      await measure('外觀');
      await page.evaluate(() => setTier(3));  // 推薦度選中時，外框可能是深底白字，選項要看得見
      const [color, background] = await page.evaluate(() => { const s = getComputedStyle(document.querySelector('#tiersel option')); return [s.color, s.backgroundColor]; });
      options.push([template, color, background]);
      // 選中時下拉箭頭和文字同色；用鍵盤移到推薦度時，焦點框畫在外框上，左邊不被裁掉
      await page.keyboard.press('Tab');
      await page.evaluate(() => document.getElementById('tiersel').focus());
      edges.push(await page.evaluate(() => { const w = document.querySelector('.selwrap.tiersel'), row = w.closest('.tb-row'), css = getComputedStyle; row.scrollLeft = 0;
        return [css(w.querySelector('.ic')).color === css(w).color, css(w).outlineStyle === 'solid' && css(document.getElementById('tiersel')).outlineStyle === 'none'
          && w.getBoundingClientRect().left - 4 >= row.getBoundingClientRect().left]; }));
      if (width !== 375) return 0;
      await page.setViewportSize({ width: 188, height: 334 });
      await page.evaluate(() => setTier(1));
      let wider = 0;
      for (const id of ['view-days', 'view-list', 'view-hotels']) {
        wider = Math.max(wider, await page.evaluate(i => { document.getElementById(i).click();
          const c = document.querySelector('#card-temple, #list .mini'); if (c) { fillMini(c); c.open = true; }
          return document.documentElement.scrollWidth - document.documentElement.clientWidth; }, id));
      }
      return wider;
    } finally {
      await ctx.close();
    }
  }));
  return { small, options, edges, seen: [...seen], wide: Math.max(...wide) };
}

(async () => {
  const browser = await launch();
  const url = pathToFileURL(process.argv[2]).href;
  const out = {};
  for (const [name, viewport] of Object.entries(SIZES)) {
    const ctx = await browser.newContext({ viewport });  // 每種尺寸一個新的 localStorage
    await routeLibs(ctx);
    const page = await ctx.newPage();
    const errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    page.on('console', msg => { if (/路網載入失敗|roads\.txt/.test(msg.text())) errors.push(msg.text()); });
    await page.goto(url, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => !DATA.roads || NET !== null);
    const text = sel => page.evaluate(s => (document.querySelector(s) || {}).textContent || '', sel);
    const r = { legend: await text('#legend'), title: await page.title(), credit: await text('#base-credit'),
      info: await text('.mapinfo button'), summary: await text('#summary'), planText: await page.evaluate(() => planText()), views: {} };
    r.mapBg = await page.evaluate(() => getComputedStyle(document.getElementById('map')).backgroundColor);
    r.roadInfo = await page.evaluate(() => !!ROAD_INFO && !!DATA.roads);
    r.roadNodes = await page.evaluate(() => NET?.lat.length ?? 0);
    r.maxZoom = await page.evaluate(() => map.getMaxZoom());
    for (const id of ['view-list', 'view-hotels', 'view-days']) {
      await page.click('#' + id);
      r.views[id] = await text('#list');
      if (id === 'view-list') r.card = await page.evaluate(() => {  // 展開一張卡片，看卡片各段的文字
        const card = document.getElementById('card-temple');
        card.open = true;
        fillMini(card);
        return card.querySelector('.body').innerText;
      });
      if (id === 'view-list') r.pieces = await page.evaluate(() => {  // 卡片的函式直接餵資料：來源那一行、介紹那一段
        const text = (html, sel) => new DOMParser().parseFromString(html, 'text/html').querySelector(sel).textContent;
        const src = { t: '甲', u: 'https://example.com/1', d: '2099-01-10' }, base = { id: 'x', cats: ['sight'], sources: [], as_of: '2099-01-10' };
        return {
          redo: text(srcHTML({ ...base, sources: [src, src], visit: { sources: [{ ...src, d: '2099-01-12' }] } }), '.srcs'),
          home: text(srcHTML({ ...base, id: HOME, ratings: [{ site: 'a-site', name: '別名', url: 'https://example.com/r' }] }), '.srcs'),
          quoted: text(detailHTML({ ...base, summary: '第一句（附註。） ', detail: '第二句' }), '.what'),
          bare: text(detailHTML({ ...base, summary: '第一句', detail: '第二句' }), '.what'),
          parens: text(factsHTML({ ...base, facts: [{ l: '其他', v: '甲' }, { l: '營業（官網）（夏季）', v: '9:00' }] }), 'dl'),  // 好幾組括號也照括號前的名稱排
          sameday: text(bookedHTML({ ...base, lodging: {}, booked: [{ i: '休息', d: '2099-01-02', e: '2099-01-02' }] }), 'dl'),  // 入住退房同一天只寫入住
        };
      });
      if (id === 'view-list') r.layout = await page.evaluate(() => {  // 長的選項值、英文項目名稱、長網址：不擠成一字一行、不重疊、不撐寬卡片
        const box = document.createElement('div');
        box.className = 'mini';
        box.innerHTML = '<div class="body">' + detailHTML({ id: 'x', name: 'x', cats: ['sight'], sources: [], as_of: '2099-01-10', summary: '甲。',
          season_notes: ['https://example.com/' + 'a'.repeat(120)],
          facts: [{ l: 'Snowboardpark', v: '9:00–16:00' }, { l: '營業', i: [['冬季（12–3 月）', '9:00–16:30（最後入場 16:00）']] }] }) + '</div>';
        document.getElementById('list').appendChild(box);
        const dt = box.querySelector('.kv dt'), dd = box.querySelector('.kv dd'), name = box.querySelector('.opts li span');
        const out = { nameWidth: name.getBoundingClientRect().width, overlap: dt.getBoundingClientRect().right > dd.getBoundingClientRect().left,
          wider: box.querySelector('.detail').scrollWidth > box.querySelector('.body').clientWidth,
          page: document.documentElement.scrollWidth - document.documentElement.clientWidth };
        box.remove();
        return out;
      });
      // 頁面不能比視窗寬（景點清單量的時候卡片已展開）：多出來的寬度讓手機上下滑時左右飄
      (r.wider ||= {})[id] = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    }
    r.plan = await planCards(page);
    r.maptoggle = await page.isVisible('#maptoggle');  // 只有窄螢幕有「收起地圖」
    if (r.maptoggle) { await page.click('#maptoggle'); await page.click('#maptoggle'); }
    // 重疊的點：縮放超過 11.5 才挪到旁邊、用細線連回，不隨最大縮放改變（最大縮放改成 18 再量一次）。拿還沒排的點疊到別的點上，看有沒有挪開、挪開後不再重疊
    await page.click('#view-list');  // 我的行程不畫還沒排的點
    r.spread = await page.evaluate(() => {
      const mk = marks.find(m => m.kind === 'near'), other = marks.find(m => m !== mk && m.kind !== 'near');
      if (!mk || !other) return null;  // 有的測試頁沒有還沒排的點
      mk.m.setLatLng(other.m.getLatLng());
      const at = z => { map.setView(other.m.getLatLng(), z, { animate: false }); layoutMap();
        const apart = marks.every(m => m === mk || m.st === 'dot' || m.st === 'hide' || Math.hypot(m.p.x - mk.p.x, m.p.y - mk.p.y) >= m.ry + mk.ry);
        return [mk.st, !!mk.d, !!mk.lm && map.hasLayer(mk.lm), apart]; };
      const zooms = [11.5, 11.75, 14], max = map.getMaxZoom(), out = zooms.map(at);
      map.setMaxZoom(18); const same = JSON.stringify(zooms.map(at)) === JSON.stringify(out); map.setMaxZoom(max);
      return { out, same };
    });
    // 沒排的點很密時（四周圍一圈、中間疊好幾個），挪開的符號不擋掉行程裡的點的名稱
    r.names = await page.evaluate(() => {
      const main = marks.find(m => m.kind === 'main'); if (!main || !marks.some(m => m.kind === 'near')) return null;
      const s = marks.find(m => m.kind === 'near').s, added = [];
      focusSpot(null);  // 選中的點一定顯示名稱，先取消
      map.setView(main.m.getLatLng(), 14, { animate: false });
      const c = map.latLngToContainerPoint(main.m.getLatLng());
      for (let i = 0; i < 14; i++) {
        const p = map.containerPointToLatLng([c.x + 6 * Math.cos(i), c.y + 6 * Math.sin(i)]);
        const id = 'dense-' + i; addMark({ ...s, id, lat: p.lat, lon: p.lng }, 'near', '', [], i, true).addTo(map); added.push(markOf[id]);
      }
      layoutMap();
      const out = { shown: !!main.ltext, moved: added.filter(m => m.d).length };
      added.forEach(m => { m.m.remove(); if (m.lm) m.lm.remove(); marks.splice(marks.indexOf(m), 1); delete markOf[m.id]; delete pinIndex[m.id]; });
      layoutMap();
      return out;
    });
    r.errors = errors;
    out[name] = r;
    await ctx.close();
  }
  out.desktop.saved = await savedPlans(browser, url);
  out.desktop.clocks = await clockSkew(browser, url);
  out.desktop.transfer = await transferPlan(browser, url);
  out.desktop.cards = await headerCards(browser, url);
  if (out.phone.roadInfo) out.phone.roads = await roadStatus(browser, url);
  out.phone.header = await phoneHeader(browser, url);
  out.phone.search = await searchAndHelp(browser, url);
  out.phone.offline = await offlineCdn(browser, url);
  out.phone.narrow = await narrowNames(browser, url);
  out.phone.appearance = await appearance(browser, url);
  out.phone.hit = await hitAreas(browser, url);
  out.phone.savedLooks = await savedLooks(browser, url);
  if (out.phone.roadInfo) out.phone.preload = await preloadZoom(browser, process.argv[2]);
  out.phone.photos = await photoCache(browser, process.argv[2]);
  await browser.close();
  console.log(JSON.stringify(out));
})().catch(e => { console.log(JSON.stringify({ error: String(e) })); process.exit(1); });
