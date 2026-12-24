// Opens generated pages from file:// and checks what a reader and an attacker would meet. Usage: node test/browser.mjs PAGES_DIRECTORY [SCREENSHOT_DIRECTORY]; scripts/check_frontend.py makes the pages.
import assert from "node:assert/strict";
import { existsSync, mkdirSync, readFileSync, readdirSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { root } from "./load.mjs";

const [pages, shots] = process.argv.slice(2);
const { chromium } = createRequire(import.meta.url)(path.join(root, "../.venv/playwright/node_modules/playwright"));
const executablePath = process.env.DRAMDPND_CHROMIUM || process.env.DRAMDPD_CHROMIUM; // the second is an older name
const browser = await chromium.launch(executablePath ? { executablePath } : {});
console.log(`browser ${browser.version()}`);
const cases = JSON.parse(readFileSync(path.join(root, "../tests/fixtures/view-model/adversarial.json"), "utf8")).cases;
const failures = [];

async function check(name, action) {
  try {
    const detail = await action();
    console.log(`PASS ${name}${detail ? `: ${detail}` : ""}`);
  } catch (error) {
    failures.push(name);
    console.log(`FAIL ${name}: ${String(error.message).slice(0, 1200)}`);
  }
}

/** Opens one page and records every request, console message and policy violation until it is closed. */
async function open(name, options = {}, hash = "") {
  const context = await browser.newContext({ viewport: { width: 1280, height: 720 }, ...options });
  const page = await context.newPage();
  const seen = { requests: [], problems: [] };
  page.on("request", (request) => seen.requests.push(request.url().split("#")[0]));
  page.on("console", (message) => message.type() !== "log" && seen.problems.push(`${message.type()}: ${message.text()}`));
  page.on("pageerror", (error) => seen.problems.push(`error: ${error.message}`));
  await page.addInitScript(() => {
    window.violations = [];
    document.addEventListener("securitypolicyviolation", (event) => window.violations.push(event.violatedDirective));
  });
  const url = pathToFileURL(path.join(pages, `${name}.html`)).href;
  await page.goto(url + hash);
  const close = async () => {
    const violations = await page.evaluate(() => window.violations);
    await context.close();
    assert.deepEqual([...new Set(seen.requests)], [url], "a request other than the page itself");
    assert.deepEqual([seen.problems, violations], [[], []]);
  };
  return { page, close };
}

const routes = (page) => page.evaluate(() => {
  const model = JSON.parse(document.getElementById("view-model").textContent);
  const base = `#/capsule/${model.sources.capsule.name}/${model.sources.capsule.capsule_id}`;
  return { base, all: ["overview", "comparison", ...model.comparisons.map((item) => `comparison/${item.id}`), "measure", ...model.measures.map((item) => `measure/${item.output_key}`), "episode", ...(model.episodes?.runs ?? []).flatMap((row) => row.episodes.map((item) => `episode/${item.id}`)), "evidence", "expectations"] };
});
const visit = (page, hash) => page.evaluate((target) => new Promise((resolve) => {
  if (location.hash === target) return resolve();
  addEventListener("hashchange", () => setTimeout(resolve), { once: true });
  location.hash = target;
}), hash);

const structure = () => {
  const levels = [...document.querySelectorAll("main h1, main h2, main h3, main h4")].map((item) => Number(item.tagName[1]));
  const ids = [...document.querySelectorAll("[id]")].map((item) => item.id);
  const problems = [];
  if (document.querySelectorAll("h1").length !== 1 || levels[0] !== 1) problems.push("not one h1 at the start");
  if (levels.some((level, index) => index > 0 && level > levels[index - 1] + 1)) problems.push(`heading levels ${levels}`);
  if (new Set(ids).size !== ids.length) problems.push("an id appears twice");
  for (const tag of ["header", "nav", "aside", "main"]) if (document.querySelectorAll(tag).length !== 1) problems.push(`${tag} landmark`);
  for (const table of document.querySelectorAll("table")) if (!table.caption || [...table.querySelectorAll("th")].some((cell) => !cell.scope) || !table.querySelector("thead th")) problems.push("a table without caption or header scopes");
  for (const chart of document.querySelectorAll("svg")) if (chart.getAttribute("role") !== "img" || !document.getElementById(chart.getAttribute("aria-labelledby"))?.textContent || !chart.closest("figure").querySelector("details table")) problems.push("a chart without a name or a table");
  if (document.documentElement.scrollWidth > innerWidth) problems.push(`page is ${document.documentElement.scrollWidth} wide in ${innerWidth}`);
  if (document.getAnimations().length > 0) problems.push("an animation runs");
  if (document.querySelector("[style]")) problems.push("an inline style");
  if (document.querySelectorAll("script").length !== 2) problems.push("a script element was added");
  for (const item of document.querySelectorAll("*")) for (const { name, value } of item.attributes) if (/^on/i.test(name) || /^\s*javascript:/i.test(value)) problems.push(`attribute ${name}`);
  for (const item of document.querySelectorAll("a")) if (!/^(#\/|(\.\.\/)*[\w.-]+(\/[\w.-]+)*$)/.test(item.getAttribute("href"))) problems.push(`link target ${item.getAttribute("href")}`);
  return problems;
};

const present = readdirSync(pages).map((name) => name.replace(/\.html$/, ""));
const whole = ["real", "synthetic"].filter((name) => present.includes(name));
await check("the page of the stored capsule was made", () => assert.ok(whole.includes("real"), "the capsule is not on this machine, so its page and the render time were not tested"));

for (const name of whole) {
  await check(`${name}: every route renders with sound structure and no request, violation or console message`, async () => {
    const counts = [];
    for (const width of [1440, 1280, 390]) {
      const { page, close } = await open(name, { viewport: { width, height: 900 } });
      const { base, all } = await routes(page);
      for (const route of all) {
        await visit(page, `${base}/${route}`);
        await page.evaluate(() => document.querySelectorAll("details").forEach((item) => { item.open = true; }));
        assert.deepEqual(await page.evaluate(structure), [], `${route} at ${width}`);
        assert.notEqual(await page.textContent("h1"), "Not found", route);
      }
      counts.push(all.length);
      await close();
    }
    return `${counts[0]} routes at 3 widths`;
  });

  await check(`${name}: the keyboard reaches every link, disclosure and region and shows where it is`, async () => {
    const { page, close } = await open(name);
    const { base, all } = await routes(page);
    let steps = 0;
    for (const route of all) {
      await visit(page, `${base}/${route}`);
      await page.evaluate(() => { document.activeElement.blur(); getSelection().removeAllRanges(); window.reached = new Set(); });
      await page.mouse.click(2, 2);
      for (;;) {
        await page.keyboard.press("Tab");
        const state = await page.evaluate(() => {
          const item = document.activeElement;
          if (item === document.body || item === null || window.reached.has(item)) return "end";
          window.reached.add(item);
          const { outlineStyle, outlineWidth } = getComputedStyle(item);
          if (outlineStyle === "none" || parseFloat(outlineWidth) < 2) return `no visible focus on ${item.outerHTML.slice(0, 120)}`;
          return item.tagName === "SUMMARY" && !item.parentElement.open ? "closed" : "ok";
        });
        if (state === "end") break;
        assert.ok(state === "ok" || state === "closed", state);
        if (state === "closed") await page.keyboard.press("Enter");
        steps += 1;
      }
      const missed = await page.evaluate(() => [...document.querySelectorAll("a[href], button, summary, [tabindex='0']")].filter((item) => !window.reached.has(item)).map((item) => item.outerHTML.slice(0, 120)));
      assert.deepEqual(missed, [], route);
      assert.equal(await page.evaluate(() => [...document.querySelectorAll("details")].every((item) => item.open)), true, `a disclosure of ${route} did not open`);
    }
    await visit(page, `${base}/overview`);
    await page.locator("nav a").nth(2).focus();
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.querySelector("h1").textContent === "Measures");
    assert.equal(await page.evaluate(() => document.activeElement.id), "content", "focus does not follow a route change");
    await close();
    return `${steps} stops`;
  });
}

for (const name of whole) {
  await check(`${name}: selecting a boundary marks it, its command and the way they are linked`, async () => {
    const { page, close } = await open(name);
    const { base } = await routes(page);
    const data = await page.evaluate(() => JSON.parse(document.getElementById("view-model").textContent));
    const plain = (axis, value) => data.vocabulary[axis][value].plain;
    let selected = 0;
    for (const item of data.episodes.runs.flatMap((row) => row.episodes)) {
      await visit(page, `${base}/episode/${item.id}`);
      const state = () => page.evaluate(() => ({
        pressed: [...document.querySelectorAll("button.choice")].flatMap((button, at) => (button.getAttribute("aria-pressed") === "true" ? [at] : [])),
        glyphs: [...document.querySelectorAll(".glyph.selected")].map((glyph) => glyph.id), guides: [...document.querySelectorAll(".guide.selected")].map((guide) => guide.id),
        rows: [...document.querySelectorAll("tbody tr.selected")].map((row) => { const box = row.closest(".window").getBoundingClientRect(); const { top, bottom } = row.getBoundingClientRect(); return { text: row.textContent, seen: top < box.bottom && bottom > box.top }; }),
        message: document.querySelector("[aria-live]").textContent,
      }));
      assert.deepEqual(await state(), { pressed: [], glyphs: [], guides: [], rows: [], message: "Select a boundary to mark its command." });
      assert.equal(await page.locator(".glyph").count(), item.boundaries.length);
      assert.equal(await page.locator("main strong.tag", { hasText: plain("provenance", "reconstructed_native") }).count(), 2);
      for (const [at, part] of item.boundaries.entries()) {
        if (at % 2 === 0) {
          await page.locator("button.choice").nth(at).focus();
          await page.keyboard.press("Enter");
        } else await page.locator(`[id="glyph-${part.id}"] .number`).click();
        const { pressed, glyphs, guides, rows, message } = await state();
        assert.deepEqual([pressed, glyphs, guides], [[at], [`glyph-${part.id}`], [`guide-${part.id}`]]);
        assert.ok(message.includes(plain("boundary", part.boundary)) && message.includes(plain("relation", part.relation)) && message.includes(`cycle ${part.cycle}`), message);
        assert.equal(message.includes("provisional mapping"), part.provisional, message);
        const command = item.commands.rows.find((row) => row.id === part.command);
        assert.equal(rows.length, command === undefined ? 0 : 1, part.id);
        if (command === undefined) assert.ok(message.includes("No command in the trace is linked"), message);
        else {
          assert.ok(message.includes(`${plain("command_link", part.command_link)}: ${command.command} at cycle ${command.cycle}`), message);
          assert.ok(rows[0].seen && rows[0].text.startsWith(String(command.cycle)) && rows[0].text.includes(`${at + 1}, ${plain("boundary", part.boundary)}${plain("relation", part.relation)}`), rows[0].text);
        }
        selected += 1;
      }
    }
    await close();
    return `${selected} boundaries`;
  });

  await check(`${name}: overlaps are named as overlaps, and a run that was not recomputed shows its state and no episode`, async () => {
    const { page, close } = await open(name);
    const { base } = await routes(page);
    const data = await page.evaluate(() => JSON.parse(document.getElementById("view-model").textContent));
    let bands = 0;
    for (const item of data.episodes.runs.flatMap((row) => row.episodes)) {
      await visit(page, `${base}/episode/${item.id}`);
      const labels = await page.locator("svg .band-label").allTextContents();
      assert.deepEqual(labels.sort(), item.overlaps.map((part) => `overlaps: ${data.vocabulary.overlap[part.kind].plain}`).sort());
      assert.equal(await page.evaluate(() => document.querySelectorAll("marker, [marker-end], [marker-start]").length), 0);
      assert.doesNotMatch(await page.textContent("main"), /\b(caus(?:e|es|ed|ing)|delayed by|because of|due to|led to|results? in)\b|[\u2190-\u21ff]/i);
      bands += labels.length;
    }
    await visit(page, `${base}/episode`);
    for (const [at, row] of data.episodes.runs.entries()) {
      const shown = page.locator("tbody tr").nth(at);
      assert.ok((await shown.textContent()).includes(data.vocabulary.reconstruction[row.state].plain));
      assert.equal(await shown.locator("a").count(), row.episodes.length);
      for (const definition of row.differing_definitions) assert.ok((await shown.textContent()).includes(definition));
    }
    assert.ok((await page.textContent("main")).includes(data.episodes.rule));
    await close();
    return `${bands} bands`;
  });
}

if (whole.includes("real")) await check("the page of the stored capsule stays within its size budgets", () => {
  const text = readFileSync(path.join(pages, "real.html"));
  const model = /id="view-model">(.*?)<\/script>/s.exec(text.toString())[1];
  const recomputed = JSON.parse(model).episodes.runs.filter((row) => row.state === "available").length;
  assert.ok(recomputed > 0, "no episode was recomputed, so the size with episodes was not tested");
  assert.ok(text.length <= 5e6 && Buffer.byteLength(model) <= 3e6, `${text.length} and ${Buffer.byteLength(model)} bytes`);
  return `page ${text.length} bytes, view model ${Buffer.byteLength(model)} bytes, ${recomputed} runs recomputed`;
});

await check("address text that names nothing shows the not-found view and creates nothing", async () => {
  const { page, close } = await open("synthetic");
  const { base } = await routes(page);
  const shape = () => page.evaluate(() => document.querySelector("main").innerHTML);
  await visit(page, `${base}/nothing`);
  const expected = await shape();
  for (const hash of [`${base}/measure/zzmarker`, `${base}/measure/..`, `${base}/../../zzmarker`, `${base}/measure/%2e%2e%2f`, `${base}/measure/<img src=x onerror=window.pwned=1>`, `${base}/measure/%3Cscript%3Ewindow.pwned=1%3C/script%3E`, `${base}/comparison/javascript:window.pwned=1`, `${base}/measure/__proto__`, `${base}/measure/${"zzmarker".repeat(20000)}`, "#zzmarker", "#/capsule/zzmarker/zzmarker/overview"]) {
    await visit(page, hash);
    assert.equal(await shape(), expected, hash.slice(0, 80));
    assert.deepEqual(await page.evaluate(() => [document.body.innerHTML.includes("zzmarker"), document.title.includes("zzmarker"), window.pwned]), [false, false, undefined]);
  }
  await close();
  const direct = await open("synthetic", {}, "#/<img src=x onerror=window.pwned=1>");
  assert.equal(await direct.page.textContent("h1"), "Not found");
  await direct.close();
});

const skeleton = () => {
  const describe = (node) => [node.tagName, [...node.attributes].map(({ name, value }) => (["href", "class", "role", "id", "scope", "type"].includes(name) ? `${name}=${value}` : name)).sort(), [...node.children].map(describe)];
  return JSON.stringify(describe(document.body));
};
for (const [index, item] of cases.entries()) {
  await check(`adversarial text stays text: ${item.name}`, async () => {
    const sides = [];
    for (const side of ["hostile", "benign"]) {
      const { page, close } = await open(`adversarial-${index}-${side}`);
      const { base, all } = await routes(page);
      const trees = [];
      let text = "";
      for (const route of all) {
        await visit(page, `${base}/${route}`);
        assert.deepEqual((await page.evaluate(structure)), [], `${side} ${route}`);
        trees.push(await page.evaluate(skeleton));
        text += await page.evaluate(() => document.getElementById("app").textContent);
      }
      assert.equal(await page.evaluate(() => window.pwned), undefined, "code from the document ran");
      sides.push({ all, trees, count: text.split(side === "hostile" ? item.text : item.benign_text).length - 1 });
      await close();
    }
    const [hostile, benign] = sides;
    assert.deepEqual(hostile.all, benign.all);
    hostile.trees.forEach((tree, at) => assert.ok(tree === benign.trees[at], `the element tree of ${hostile.all[at]} differs from its twin`));
    assert.equal(hostile.count, benign.count, "the text does not appear literally as often as its twin");
    assert.ok(hostile.count >= item.hostile.length, `${item.hostile.length} places were changed and the text appears ${hostile.count} times`);
    return `${hostile.all.length} routes, ${hostile.count} literal appearances`;
  });
}

await check("the synthetic document shows its own words and none of the stored capsule's", async () => {
  const { page, close } = await open("synthetic");
  const { base, all } = await routes(page);
  let text = "";
  for (const route of all) {
    await visit(page, `${base}/${route}`);
    text += await page.evaluate(() => document.getElementById("app").textContent);
  }
  assert.doesNotMatch(text, /recovery_latency|abo_|mitigation_work|PRAC|RFM|\bE[24]?_abo|refs-sweep/);
  for (const part of ["synthetic_config_90", "No comparison contract for synthetic_config_10 and synthetic_config_40", "Declared by the author", "Could not be determined", "differs from the register at capsule time", "definition text unavailable for this version", "Synthetic intent."]) assert.ok(text.includes(part), part);
  await visit(page, `${base}/measure/synthetic_alpha.first`);
  assert.equal(await page.locator("svg .name").filter({ hasText: "synthetic_config_" }).count(), 4);
  assert.equal(await page.locator("svg .mark-solid").count(), 4, "three panels with values and one legend entry");
  await close();
});

await check("a stale renderer shows its banner and a current one does not", async () => {
  for (const [name, expected] of [["stale", 1], ["synthetic", 0]]) {
    const { page, close } = await open(name);
    assert.equal(await page.locator("aside .notice .tag-note").count(), expected);
    await close();
  }
});

await check("a document of another version is refused with both versions named", async () => {
  const { page, close } = await open("other-version");
  const text = await page.textContent("main");
  assert.ok(text.includes("This page cannot be shown") && text.includes("9.9") && text.includes("0.3"), text);
  assert.equal(await page.locator("nav").count(), 0);
  await close();
});

await check("text does not depend on the reader's locale or time zone", async () => {
  const texts = [];
  for (const options of [{ locale: "en-US", timezoneId: "America/Los_Angeles" }, { locale: "tr-TR", timezoneId: "Asia/Tokyo" }]) {
    const { page, close } = await open(whole[0], options);
    const { base, all } = await routes(page);
    let text = "";
    for (const route of all) {
      await visit(page, `${base}/${route}`);
      text += await page.evaluate(() => document.body.innerText);
    }
    texts.push(text);
    await close();
  }
  assert.ok(texts[0] === texts[1]);
});

await check("the first render stays under one second", async () => {
  const times = [];
  for (let round = 0; round < 5; round += 1) {
    const { page, close } = await open(whole[0]);
    await page.waitForFunction(() => performance.getEntriesByName("first-contentful-paint").length > 0);
    times.push(await page.evaluate(() => Math.max(performance.getEntriesByType("navigation")[0].domContentLoadedEventEnd, performance.getEntriesByName("first-contentful-paint")[0].startTime)));
    assert.ok(await page.locator("h1").count());
    await close();
  }
  assert.ok(Math.max(...times) < 1000, times.join(", "));
  return `${whole[0]} page, ${times.map((value) => value.toFixed(0)).join(", ")} ms`;
});

if (shots && whole.includes("real")) {
  mkdirSync(shots, { recursive: true });
  assert.ok(existsSync(shots));
  for (const [width, height] of [[1440, 900], [1280, 720]]) {
    for (const colorScheme of ["light", "dark"]) {
      for (const name of whole) {
        const { page, close } = await open(name, { viewport: { width, height }, colorScheme });
        const { base, all } = await routes(page);
        // One listed as clean and one not listed as clean per run are enough of the episodes.
        const episodes = await page.evaluate(() => JSON.parse(document.getElementById("view-model").textContent).episodes.runs.flatMap((row) => row.episodes.filter((item, at) => at === 0 || at === row.episodes.length - 1).map((item) => `episode/${item.id}`)));
        const pick = name === "real" ? all.filter((route) => !route.startsWith("episode/") || episodes.includes(route)) : all.filter((route) => /^(overview|comparison\/|measure\/|episode\/)/.test(route)).filter((route, at, list) => list.findIndex((other) => other.split("/")[0] === route.split("/")[0]) === at);
        for (const route of [...pick, ...(name === "real" ? ["nothing"] : [])]) {
          await visit(page, `${base}/${route}`);
          await page.screenshot({ path: path.join(shots, `${name}-${route.replace(/[^\w.]+/g, "-")}-${colorScheme}-${width}x${height}.png`), fullPage: true });
          if (route === episodes.at(-1)) {
            await page.locator("button.choice").nth(-2).click();
            await page.screenshot({ path: path.join(shots, `${name}-${route.replace(/[^\w.]+/g, "-")}-selected-${colorScheme}-${width}x${height}.png`), fullPage: true });
          }
        }
        await close();
      }
    }
  }
  console.log(`screenshots written: ${readdirSync(shots).length}`);
}
await browser.close();
console.log(failures.length === 0 ? "all browser checks passed" : `${failures.length} browser checks failed`);
process.exit(failures.length === 0 ? 0 : 1);
