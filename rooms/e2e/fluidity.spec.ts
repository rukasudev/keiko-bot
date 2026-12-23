import { type Locator, type Page, expect, test } from "@playwright/test";
import { NETWORK, encoding, guestPage, heights, link, openRoom, ownerPage, share } from "./helpers";

async function readingChanged(chip: Locator): Promise<void> {
  const before = await chip.getAttribute("aria-label");
  await expect.poll(() => chip.getAttribute("aria-label"), { timeout: 15_000 }).not.toBe(before);
}

function centre(box: { x: number; y: number; width: number; height: number } | null): [number, number] {
  return [box!.x + box!.width / 2, box!.y + box!.height / 2];
}

const RESIZABLE = () => {
  navigator.mediaDevices.getDisplayMedia = async () => {
    const canvas = document.createElement("canvas");
    const context = canvas.getContext("2d")!;
    const resize = (height: number) => Object.assign(canvas, { width: (height * 16) / 9, height });
    let tick = 0;
    resize(1080);
    window.setInterval(() => {
      context.fillStyle = `hsl(${(tick += 3) % 360} 80% 50%)`;
      context.fillRect(0, 0, canvas.width, canvas.height);
    }, 33);
    (window as unknown as { resize: typeof resize }).resize = resize;
    return canvas.captureStream(30);
  };
};

async function running(page: Page): Promise<{ audio: number; connections: number }> {
  return page.evaluate(() => {
    const { speakers, peers } = window as unknown as { speakers: Array<{ state: string }>; peers: RTCPeerConnection[] };
    return { audio: speakers.filter(({ state }) => state === "running").length, connections: peers.filter(({ connectionState }) => connectionState !== "closed").length };
  });
}

async function messagesBeatTheScrollEvent(page: Page): Promise<void> {
  await page.evaluate(() => window.addEventListener("scroll", (event) => event.stopImmediatePropagation(), { capture: true }));
}

async function blinks(page: Page): Promise<() => Promise<number>> {
  await page.evaluate(() => {
    const seen = window as unknown as { blinks: number };
    seen.blinks = 0;
    const look = () => {
      if (Number(getComputedStyle(document.getElementById("tip-end")!).opacity) < 0.9) seen.blinks += 1;
      requestAnimationFrame(look);
    };
    requestAnimationFrame(look);
  });
  return () => page.evaluate(() => (window as unknown as { blinks: number }).blinks);
}

