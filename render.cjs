// Local Site API rendering worker. Every permitted resource is supplied by the parent.
const { chromium } = require("playwright");
const readline = require("node:readline");
const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
const pending = new Map();
let serial = 0;
const send = (o) => process.stdout.write(JSON.stringify(o) + "\n");
function request(url, type) {
  return new Promise((resolve) => {
    const id = ++serial;
    pending.set(id, resolve);
    send({ id, url, type });
  });
}
rl.on("line", (line) => {
  const msg = JSON.parse(line);
  if (msg.start) main(msg);
  else if (pending.has(msg.id)) {
    pending.get(msg.id)(msg);
    pending.delete(msg.id);
  }
});
let browser;
async function main({ url, exe }) {
  let output;
  try {
    browser = await chromium.launch({
      executablePath: exe,
      headless: true,
      chromiumSandbox: true,
      timeout: 15000,
      args: [
        "--disable-background-networking",
        "--disable-extensions",
        "--disable-sync",
        "--disable-component-update",
        "--host-resolver-rules=MAP * ~NOTFOUND",
      ],
    });
    const ctx = await browser.newContext({
      serviceWorkers: "block",
      acceptDownloads: false,
      locale: "ru-RU",
    });
    let watchdog;
    const page = await Promise.race([
      ctx.newPage(),
      new Promise((_, no) => {
        watchdog = setTimeout(() => no(Error("Вкладка не открылась за 15 секунд")), 15000);
      }),
    ]).finally(() => clearTimeout(watchdog));
    const origin = new URL(url).origin;
    let loaded = false;
    await ctx.routeWebSocket("**/*", (ws) => ws.close());
    await ctx.route("**/*", async (route) => {
      try {
        const r = route.request(),
          u = new URL(r.url()),
          t = r.resourceType();
        if (
          r.method() !== "GET" ||
          u.origin !== origin ||
          !["document", "script", "xhr", "fetch", "stylesheet"].includes(t) ||
          (t === "document" && (loaded || r.frame() !== page.mainFrame()))
        )
          return await route.abort();
        if (t === "document") loaded = true;
        const res = await request(u.href, t);
        if (!res.body) return await route.abort();
        const headers = {
          "content-security-policy":
            "default-src 'none'; script-src 'self' 'unsafe-inline'; connect-src 'self'; style-src 'self' 'unsafe-inline'; form-action 'none'; base-uri 'none'; frame-src 'none'; worker-src 'none'",
        };
        if (res.csp) headers["content-security-policy"] += ", " + res.csp;
        await route.fulfill({
          status: 200,
          contentType: res.mime,
          body: Buffer.from(res.body, "base64"),
          headers,
        });
      } catch {
        await route.abort().catch(() => {});
      }
    });
    await page.goto(url, { waitUntil: "domcontentloaded", timeout: 25000 });
    await page.waitForLoadState("networkidle", { timeout: 5000 }).catch(() => {});
    const html = await page.evaluate(() => {
      const copy = document.documentElement.cloneNode(true);
      copy
        .querySelectorAll(
          "script,style,link,template,form,iframe,object,embed,noscript,input,textarea,svg,meta",
        )
        .forEach((e) => e.remove());
      for (const el of copy.querySelectorAll("*"))
        for (const a of Array.from(el.attributes)) {
          if (!["class", "id", "href"].includes(a.name)) el.removeAttribute(a.name);
        }
      return copy.outerHTML;
    });
    if (Buffer.byteLength(html) > 3000000) throw Error("size");
    output = { html };
  } catch (e) {
    output = { error: String(e.message).slice(0, 250) };
  } finally {
    await browser?.close().catch(() => {});
    send(output);
    rl.close();
    process.stdin.unref();
  }
}
rl.on("close", () => {
  if (browser) browser.close().catch(() => {});
});