test("while a screen is live, a new quality reading neither swallows a press on the top bar nor blinks its tooltip", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  const chip = bia.page.locator(".chip.q");
  await expect(chip).toBeVisible({ timeout: 15_000 });

  await bia.page.mouse.move(...centre(await bia.page.getByRole("button", { name: "Configurações" }).boundingBox()));
  await bia.page.mouse.down();
  await readingChanged(chip);
  await bia.page.mouse.up();
  await expect(bia.page.getByRole("dialog", { name: "Configurações" })).toBeVisible();
  await bia.page.keyboard.press("Escape");

  await bia.page.mouse.move(...centre(await bia.page.locator(".idb-t").boundingBox()));
  await expect(bia.page.locator("#tip-end")).toHaveCSS("opacity", "1");
  const blinked = await blinks(bia.page);
  await readingChanged(chip);
  await readingChanged(chip);
  expect(await blinked()).toBe(0);
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("whoever reads older messages stays on them when new ones come, and goes back to the end by sending one", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "room");
  await owner.page.getByRole("button", { name: /^Chat/ }).click();
  await bia.page.getByRole("button", { name: /^Chat/ }).click();
  const say = async (page: Page, text: string) => {
    await page.getByLabel("Mensagem", { exact: true }).fill(text);
    await page.getByLabel("Mensagem", { exact: true }).press("Enter");
    await expect(bia.page.locator(".cm").last()).toContainText(text);
  };
  for (let count = 1; count <= 14; count += 1) await say(owner.page, `mensagem ${count}`);

  const toEnd = () => bia.page.locator("#feed").evaluate((feed) => Math.round(feed.scrollHeight - feed.clientHeight - feed.scrollTop));
  expect(await toEnd()).toBe(0);
  await messagesBeatTheScrollEvent(bia.page);
  await bia.page.locator("#feed").evaluate((feed) => (feed.scrollTop = 0));
  await expect.poll(toEnd).toBeGreaterThan(100);
  const first = await bia.page.locator(".cm").first().elementHandle();
  await say(owner.page, "chegou outra");
  expect(await bia.page.locator("#feed").evaluate((feed) => feed.scrollTop)).toBe(0);
  expect(await first!.evaluate((message) => message.isConnected)).toBe(true);

  await say(bia.page, "respondi");
  expect(await toEnd()).toBe(0);
  await say(owner.page, "e mais uma");
  expect(await toEnd()).toBe(0);
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("the page asks about its room before its own script arrives, once, and opens within its size budget", async ({ browser }) => {
  const room = await openRoom();
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const page = await context.newPage();
  const asked: string[] = [];
  page.on("request", (request) => new URL(request.url()).pathname === `/api/rooms/${room}` && asked.push(request.url()));
  const face = page.waitForRequest(`**/api/rooms/${room}`, { timeout: 10_000 });
  await page.route("**/room.js", async (route) => {
    await face;
    await route.continue();
  });
  await page.goto(`/${room}`);
  await expect(page.getByLabel("Seu nome")).toBeVisible();
  await page.waitForLoadState("networkidle");
  expect(asked).toHaveLength(1);

  const files = await page.evaluate(() =>
    Object.fromEntries((performance.getEntriesByType("resource") as PerformanceResourceTiming[]).map((file) => [new URL(file.name).pathname, file.encodedBodySize])),
  );
  expect(files["/room.js"]).toBeLessThan(40_000);
  expect(files["/room.css"]).toBeLessThan(9_000);
  expect(Object.values(files).reduce((total, size) => total + size, 0)).toBeLessThan(140_000);
  await context.close();
});

test("a gate screen in a hidden tab stops asking how many people share, and asks again once someone looks at it", async ({ browser }) => {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.clock.install();
  let asked = 0;
  await page.route("**/api/sharing", (route) => {
    asked += 1;
    return route.fulfill({ json: asked });
  });
  const show = (hidden: boolean) =>
    page.evaluate((away) => {
      Object.defineProperty(document, "hidden", { configurable: true, get: () => away });
      document.dispatchEvent(new Event("visibilitychange"));
    }, hidden);
  await page.goto(`/${await openRoom()}`);
  await expect(page.locator("#sharing-now")).toHaveText("1 pessoa compartilhando a tela agora");
  await show(true);
  await page.clock.runFor("10:00");
  expect(asked).toBe(1);
  await show(false);
  await expect(page.locator("#sharing-now")).toHaveText("2 pessoas compartilhando a tela agora");
  await page.clock.runFor("01:00");
  await expect(page.locator("#sharing-now")).toHaveText("3 pessoas compartilhando a tela agora");
  await context.close();
});

test("a viewer who heard the screen and left keeps no audio running and no connection open", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"), (page) => page.addInitScript(NETWORK, { relay: false, squeezed: false }));
  await expect(bia.page.locator("#stage")).toHaveClass(/live/, { timeout: 15_000 });
  await bia.page.getByRole("button", { name: "Ligar o som" }).first().click();
  await expect.poll(() => running(bia.page)).toEqual({ audio: 1, connections: 1 });
  await bia.page.getByRole("button", { name: "Sair da sala" }).click();
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "left");
  await expect.poll(() => running(bia.page)).toEqual({ audio: 0, connections: 0 });
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("a window made smaller while it is shared reaches a relayed viewer at its own size, not shrunk again", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, false, async (page) => {
    await page.addInitScript(RESIZABLE);
    await page.addInitScript(NETWORK, { relay: true, squeezed: false });
  });
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"), (page) => page.addInitScript(NETWORK, { relay: false, squeezed: false }));
  await expect.poll(async () => (await encoding(owner.page))?.scaleResolutionDownBy, { timeout: 15_000 }).toBe(1.5);
  await owner.page.evaluate(() => (window as unknown as { resize(height: number): void }).resize(540));
  await expect.poll(async () => (await heights(bia.page, 0.5)).at(-1), { timeout: 15_000 }).toBe(540);
  await owner.page.evaluate(() => (window as unknown as { resize(height: number): void }).resize(1440));
  await expect.poll(async () => (await heights(bia.page, 0.5)).at(-1), { timeout: 15_000 }).toBe(720);
  await Promise.all([owner.context.close(), bia.context.close()]);
});
