import { type Locator, type Page, expect, test } from "@playwright/test";
import { CLOSE } from "../src/protocol";
import {
  ASKED,
  BASE,
  CANVAS_CAPTURE,
  DISCORD_APP,
  FOCUS,
  FakeDiscord,
  NETWORK,
  OWNER,
  PICKER,
  OWN_SOUND,
  PLATFORM,
  Recorder,
  SCREENS,
  TOOLS,
  WINDOWS_10,
  WINDOWS_11,
  Wire,
  admin,
  asked,
  discordLogin,
  encoding,
  focused,
  frames,
  guestPage,
  heard,
  heights,
  isBlue,
  isRed,
  knock,
  level,
  link,
  notes,
  now,
  openRoom,
  ownCapture,
  ownerPage,
  pictures,
  presenting,
  receiving,
  screens,
  sending,
  share,
  sound,
  squeeze,
} from "./helpers";

const recorder = new Recorder();
const discord = new FakeDiscord();
const SLOW = "Parece que a sua conexão com Ana está ruim. A qualidade da transmissão será afetada até que a conexão melhore.";
const ICON = "/assets/keiko-rosto.png";
const LIVE_ICON = "/assets/keiko-rosto-ao-vivo.png";
const SITTING = "/assets/keiko-sentado.png";
const WAVING = "/assets/keiko-acenando.png";
const PHONE = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36";

test.beforeAll(async () => {
  await recorder.start();
  await discord.start();
});

test.afterAll(async () => {
  await recorder.stop();
  await discord.stop();
});

test("a guest receives the owner's screen", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await share(owner.page);
  await expect(owner.page.locator(".chip .res")).toHaveText("1080p");
  const guest = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect(owner.page.locator("#stage-msg h2")).toHaveText("Você está compartilhando a sua tela");

  await expect.poll(async () => (await frames(guest.page)).width, { timeout: 20_000 }).toBeGreaterThanOrEqual(320);
  await expect.poll(async () => (await frames(guest.page)).frames, { timeout: 20_000 }).toBeGreaterThanOrEqual(30);
  await expect.poll(async () => isRed((await frames(guest.page)).pixel), { timeout: 10_000 }).toBe(true);
  await expect(guest.page.locator(".chip.q")).toBeVisible({ timeout: 10_000 });
  await expect(guest.page.locator(".chip .res")).toHaveText("1080p");
  await guest.page.locator(".chip.q").hover();
  await expect(guest.page.locator(".qw .tip")).toBeVisible();
  await expect(guest.page.locator(".qw .tip")).toContainText(/Ping: \d+ ms/, { timeout: 10_000 });
  const faintest = await guest.page.evaluate(async () => {
    let lowest = 1;
    for (let sample = 0; sample < 30; sample++) {
      const tip = document.querySelector(".qw .tip");
      lowest = Math.min(lowest, tip ? Number(getComputedStyle(tip).opacity) : 0);
      await new Promise((done) => setTimeout(done, 100));
    }
    return lowest;
  });
  expect(faintest).toBe(1);
  await expect(owner.page.locator(".chip .res")).toHaveText("1080p");
  await expect(guest.page.locator(".chip .res")).toHaveText("1080p");

  await expect.poll(() => recorder.of(room, "room.started").length, { timeout: 10_000 }).toBe(1);
  await expect
    .poll(() => recorder.of(room, "room.updated").some((report) => report.body.people === 2), { timeout: 10_000 })
    .toBe(true);
  expect(recorder.reports.filter((report) => report.body.room === room).every((report) => report.signed)).toBe(true);
  await owner.context.close();
  await guest.context.close();
});

test("the owner's page wakes the video encoder before a screen is chosen, and a guest's page leaves it alone", async ({ browser }) => {
  const WOKEN = () => {
    const held = window as Window & { woken?: string[] };
    held.woken = [];
    Object.assign(window, {
      VideoEncoder: class {
        static async isConfigSupported(config: VideoEncoderConfig): Promise<VideoEncoderSupport> {
          return { supported: true, config };
        }
        configure = ({ codec, width, height }: VideoEncoderConfig) => held.woken!.push(`${codec} ${width}x${height}`);
        encode = () => held.woken!.push("frame");
        flush = async () => {};
        close = () => held.woken!.push("closed");
      },
    });
  };
  const woken = (page: Page) => page.evaluate(() => (window as Window & { woken?: string[] }).woken);
  const room = await openRoom({ quality: "1080p60" });
  const owner = await ownerPage(browser, room, true, (page) => page.addInitScript(WOKEN));
  await expect.poll(() => woken(owner.page)).toEqual(["avc1.64002A 1920x1080", "frame", "closed"]);

  const guest = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"), (page) => page.addInitScript(WOKEN));
  await guest.page.locator("#app[data-view=room]").waitFor();
  expect(await woken(guest.page)).toEqual([]);
  await Promise.all([owner.context.close(), guest.context.close()]);
});

test("closing the browser's picker says nothing went out before the first share, and that the screen goes on after it", async ({ browser }) => {
  const room = await openRoom();
  const { page, context } = await ownerPage(browser, room);
  const closesThePicker = () =>
    page.evaluate(() => {
      const picker = navigator.mediaDevices.getDisplayMedia;
      navigator.mediaDevices.getDisplayMedia = async () => {
        navigator.mediaDevices.getDisplayMedia = picker;
        throw new DOMException("Permission denied", "NotAllowedError");
      };
    });
  const choose = () => page.getByRole("dialog", { name: "O que você vai compartilhar?" }).getByRole("button", { name: "Tela inteira" }).click();

  await closesThePicker();
  await page.locator('[data-key="share-cta"]').click();
  await choose();
  await expect(page.locator("#notice")).toContainText("Você fechou a escolha de tela. Nada foi compartilhado.");

  await share(page);
  await closesThePicker();
  await page.getByRole("button", { name: "Trocar tela" }).first().click();
  await choose();
  await expect(page.locator("#notice")).toContainText("Você fechou a escolha de tela. A tela de antes continua.");
  await context.close();
});

test("while the owner shares, the owner's stage says what goes out and to how many, the tab's title says Compartilhando and its icon wears a red dot until it stops, the stage never plays the owner's own screen, and the viewer still gets it", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, false, (page) => page.addInitScript(FOCUS));
  const panel = owner.page.locator("#stage-msg");
  const band = panel.getByText(/^Ao vivo/);
  const stage = owner.page.locator("#stage");
  const icon = owner.page.locator('link[rel="icon"]');
  await expect(owner.page).toHaveTitle("Noite de jogo");
  await expect(icon).toHaveAttribute("href", ICON);
  await share(owner.page);
  await expect(owner.page).toHaveTitle("Compartilhando: Noite de jogo");
  await expect(icon).toHaveAttribute("href", LIVE_ICON);
  const drawn = await owner.page.request.get(LIVE_ICON);
  expect([drawn.status(), drawn.headers()["content-type"]]).toEqual([200, "image/png"]);
  expect(await focused(owner.page)).toEqual([]);
  await expect(panel.getByRole("heading")).toHaveText("Você está compartilhando a tela inteira");
  await expect(band).toHaveText("Ao vivo, ninguém entrou ainda");
  await expect(panel.locator("p")).toHaveCount(0);
  await expect(panel.getByRole("button")).toHaveText(["Trocar tela", "Parar de compartilhar", "Mostrar prévia"]);
  await expect(stage).not.toHaveClass(/live/);
  expect(await ownCapture(owner.page)).toBe(false);

  const guest = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect.poll(async () => (await frames(guest.page)).frames, { timeout: 20_000 }).toBeGreaterThanOrEqual(30);
  await expect(band).toHaveText("Ao vivo para 1 pessoa");
  await expect(guest.page).toHaveTitle("Noite de jogo");
  await expect(guest.page.locator('link[rel="icon"]')).toHaveAttribute("href", ICON);
  expect(await ownCapture(owner.page)).toBe(false);

  await panel.getByRole("button", { name: "Trocar tela" }).click();
  await owner.page.getByRole("dialog", { name: "O que você vai compartilhar?" }).getByRole("button", { name: "Aba do navegador" }).click();
  await expect(panel.getByRole("heading")).toHaveText("Você está compartilhando uma aba do navegador");
  expect(await focused(owner.page)).toEqual(["focus-captured-surface"]);
  expect(await ownCapture(owner.page)).toBe(false);

  await panel.getByRole("button", { name: "Mostrar prévia" }).click();
  await expect(stage).toHaveClass(/live/);
  await expect(panel).toBeEmpty();
  await expect.poll(() => ownCapture(owner.page)).toBe(true);
  await expect(owner.page.getByRole("button", { name: "Esconder prévia" })).toBeFocused();
  await expect(owner.page).toHaveTitle("Compartilhando: Noite de jogo");
  await expect(icon).toHaveAttribute("href", LIVE_ICON);
  await owner.page.getByRole("button", { name: "Esconder prévia" }).click();
  await expect(panel.getByRole("heading")).toHaveText("Você está compartilhando uma aba do navegador");
  await expect(stage).not.toHaveClass(/live/);
  expect(await ownCapture(owner.page)).toBe(false);

  await panel.getByRole("button", { name: "Parar de compartilhar" }).focus();
  await owner.page.keyboard.press("Enter");
  await expect(panel.getByRole("heading")).toHaveText("Você parou de compartilhar");
  await expect(owner.page).toHaveTitle("Noite de jogo");
  await expect(icon).toHaveAttribute("href", ICON);
  await expect(panel.getByRole("button", { name: "Compartilhar tela" })).toBeFocused();
  await expect(guest.page.locator("#stage-msg h2")).toHaveText("Ana parou de compartilhar");
  await Promise.all([owner.context.close(), guest.context.close()]);
});

test("switching the source keeps the viewers", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await share(owner.page);
  const guest = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect.poll(async () => isRed((await frames(guest.page)).pixel), { timeout: 20_000 }).toBe(true);
  const before = await frames(guest.page);

  await owner.page.locator("#stage-msg").getByRole("button", { name: "Trocar tela" }).click();
  await owner.page.getByRole("button", { name: "Jogo ou aplicativo" }).click();
  await expect.poll(async () => isBlue((await frames(guest.page)).pixel), { timeout: 20_000 }).toBe(true);
  const after = await frames(guest.page);
  expect(after.id).toBe(before.id);
  expect(after.frames).toBeGreaterThan(before.frames);
  await expect(guest.page.locator("#app")).toHaveAttribute("data-view", "room");
  await owner.page.getByRole("button", { name: /^Chat/ }).click();
  await expect(owner.page.locator(".ev")).toContainText(["Ana entrou", "Ana começou a compartilhar", "Bia entrou"]);
  await expect(owner.page.locator(".ev", { hasText: "Bia saiu" })).toHaveCount(0);
  await owner.context.close();
  await guest.context.close();
});

test("a password and approval gate the public link, and only the owner hears a knock", async ({ browser }) => {
  const room = await openRoom({ password: "pipoca" });
  const owner = await ownerPage(browser, room);
  await share(owner.page);

  const lia = await guestPage(browser, `/${room}`);
  await lia.page.getByLabel("Seu nome").fill("Lia");
  await lia.page.getByLabel("Senha da sala").fill("milho");
  await lia.page.getByRole("button", { name: "Entrar como visitante" }).click();
  await expect(lia.page.getByRole("alert")).toContainText("essa senha não confere");
  await expect(lia.page.getByLabel("Seu nome")).toHaveValue("Lia");
  await lia.page.getByLabel("Senha da sala").fill("pipoca");
  await lia.page.getByRole("button", { name: "Entrar como visitante" }).click();
  await expect(lia.page.getByRole("heading", { name: "Pedi para Ana deixar você entrar" })).toBeVisible();
  await expect.poll(() => heard(owner.page)).toEqual(notes("shared", "knock"));

  await owner.page.getByRole("button", { name: "1 esperando" }).click();
  await expect(owner.page.getByRole("heading", { name: "Sala de espera" })).toBeFocused();
  await owner.page.getByRole("dialog", { name: "Pessoas" }).getByRole("button", { name: "Aprovar Lia" }).click();
  await expect.poll(async () => isRed((await frames(lia.page)).pixel), { timeout: 20_000 }).toBe(true);
  await expect.poll(() => heard(lia.page)).toEqual(notes("admitted"));

  const rafa = await guestPage(browser, `/${room}`);
  await rafa.page.getByLabel("Seu nome").fill("Rafa");
  await rafa.page.getByLabel("Senha da sala").fill("pipoca");
  await rafa.page.getByRole("button", { name: "Entrar como visitante" }).click();
  await expect(rafa.page.locator("#app")).toHaveAttribute("data-view", "waiting");
  await expect(owner.page.getByRole("button", { name: "Recusar Rafa" })).toBeVisible();
  await expect(owner.page.locator("#notice.knock.on")).toHaveCount(0);
  expect(await heard(lia.page)).toEqual(notes("admitted"));
  await owner.page.getByRole("button", { name: "Recusar Rafa" }).click();
  await expect(rafa.page.getByRole("heading", { name: "Ana não liberou a sua entrada" })).toBeVisible();
  expect(JSON.stringify(recorder.reports.filter((report) => report.body.room === room))).not.toMatch(/Lia|Rafa/);
  await Promise.all([owner.context.close(), lia.context.close(), rafa.context.close()]);
});

test("a visitor signs in with Discord and the room shows the Discord name and picture, from the knock to the chat", async ({ browser }) => {
  const picture = `https://cdn.discordapp.com/avatars/1500000000000000005/${"b".repeat(32)}.png?size=64`;
  discord.user = { id: "1500000000000000005", username: "bia", global_name: "Bia Souza", avatar: "b".repeat(32), email: "bia@example.com" };
  const room = await openRoom();
  const owner = await ownerPage(browser, room, true, pictures);
  const bia = await guestPage(browser, `/${room}`, pictures);
  const signIn = bia.page.getByRole("link", { name: "Entrar com Discord" });
  await expect(bia.page.getByText("Para usar a sua foto e o seu nome do Discord.")).toBeVisible();

  await signIn.click();
  await expect(bia.page.locator(".me")).toContainText("Bia Souza");
  await expect(bia.page.locator(".me img.av")).toHaveAttribute("src", picture);
  expect(new URL(bia.page.url()).hash).toBe("");
  expect(discord.asked.at(-1)).toMatchObject({ client_id: DISCORD_APP.id, scope: "identify", prompt: "none", response_type: "code" });
  expect(discord.exchanged.at(-1)).toMatchObject({ grant_type: "authorization_code", code: `code-${discord.asked.length}` });

  await bia.page.getByRole("button", { name: "Usar outro nome" }).click();
  await expect(bia.page.getByLabel("Seu nome")).toBeFocused();
  await signIn.click();
  await expect(bia.page.locator(".me")).toContainText("Bia Souza");
  await bia.page.getByRole("button", { name: "Pedir para entrar" }).click();
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "waiting");

  await expect(owner.page.locator("#notice.knock img.av")).toHaveAttribute("src", picture);
  await expect(owner.page.locator("#notice.knock")).toContainText("Bia Souza");
  await owner.page.getByRole("button", { name: "Aprovar Bia Souza" }).click();
  await bia.page.locator("#app[data-view=room]").waitFor();
  await owner.page.locator('[data-key="b-people"]').click();
  const people = owner.page.getByRole("dialog", { name: "Pessoas" });
  await expect(people.locator(".mb", { hasText: "Bia Souza" }).locator("img.av")).toHaveAttribute("src", picture);
  await expect(people.locator(".mb", { hasText: "Ana" }).locator("span.av")).toHaveText("A");

  await bia.page.getByRole("button", { name: /^Chat/ }).click();
  await bia.page.getByLabel("Mensagem", { exact: true }).fill("oi, gente");
  await bia.page.getByLabel("Mensagem", { exact: true }).press("Enter");
  await owner.page.getByRole("button", { name: /^Chat/ }).click();
  await expect(owner.page.locator(".cm", { hasText: "oi, gente" }).locator("img.av")).toHaveAttribute("src", picture);
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("the owner who signs in with Discord on the room's public link lands in the room as its owner, never on Pedir para entrar", async ({ browser }) => {
  discord.user = { id: OWNER.id, username: "ana", global_name: "Ana Souza", avatar: "a".repeat(32) };
  const room = await openRoom({ password: "pipoca" });
  const ana = await guestPage(browser, `/${room}`, (page) => Promise.all([pictures(page), page.addInitScript(SCREENS)]));
  await ana.page.getByRole("link", { name: "Entrar com Discord" }).click();

  await expect(ana.page.locator("#app")).toHaveAttribute("data-view", "room");
  await expect(ana.page.locator("#app")).toHaveAttribute("data-role", "owner");
  const seen = await screens(ana.page);
  expect(seen.map(([view]) => view)).toEqual(["loading", "entering", "room"]);
  expect(seen).toContainEqual(["entering", "Entrando na sua sala..."]);
  await expect(ana.page.locator('[data-key="share-cta"]')).toBeVisible();
  await ana.context.close();
});

test("the owner who signed in with Discord comes back alone after a dropped connection, past the 15 minutes of the sign-in, and enters the public link as its owner later", async ({ browser }) => {
  const room = await openRoom({ password: "pipoca" });
  const wire = new Wire();
  const ana = await guestPage(browser, `/${room}#discord=${await discordLogin(room, { owner: true })}`, async (page) => {
    await page.clock.install();
    await page.addInitScript(SCREENS);
    await wire.cut(page);
  });
  await expect(ana.page.locator("#app")).toHaveAttribute("data-role", "owner");
  await ana.page.clock.fastForward("16:00");

  await wire.drop(CLOSE.silent);
  await expect(ana.page.getByText("Tentando voltar à sala...")).toBeVisible();
  await expect.poll(async () => ana.page.clock.runFor(1000).then(() => wire.dialled), { intervals: [50] }).toBe(2);
  await expect(ana.page.locator("#app")).toHaveAttribute("data-view", "room");
  await expect(ana.page.locator("#app")).toHaveAttribute("data-role", "owner");
  expect((await screens(ana.page)).map(([view]) => view)).toEqual(["loading", "entering", "room", "lost", "room"]);

  const later = await ana.context.newPage();
  await later.goto(`/${room}`);
  await expect(later.locator("#app")).toHaveAttribute("data-role", "owner");
  await ana.context.close();
});

test("a sign-in marked as the owner's that the room does not take, signed before the secret changed, lands on the join screen with the Discord error", async ({ browser }) => {
  const room = await openRoom();
  const stale = await discordLogin(room, { owner: true }, "the-secret-before");
  const ana = await guestPage(browser, `/${room}#discord=${stale}`);

  await expect(ana.page.locator("#app")).toHaveAttribute("data-view", "join");
  await expect(ana.page.getByText("Não consegui entrar com o Discord. Tente de novo ou escreva o seu nome.")).toBeVisible();
  await expect(ana.page.getByRole("link", { name: "Entrar com Discord" })).toBeVisible();
  await expect(ana.page.locator(".me")).toHaveCount(0);
  await ana.context.close();
});

test("the browser that opened the owner's link enters the room's public link as its owner, and any other browser gets the join screen", async ({ browser }) => {
  const room = await openRoom({ password: "pipoca" });
  const owner = await ownerPage(browser, room);
  const again = await owner.context.newPage();
  await again.goto(`/${room}`);
  await expect(again.locator("#app")).toHaveAttribute("data-view", "room");
  await expect(again.locator("#app")).toHaveAttribute("data-role", "owner");

  const stranger = await guestPage(browser, `/${room}`);
  await expect(stranger.page.locator("#app")).toHaveAttribute("data-view", "join");
  await Promise.all([owner.context.close(), stranger.context.close()]);
});

test("the owner answers a knock from its notice and keeps the controls while someone waits, and a viewer sees none of it", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "room");
  const notice = owner.page.locator("#notice.knock.on");

  const rafa = await knock(browser, room, "Rafa");
  await expect(notice.locator(".kn-t")).toHaveText("Rafa quer entrar");
  await expect(owner.page.getByRole("button", { name: "1 esperando" })).toBeVisible();
  await expect(bia.page.getByText("1 esperando")).toHaveCount(0);
  await expect(bia.page.getByText("Rafa")).toHaveCount(0);
  await notice.getByRole("button", { name: "Aprovar Rafa" }).click();
  await expect(rafa.page.locator("#app")).toHaveAttribute("data-view", "room");
  await expect(notice).toHaveCount(0);
  await owner.page.getByRole("button", { name: /^Mostrar quem está na sala/ }).click();
  const people = owner.page.getByRole("dialog", { name: "Pessoas" });
  await expect(people.getByText("Ninguém esperando agora. Quando alguém pedir para entrar, você vai ver aqui.")).toBeVisible();
  await expect(people.getByRole("button", { name: "Tirar Rafa da sala" })).toHaveCSS("color", "rgb(192, 38, 26)");
  await owner.page.keyboard.press("Escape");
  await expect(owner.page.getByRole("button", { name: /esperando$/ })).toHaveCount(0);

  const caio = await knock(browser, room, "Caio");
  await expect(notice.locator(".kn-t")).toHaveText("Caio quer entrar");
  await owner.page.keyboard.press("Escape");
  await expect(notice).toHaveCount(0);
  await expect(owner.page.getByRole("button", { name: "1 esperando" })).toBeVisible();
  await Promise.all([owner.page.mouse.move(640, 500), bia.page.mouse.move(640, 500)]);
  await owner.page.waitForTimeout(4000);
  await expect(bia.page.locator("#app")).toHaveClass(/idle/);
  await expect(owner.page.locator("#app")).not.toHaveClass(/idle/);
  const lia = await knock(browser, room, "Lia");
  await notice.getByRole("button", { name: "Ver todos" }).click();
  await expect(owner.page.getByRole("heading", { name: "Sala de espera" })).toBeFocused();
  await expect(notice).toHaveCount(0);
  await expect(owner.page.getByRole("button", { name: /^Aprovar / })).toHaveText(["Aprovar", "Aprovar"]);
  await Promise.all([owner.context.close(), bia.context.close(), rafa.context.close(), caio.context.close(), lia.context.close()]);
});

test("on a phone the tab bar holds the panels and counts who waits, and the knock notice covers no tab, title or Salvar", async ({ browser }) => {
  const room = await openRoom();
  const phone = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true };
  const context = await browser.newContext(phone);
  const owner = await context.newPage();
  await owner.goto(await link(room, "owner"));
  await owner.locator("#app[data-view=room]").waitFor();
  const tabs = owner.getByRole("navigation", { name: "Controles da sala" });
  const notice = owner.locator("#notice.knock.on");
  const clear = async (...covered: Locator[]) => {
    await owner.waitForTimeout(300);
    const shown = (await notice.boundingBox())!;
    for (const target of covered) {
      const box = (await target.boundingBox())!;
      const apart = shown.y + shown.height <= box.y || box.y + box.height <= shown.y || shown.x + shown.width <= box.x || box.x + box.width <= shown.x;
      expect(apart, `the notice covers ${await target.textContent()}`).toBe(true);
    }
  };
  await expect(tabs.getByRole("button")).toHaveText(["Chat", "Pessoas", "Configurações"]);

  const rafa = await knock(browser, room, "Rafa");
  await expect(notice.locator(".kn-t")).toHaveText("Rafa quer entrar");
  await expect(tabs.getByRole("button", { name: "Pessoas, 1 esperando" })).toBeVisible();
  await clear(tabs);
  await tabs.getByRole("button", { name: /^Pessoas/ }).click();
  await expect(owner.getByRole("heading", { name: "Sala de espera" })).toBeFocused();
  await expect(notice).toHaveCount(0);
  const lia = await knock(browser, room, "Lia");
  await expect(owner.getByRole("button", { name: "Recusar Lia" })).toBeVisible();
  await expect(notice).toHaveCount(0);
  await tabs.getByRole("button", { name: /^Configurações/ }).click();
  const caio = await knock(browser, room, "Caio");
  await expect(notice.locator(".kn-t")).toHaveText("Caio quer entrar");
  await clear(owner.locator("#sh-t"), owner.getByRole("button", { name: "Salvar" }), tabs);

  const viewer = await browser.newContext(phone);
  const bia = await viewer.newPage();
  await bia.goto(await link(room, "guest", "1500000000000000005", "Bia"));
  await bia.locator("#app[data-view=room]").waitFor();
  const biaTabs = bia.getByRole("navigation", { name: "Controles da sala" });
  await expect(biaTabs.getByRole("button", { name: "Pessoas" })).toBeVisible();
  await biaTabs.getByRole("button", { name: "Configurações" }).click();
  await expect(bia.getByRole("switch", { name: "Avisos com som" })).toBeChecked();
  await expect(bia.locator("#notice.knock")).toHaveCount(0);
  await Promise.all([context.close(), viewer.close(), rafa.context.close(), lia.context.close(), caio.context.close()]);
});

test("invite only refuses the public link and takes a personal one", async ({ browser }) => {
  const room = await openRoom({ access: "invite" });
  const visitor = await guestPage(browser, `/${room}`);
  await expect(visitor.page.getByRole("heading", { name: "Essa sala é só para quem Ana escolheu" })).toBeVisible();
  const owner = await ownerPage(browser, room);
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect.poll(async () => isRed((await frames(bia.page)).pixel), { timeout: 20_000 }).toBe(true);
  await Promise.all([visitor.context.close(), owner.context.close(), bia.context.close()]);
});

test("a full room says so", async ({ browser }) => {
  const room = await openRoom({ seats: 1 });
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "room");
  const caio = await guestPage(browser, await link(room, "guest", "1600000000000000006", "Caio"));
  await expect(caio.page.getByRole("heading", { name: "A sala está cheia" })).toBeVisible();
  await Promise.all([bia.context.close(), caio.context.close()]);
});

test("the chat reaches everyone and tells who came and went between the messages, in order", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "room");

  await bia.page.getByRole("button", { name: /^Chat/ }).click();
  await bia.page.getByLabel("Mensagem", { exact: true }).fill("oi, gente");
  await bia.page.getByLabel("Mensagem", { exact: true }).press("Enter");
  await expect(owner.page.getByRole("button", { name: "Chat, 1" })).toBeVisible();
  await owner.page.getByRole("button", { name: /^Chat/ }).click();
  await expect(owner.page.locator(".cm")).toContainText("oi, gente");

  await bia.page.getByRole("button", { name: "Sair da sala" }).click();
  await expect(bia.page.getByRole("heading", { name: "Você saiu da sala" })).toBeVisible();
  await expect(owner.page.getByRole("tab")).toHaveCount(0);
  await expect(owner.page.locator(".fl > li")).toContainText(["Ana entrou", "Bia entrou", "oi, gente", "Bia saiu"]);
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("the emoji button puts the emoji where the cursor is", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await owner.page.getByRole("button", { name: /^Chat/ }).click();
  const field = owner.page.getByLabel("Mensagem", { exact: true });
  await field.fill("boa jogada");
  await field.evaluate((input: HTMLInputElement) => input.setSelectionRange(3, 3));

  await owner.page.getByRole("button", { name: "Escolher emoji" }).click();
  await expect(owner.page.getByRole("group", { name: "Emojis" })).toBeVisible();
  await owner.page.getByRole("button", { name: "🔥" }).click();
  await expect(owner.page.getByRole("group", { name: "Emojis" })).toBeHidden();
  await expect(field).toHaveValue("boa🔥 jogada");
  await expect(field).toBeFocused();

  await owner.page.getByRole("button", { name: "Escolher emoji" }).click();
  await owner.page.keyboard.press("Escape");
  await expect(owner.page.getByRole("group", { name: "Emojis" })).toBeHidden();
  await expect(owner.page.getByRole("heading", { name: "Chat da sala" })).toBeVisible();
  await field.press("Enter");
  const message = owner.page.locator(".cm-t").last();
  await expect(message).toHaveText("boa jogada");
  await expect(message.getByRole("img", { name: "🔥" })).toHaveAttribute("src", "/assets/twemoji/1f525.svg");
  await field.fill("🎉🐶");
  await field.press("Enter");
  await expect(owner.page.locator(".cm-t.jumbo").getByRole("img")).toHaveCount(2);
  for (const image of await owner.page.locator(".cm-t img, .emoji img").all()) {
    expect(await image.evaluate((element: HTMLImageElement) => element.complete && element.naturalWidth > 0)).toBe(true);
  }
  await owner.context.close();
});

test("the owner's settings hold Geral, Resolução and Permissão under one Salvar, and the end time sits under the title", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  const page = owner.page;
  await expect(page.getByRole("button", { name: "Ver atalhos" })).toHaveCount(0);
  await expect(page.locator(".bar select")).toHaveCount(0);

  await page.getByRole("button", { name: /^Configurações/ }).click();
  const panel = page.getByRole("dialog", { name: "Configurações da sala" });
  await expect(panel.locator(".sh-sub")).toHaveText(/^A sala expira automaticamente às \d{2}:\d{2}\.$/);
  await expect(panel.getByRole("tab")).toHaveText(["Geral", "Resolução", "Permissão"]);
  await expect(panel.getByRole("tab", { name: "Geral" })).toHaveAttribute("aria-selected", "true");
  const general = panel.getByRole("tabpanel", { name: "Geral" });
  await expect(general.locator(".lbl")).toHaveText(["Assunto", "Link da sala", "Idioma", "Sons"]);
  await expect(general.getByRole("textbox", { name: "Link da sala" })).toHaveValue(`${BASE}/${room}`);
  await expect(general.getByRole("button", { name: "Copiar link" })).toBeVisible();
  await expect(general.getByText("Muda o idioma só para você. O padrão é o idioma do seu servidor do Discord.")).toBeVisible();
  await expect(general.locator(".opt-t > span:first-child")).toHaveText(["Notificar com som quando alguém pede para entrar", "Avisos com som", "Entradas e saídas"]);
  await expect(general.getByText("O som toca só para você, que é dono da sala.")).toBeVisible();
  const sounds = general.getByRole("group", { name: "Sons" });
  await expect(sounds.locator("legend + *")).toHaveText("Muda os sons só para você.");
  const save = panel.getByRole("button", { name: "Salvar" });
  await expect(save).toBeDisabled();
  await general.getByLabel("Assunto").fill("Filme");
  await expect(panel.locator("#save-why")).toHaveText("Mudanças: assunto.");

  await panel.getByRole("tab", { name: "Resolução" }).click();
  const quality = panel.getByRole("group", { name: "Qualidade da transmissão" });
  await expect(quality.getByRole("radio", { name: "1080p a 60 fps" })).toBeChecked();
  await expect(quality.getByRole("radio", { name: "720p a 60 fps" })).toBeEnabled();
  await expect(quality.getByRole("radio", { name: "1080p a 30 fps" })).toBeEnabled();
  await expect(quality.getByRole("radio", { name: "1440p a 30 fps, ✨ Premium" })).toBeDisabled();
  await expect(quality.locator(".choice")).toHaveText(["720p60 fps", "1080p30 fps", "1080p60 fps", "1440p30 fps✨ Premium"]);
  const heights = await quality.locator(".choice").evaluateAll((tiles) => tiles.map((tile) => tile.getBoundingClientRect().height));
  expect(new Set(heights).size).toBe(1);
  await expect(quality.getByRole("list", { name: "Recomendação" }).getByRole("listitem")).toHaveText([
    "Movimento: 720p a 60 fps, para jogos e vídeos",
    "Nitidez: 1080p a 30 fps, para texto, código e slides",
  ]);
  await quality.locator("label", { has: page.getByRole("radio", { name: "720p a 60 fps" }) }).click();
  await expect(panel.locator("#save-why")).toHaveText("Mudanças: assunto e qualidade da transmissão.");

  await panel.getByRole("tab", { name: "Resolução" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(panel.getByRole("tab", { name: "Permissão" })).toBeFocused();
  const access = panel.getByRole("tabpanel", { name: "Permissão" });
  await expect(access.locator(".fld > .lbl")).toHaveText(["Lugares", "Quem entra", "Senha"]);
  await expect(access.getByText("Você, dono da sala, não ocupa lugar.")).toBeVisible();
  await expect(access.locator(".choice")).toHaveText(["Até 5", "Até 10", "Sem limite✨ Premium"]);
  await expect(access.getByText("Sem senha. Quem tiver o link pede para entrar.")).toBeVisible();
  await access.locator("label", { hasText: "Só quem você escolher" }).click();
  await expect(access.getByText("Sem senha. Quem você escolher entra direto.")).toBeVisible();
  await access.locator("label", { hasText: "Você aprova cada pessoa" }).click();
  await expect(general).toBeHidden();

  await save.click();
  await expect(panel.locator("#save-why")).toHaveText("Salvo");
  await panel.getByRole("tab", { name: "Resolução" }).click();
  await expect(quality.getByRole("radio", { name: "720p a 60 fps" })).toBeChecked();
  await expect(page.locator(".bar .id-t")).toHaveText("Filme");

  await panel.getByRole("tab", { name: "Geral" }).click();
  await general.getByRole("switch", { name: /^Avisos com som/ }).uncheck();
  await expect(general.getByRole("switch", { name: /^Entradas e saídas/ })).toBeDisabled();
  await expect(general.getByRole("switch", { name: /^Notificar com som/ })).toBeEnabled();
  await general.getByLabel("Idioma").selectOption("en-us");
  await expect(page.getByRole("heading", { name: "Room settings" })).toBeVisible();
  await expect(page.getByRole("tab")).toHaveText(["General", "Resolution", "Access"]);
  await expect(page.getByRole("button", { name: "Save" })).toBeDisabled();

  await page.reload();
  await page.getByRole("button", { name: /^Settings/ }).click();
  await expect(page.getByRole("switch", { name: /^Sound alerts/ })).not.toBeChecked();
  await expect(page.getByRole("switch", { name: /^Arrivals and departures/ })).toBeDisabled();
  await expect(page.getByRole("switch", { name: /^Play a sound when someone asks to come in/ })).toBeChecked();
  await owner.context.close();
});

test("a viewer's settings are the end time, the language and the sounds, with no tabs and no Salvar", async ({ browser }) => {
  const room = await openRoom();
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect(bia.page.locator(".bar select")).toHaveCount(0);
  await bia.page.getByRole("button", { name: /^Configurações/ }).click();
  const panel = bia.page.getByRole("dialog", { name: "Configurações" });
  await expect(panel.locator(".sh-sub")).toHaveText(/^A sala expira automaticamente às \d{2}:\d{2}\.$/);
  await expect(panel.getByRole("tab")).toHaveCount(0);
  await expect(panel.locator(".lbl")).toHaveText(["Idioma", "Sons"]);
  await expect(panel.getByRole("switch")).toHaveCount(2);
  await expect(panel.getByRole("switch", { name: /^Avisos com som/ })).toBeChecked();
  await expect(panel.getByLabel("Idioma")).toHaveValue("pt-br");
  await expect(panel.getByRole("button", { name: "Salvar" })).toHaveCount(0);
  await bia.context.close();
});

test("the owner's quality chip opens the modes with their frame rates and explains the one picked", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "room");
  const chip = owner.page.getByRole("button", { name: /^Mudar a qualidade/ });
  await expect(chip).toHaveText("1080p");
  await chip.click();
  const menu = owner.page.getByRole("menu", { name: "Qualidade da transmissão" });
  await expect(menu.getByRole("menuitemradio")).toHaveText(["720p60 fps", "1080p30 fps", "1080p60 fps", "1440p✨ Premium30 fps"]);
  await expect(menu.getByRole("menuitemradio", { name: "1440p a 30 fps, ✨ Premium" })).toBeDisabled();
  await expect(menu.getByRole("menuitemradio", { name: "1080p a 60 fps" })).toHaveAttribute("aria-checked", "true");
  await expect(menu.getByRole("menuitemradio", { name: "1080p a 60 fps" })).toBeFocused();
  await expect(menu.locator(".qm-x")).toHaveText("1080p a 60 fps: a resolução escolhida, com a nitidez do texto e o movimento dos jogos");

  await menu.getByRole("menuitemradio", { name: "720p a 60 fps" }).click();
  await expect(menu.getByRole("menuitemradio", { name: "720p a 60 fps" })).toHaveAttribute("aria-checked", "true");
  await expect(menu.locator(".qm-x")).toHaveText("720p a 60 fps: a resolução escolhida, recomendada para jogos e vídeos");
  await expect(chip).toHaveText("720p");
  await expect(menu.getByRole("menuitemradio", { name: "1440p a 30 fps, ✨ Premium" })).toBeDisabled();
  await menu.getByRole("menuitemradio", { name: "1440p a 30 fps, ✨ Premium" }).click({ force: true });
  await expect(menu.getByRole("menuitemradio", { name: "720p a 60 fps" })).toHaveAttribute("aria-checked", "true");

  await owner.page.keyboard.press("ArrowDown");
  await expect(menu.getByRole("menuitemradio", { name: "720p a 60 fps" })).toBeFocused();
  await owner.page.keyboard.press("ArrowDown");
  await expect(menu.getByRole("menuitemradio", { name: "1080p a 30 fps" })).toBeFocused();
  await owner.page.keyboard.press("ArrowDown");
  await expect(menu.getByRole("menuitemradio", { name: "1080p a 60 fps" })).toBeFocused();
  await owner.page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  await expect(chip).toBeFocused();
  await owner.page.getByRole("button", { name: /^Configurações/ }).click();
  await owner.page.getByRole("tab", { name: "Resolução" }).click();
  await expect(owner.page.getByRole("radio", { name: "720p a 60 fps" })).toBeChecked();
  await expect(bia.page.getByRole("button", { name: /^Mudar a qualidade/ })).toHaveCount(0);
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("the server's name tells when the room ends, on hover on a computer and on a tap on a phone", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  const tip = owner.page.getByRole("tooltip");
  await expect(tip).toBeHidden();
  await owner.page.getByText("Toca do Keiko").hover();
  await expect(tip).toBeVisible();
  await expect(tip).toHaveText(/^A sala expira automaticamente às \d{2}:\d{2}\.$/);
  await expect(owner.page.locator(".idb .tap")).toBeHidden();
  await owner.page.mouse.move(640, 500);
  await expect(tip).toBeHidden();

  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const phone = await context.newPage();
  await phone.goto(await link(room, "guest", "1500000000000000005", "Bia"));
  await phone.locator("#app[data-view=room]").waitFor();
  await expect(phone.locator(".idb .tap")).toBeVisible();
  await phone.getByText("Toca do Keiko").tap();
  await expect(phone.getByRole("tooltip")).toBeVisible();
  await phone.locator("#stage").tap();
  await expect(phone.getByRole("tooltip")).toBeHidden();
  await Promise.all([owner.context.close(), context.close()]);
});

test("saving the settings says Salvo and turns Salvar off until something changes again", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await owner.page.getByRole("button", { name: /^Configurações/ }).click();
  const save = owner.page.getByRole("button", { name: "Salvar" });
  await owner.page.getByLabel("Assunto").fill("Filme");
  await save.click();
  await expect(owner.page.locator("#save-why")).toHaveText("Salvo");
  await expect(save).toBeDisabled();
  await expect(owner.page.locator(".bar .id-t")).toHaveText("Filme");
  await owner.page.getByLabel("Assunto").fill("Filme de terror");
  await expect(save).toBeEnabled();
  await owner.context.close();
});

test("the sharer sends each mode at its own rate and keeps its resolution, Premium's 1440p at 30 fps included, and a relayed viewer at most 720p at 30 fps", async ({ browser }) => {
  const direct = await openRoom();
  const owner = await ownerPage(browser, direct, true, (page) => page.addInitScript(NETWORK, { relay: false, squeezed: false }));
  await share(owner.page);
  const bia = await guestPage(browser, await link(direct, "guest", "1500000000000000005", "Bia"));
  await expect.poll(() => encoding(owner.page), { timeout: 20_000 }).toEqual({ maxBitrate: 8_000_000, maxFramerate: 60, scaleResolutionDownBy: 1, degradation: "maintain-resolution" });
  await owner.page.getByRole("button", { name: /^Mudar a qualidade/ }).click();
  await owner.page.getByRole("menuitemradio", { name: "1080p a 30 fps" }).click();
  await expect.poll(() => encoding(owner.page)).toEqual({ maxBitrate: 6_000_000, maxFramerate: 30, scaleResolutionDownBy: 1, degradation: "maintain-resolution" });
  await owner.page.getByRole("menuitemradio", { name: "720p a 60 fps" }).click();
  await expect.poll(() => encoding(owner.page)).toEqual({ maxBitrate: 4_500_000, maxFramerate: 60, scaleResolutionDownBy: 1, degradation: "maintain-resolution" });

  const premium = await openRoom({ plan: "premium", limits: { viewers: null, quality: "1440p30", hours: null }, expires_at: null, seats: null });
  const big = await ownerPage(browser, premium, false, async (page) => {
    await page.addInitScript(CANVAS_CAPTURE, { width: 2560, height: 1440 });
    await page.addInitScript(NETWORK, { relay: false, squeezed: false });
  });
  await share(big.page);
  const mari = await guestPage(browser, await link(premium, "guest", "1700000000000000007", "Mari"));
  await expect.poll(() => encoding(big.page), { timeout: 20_000 }).toEqual({ maxBitrate: 8_000_000, maxFramerate: 60, scaleResolutionDownBy: 1, degradation: "maintain-resolution" });
  await big.page.getByRole("button", { name: /^Mudar a qualidade/ }).click();
  await big.page.getByRole("menuitemradio", { name: "1440p a 30 fps" }).click();
  await expect.poll(() => encoding(big.page)).toEqual({ maxBitrate: 9_000_000, maxFramerate: 30, scaleResolutionDownBy: 1, degradation: "maintain-resolution" });

  const relayed = await openRoom();
  const sharer = await ownerPage(browser, relayed, false, async (page) => {
    await page.addInitScript(CANVAS_CAPTURE, { width: 1920, height: 1080 });
    await page.addInitScript(NETWORK, { relay: true, squeezed: false });
  });
  await share(sharer.page);
  const davi = await guestPage(browser, await link(relayed, "guest", "1600000000000000006", "Davi"));
  await expect.poll(() => encoding(sharer.page), { timeout: 20_000 }).toEqual({ maxBitrate: 2_500_000, maxFramerate: 30, scaleResolutionDownBy: 1.5, degradation: "maintain-resolution" });
  await Promise.all([owner.context.close(), bia.context.close(), big.context.close(), mari.context.close(), sharer.context.close(), davi.context.close()]);
});

test("a 1080p window shared at 1080p and 60 fps reaches the viewer at 1080p from its first frames, not as a small picture that climbs", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, false, (page) => page.addInitScript(CANVAS_CAPTURE, { width: 1920, height: 1080, fps: 60 }));
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"), (page) => page.addInitScript(NETWORK, { relay: false, squeezed: false }));
  const received = await heights(bia.page, 3);
  expect(received.length).toBeGreaterThan(8);
  expect(received).toEqual(received.map(() => 1080));
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("on a slow connection a 1080p picture is sent at 720p until the connection recovers, while a 720p one keeps its size and gives up frames", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, false, async (page) => {
    await page.addInitScript(CANVAS_CAPTURE, { width: 1920, height: 1080 });
    await page.addInitScript(NETWORK, { relay: false, squeezed: false });
  });
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"), (page) => page.addInitScript(NETWORK, { relay: false, squeezed: false }));
  const scale = async () => (await encoding(owner.page))?.scaleResolutionDownBy;
  await expect.poll(async () => (await heights(bia.page, 0.5)).at(-1), { timeout: 20_000 }).toBe(1080);

  await squeeze(owner.page, true);
  await expect.poll(scale, { timeout: 30_000 }).toBe(1.5);
  expect((await encoding(owner.page))?.degradation).toBe("maintain-resolution");
  await expect.poll(async () => (await heights(bia.page, 0.5)).at(-1), { timeout: 10_000 }).toBe(720);

  await squeeze(owner.page, false);
  await expect.poll(scale, { timeout: 40_000 }).toBe(1);
  await expect.poll(async () => (await heights(bia.page, 0.5)).at(-1), { timeout: 10_000 }).toBe(1080);

  await owner.page.mouse.move(640, 200);
  await owner.page.getByRole("button", { name: /^Mudar a qualidade/ }).click();
  await owner.page.getByRole("menuitemradio", { name: "720p a 60 fps" }).click();
  await expect.poll(async () => (await encoding(owner.page))?.maxBitrate).toBe(4_500_000);
  const full = await scale();
  await squeeze(owner.page, true);
  await owner.page.waitForTimeout(10_000);
  expect(await scale()).toBe(full);
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("a picture with more movement than the mode has bits for keeps 1080p on a good connection, and the sharer is not told theirs is slow", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, false, async (page) => {
    await page.addInitScript(CANVAS_CAPTURE, { width: 1920, height: 1080, fps: 60, busy: 500 });
    await page.addInitScript(NETWORK, { relay: false, squeezed: false, available: 20_000_000 });
  });
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"), (page) => page.addInitScript(NETWORK, { relay: false, squeezed: false }));
  const received = await heights(bia.page, 28);
  expect(received.length).toBeGreaterThan(50);
  expect(new Set(received)).toEqual(new Set([1080]));
  await expect(owner.page.locator("#notice")).not.toHaveText("Parece que a sua conexão está um pouco lenta, então vou baixar a qualidade da transmissão até ela melhorar.");
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("a viewer whose picture stays below the chosen mode sees Conexão lenta beside the quality chip in the top bar, never over the picture, with what it means on hover and only the icon on a phone, until it recovers", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"), (page) => page.addInitScript(NETWORK, { relay: false, squeezed: false }));
  const notice = bia.page.locator(".bar").getByRole("button", { name: "Conexão lenta" });
  const tip = bia.page.locator(".bar .tip").filter({ hasText: SLOW });
  const beside = () =>
    bia.page.evaluate(() => {
      const chip = document.querySelector(".qw")!.getBoundingClientRect();
      const mark = document.querySelector("#slow .slow")!.getBoundingClientRect();
      return { gap: Math.round(mark.left - chip.right), middle: Math.round(mark.top + mark.height / 2 - (chip.top + chip.height / 2)) };
    });
  await expect.poll(async () => (await frames(bia.page)).frames, { timeout: 20_000 }).toBeGreaterThanOrEqual(30);
  await bia.page.waitForTimeout(12_000);
  await expect(notice).toHaveCount(0);

  await squeeze(bia.page, true);
  await expect(notice).toBeVisible({ timeout: 30_000 });
  await expect(bia.page.locator(".bar").getByRole("status").filter({ has: bia.page.getByRole("button", { name: "Conexão lenta" }) })).toHaveAttribute("aria-live", "polite");
  await expect(bia.page.locator("#stage")).not.toContainText("lenta");
  expect(await beside()).toEqual({ gap: 8, middle: 0 });
  await expect(tip).toBeHidden();
  await bia.page.mouse.move(640, 480);
  await notice.hover();
  await expect(tip).toHaveText(SLOW, { useInnerText: true });
  await expect(notice).toHaveAccessibleDescription(SLOW);
  await bia.page.mouse.move(640, 500);
  await expect(tip).toBeHidden();

  await bia.page.setViewportSize({ width: 390, height: 844 });
  await expect(bia.page.locator(".tabs")).toBeVisible();
  await expect(notice).toBeVisible();
  expect((await notice.boundingBox())!.width).toBeLessThanOrEqual(44);
  await notice.hover();
  await expect(tip).toHaveText(`Conexão lenta ${SLOW}`, { useInnerText: true });

  await squeeze(bia.page, false);
  await expect(notice).toHaveCount(0, { timeout: 30_000 });
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("the settings end with Testes only where the service runs with its test tools, and its idle button brings the owner the real warning, which Manter aberta answers as a secondary button in light and dark", async ({ browser }) => {
  const plain = await openRoom();
  const plainOwner = await ownerPage(browser, plain);
  const plainBia = await guestPage(browser, await link(plain, "guest", "1500000000000000005", "Bia"));
  for (const page of [plainOwner.page, plainBia.page]) {
    await page.getByRole("button", { name: /^Configurações/ }).click();
    await expect(page.getByRole("dialog", { name: /^Configurações/ })).toBeVisible();
    await expect(page.getByRole("group", { name: "Testes" })).toHaveCount(0);
  }

  const room = await openRoom({}, TOOLS);
  const owner = await ownerPage(browser, room, true, async () => {}, TOOLS);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia", TOOLS));
  await bia.page.getByRole("button", { name: /^Configurações/ }).click();
  const biaTests = bia.page.getByRole("group", { name: "Testes" });
  await expect(biaTests.getByRole("switch", { name: /^Simular conexão lenta/ })).not.toBeChecked();
  await expect(biaTests.getByRole("button")).toHaveCount(0);

  await owner.page.getByRole("button", { name: /^Configurações/ }).click();
  const tests = owner.page.getByRole("tabpanel", { name: "Geral" }).getByRole("group", { name: "Testes" });
  await expect(tests.getByRole("switch", { name: /^Simular conexão lenta/ })).not.toBeChecked();
  await tests.getByRole("button", { name: "Mostrar aviso de sala parada" }).click();
  const notice = owner.page.locator("#notice");
  await expect(notice).toContainText("Opa, parece que não há nada acontecendo por aqui, então a sala irá fechar por inatividade em 5 minutos.");
  await expect.poll(() => heard(owner.page)).toEqual(notes("ending"));
  const keep = notice.getByRole("button", { name: "Manter aberta" });
  for (const [scheme, surface, ink] of [
    ["light", "rgb(255, 255, 255)", "rgb(20, 23, 28)"],
    ["dark", "rgb(23, 27, 34)", "rgb(238, 241, 246)"],
  ] as const) {
    await owner.page.emulateMedia({ colorScheme: scheme });
    await expect(notice).toHaveCSS("background-color", surface);
    await expect(keep).toHaveCSS("background-color", surface);
    await expect(keep).toHaveCSS("color", ink);
  }
  await keep.click();
  await expect(notice).toHaveText("A sala continuará aberta.");
  await expect(bia.page.locator("#notice")).not.toContainText("a sala vai fechar por inatividade");
  await Promise.all([plainOwner.context.close(), plainBia.context.close(), owner.context.close(), bia.context.close()]);
});

test("with the test tools, a viewer who turns on Simular conexão lenta gets 720p with fewer frames while the others keep 1080p, the owner turning it on takes everyone there, and the picture comes back when it is turned off", async ({ browser }) => {
  const room = await openRoom({}, TOOLS);
  const watched = (page: Page) => page.addInitScript(NETWORK, { relay: false, squeezed: false });
  const owner = await ownerPage(browser, room, false, (page) => page.addInitScript(CANVAS_CAPTURE, { width: 1920, height: 1080, busy: 400 }), TOOLS);
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia", TOOLS), watched);
  const caio = await guestPage(browser, await link(room, "guest", "1600000000000000006", "Caio", TOOLS), watched);
  const height = async (page: Page) => (await receiving(page)).height;
  const slow = (page: Page) => page.getByRole("switch", { name: /^Simular conexão lenta/ });
  await expect.poll(() => height(bia.page), { timeout: 20_000 }).toBe(1080);
  await expect.poll(() => height(caio.page), { timeout: 20_000 }).toBe(1080);

  await bia.page.getByRole("button", { name: /^Configurações/ }).click();
  await slow(bia.page).check();
  await expect.poll(() => height(bia.page), { timeout: 25_000 }).toBe(720);
  await expect.poll(async () => (await receiving(bia.page)).fps, { timeout: 10_000 }).toBeLessThan(20);
  expect(await height(caio.page)).toBe(1080);
  await slow(bia.page).uncheck();
  await expect.poll(() => height(bia.page), { timeout: 25_000 }).toBe(1080);

  await owner.page.mouse.move(640, 200);
  await owner.page.getByRole("button", { name: /^Configurações/ }).click();
  await expect(slow(owner.page)).toHaveAccessibleName("Simular conexão lenta Mostra o aviso na hora. Em uns 6 segundos, a imagem de quem assiste cai para 720p e, com movimento, perde quadros. Ao desligar, volta em uns 12 segundos.");
  await slow(owner.page).check();
  await expect.poll(async () => [await height(bia.page), await height(caio.page)], { timeout: 25_000 }).toEqual([720, 720]);
  await slow(owner.page).uncheck();
  await expect.poll(() => height(caio.page), { timeout: 25_000 }).toBe(1080);
  await Promise.all([owner.context.close(), bia.context.close(), caio.context.close()]);
});

test("the owner's browser writes what goes out to its console only where the service runs with its test tools", async ({ browser }) => {
  const written: Record<string, number> = { [BASE]: 0, [TOOLS]: 0 };
  const owners = await Promise.all([BASE, TOOLS].map(async (base) => {
    const owner = await ownerPage(browser, await openRoom({}, base), true, async (page) => page.on("console", () => (written[base]! += 1)), base);
    await share(owner.page);
    return owner;
  }));
  await expect.poll(() => written[TOOLS], { timeout: 10_000 }).toBeGreaterThan(1);
  expect(written[BASE]).toBe(0);
  await Promise.all(owners.map((owner) => owner.context.close()));
});

test("where the service runs with its test tools, Simular conexão lenta shows Conexão lenta in the top bar of whoever turns it on, a viewer before and while the owner shares, a phone, and the owner sharing nothing, with the preview hidden or shown, until it is turned off", async ({ browser }) => {
  const room = await openRoom({}, TOOLS);
  const owner = await ownerPage(browser, room, true, async () => {}, TOOLS);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia", TOOLS));
  const notice = bia.page.locator(".bar").getByRole("button", { name: "Conexão lenta" });
  const fake = bia.page.getByRole("switch", { name: /^Simular conexão lenta/ });
  await bia.page.locator("#app[data-view=room]").waitFor();
  await bia.page.getByRole("button", { name: /^Configurações/ }).click();
  await fake.check();
  await expect(notice).toBeVisible();
  await fake.uncheck();
  await expect(notice).toHaveCount(0);
  await bia.page.keyboard.press("Escape");

  const ownerNotice = owner.page.locator(".bar").getByRole("button", { name: "Conexão lenta" });
  const ownerFake = owner.page.getByRole("switch", { name: /^Simular conexão lenta/ });
  await owner.page.getByRole("button", { name: /^Configurações/ }).click();
  await ownerFake.check();
  await expect(ownerNotice).toBeVisible();
  await owner.page.keyboard.press("Escape");
  await share(owner.page);
  await expect(owner.page.getByRole("button", { name: "Mostrar prévia" })).toBeVisible();
  await expect(ownerNotice).toBeVisible();
  await ownerNotice.hover();
  await expect(owner.page.locator(".bar .tip").filter({ hasText: SLOW })).toHaveText(SLOW, { useInnerText: true });
  await owner.page.getByRole("button", { name: "Mostrar prévia" }).click();
  await expect(ownerNotice).toBeVisible();
  await owner.page.getByRole("button", { name: "Esconder prévia" }).click();
  await expect(ownerNotice).toBeVisible();
  await owner.page.getByRole("button", { name: /^Configurações/ }).click();
  await expect(owner.page.getByRole("button", { name: "Mostrar aviso de sala parada" })).toBeDisabled();
  await ownerFake.uncheck();
  await expect(ownerNotice).toHaveCount(0);
  await owner.page.keyboard.press("Escape");

  await expect.poll(async () => (await frames(bia.page)).frames, { timeout: 20_000 }).toBeGreaterThanOrEqual(30);
  await expect(notice).toHaveCount(0);
  await bia.page.getByRole("button", { name: /^Configurações/ }).click();
  await expect(fake).toHaveAccessibleName("Simular conexão lenta Mostra o aviso na hora. Em uns 6 segundos, a imagem que você recebe cai para 720p e, com movimento, perde quadros. Ao desligar, volta em uns 12 segundos.");
  await fake.check();
  await expect(bia.page.locator(".bar").getByRole("status").filter({ has: bia.page.getByRole("button", { name: "Conexão lenta" }) })).toBeVisible();
  await bia.page.keyboard.press("Escape");
  await expect(bia.page.getByRole("dialog", { name: "Configurações" })).toHaveCount(0);
  await bia.page.keyboard.press("Shift+Tab");
  await bia.page.keyboard.press("Shift+Tab");
  await expect(notice).toBeFocused();
  await expect(bia.page.locator(".bar .tip").filter({ hasText: SLOW })).toHaveText(SLOW, { useInnerText: true });
  await expect(bia.page.locator("#stage")).not.toContainText("lenta");
  await bia.page.getByRole("button", { name: /^Configurações/ }).click();
  await expect(fake).toBeChecked();
  await fake.uncheck();
  await expect(notice).toHaveCount(0);

  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const caio = await phone.newPage();
  await caio.goto(await link(room, "guest", "1600000000000000006", "Caio", TOOLS));
  await caio.locator("#stage.live").waitFor({ timeout: 30_000 });
  await caio.getByRole("button", { name: "Configurações" }).click();
  await caio.getByRole("switch", { name: /^Simular conexão lenta/ }).check();
  await caio.getByRole("button", { name: "Fechar" }).click();
  const mark = caio.locator(".bar").getByRole("button", { name: "Conexão lenta" });
  const tip = caio.locator(".bar .tip").filter({ hasText: SLOW });
  await expect(tip).toBeHidden();
  await mark.tap();
  await expect(tip).toHaveText(`Conexão lenta ${SLOW}`, { useInnerText: true });
  await caio.locator("#stage").tap();
  await expect(tip).toBeHidden();
  await Promise.all([owner.context.close(), bia.context.close(), phone.close()]);
});

test("while the owner shares with the preview hidden, a red band under the bar says who watches, with a white live dot that holds still under reduced motion, Keiko waves where he sat, no count line sits under the title, and Testes offers no look to pick", async ({ browser }) => {
  const room = await openRoom({}, TOOLS);
  const owner = await ownerPage(browser, room, true, async () => {}, TOOLS);
  const page = owner.page;
  const panel = page.locator("#stage-msg");
  const band = panel.getByText(/^Ao vivo/);
  const keiko = panel.locator("img");
  const [red, white] = ["rgb(217, 45, 32)", "rgb(255, 255, 255)"];

  await expect(panel.getByRole("heading")).toHaveText("A sala está pronta");
  await expect(keiko).toHaveAttribute("src", SITTING);
  await expect(band).toHaveCount(0);
  await page.getByRole("button", { name: /^Configurações/ }).click();
  const tests = page.getByRole("group", { name: "Testes" });
  await expect(tests).toBeVisible();
  await expect(tests.getByRole("radiogroup")).toHaveCount(2);
  for (const name of ["Formato do vídeo", "O que cai quando o computador não aguenta"]) await expect(tests.getByRole("radiogroup", { name })).toBeVisible();
  await expect(tests.getByRole("switch")).toHaveCount(1);
  await page.keyboard.press("Escape");

  await share(page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia", TOOLS));
  await expect(band).toHaveText("Ao vivo para 1 pessoa");
  await expect(band).toHaveCSS("background-color", red);
  await expect(band).toHaveCSS("color", white);
  await expect(panel.locator("p")).toHaveCount(0);
  await expect(keiko).toHaveAttribute("src", WAVING);
  await expect.poll(() => keiko.evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth)).toBe(318);
  await expect(page.locator(".bar").getByText("Ao vivo")).toHaveCount(0);
  await expect(panel.locator("video")).toHaveCount(0);
  const dot = band.locator(".dot");
  await expect(dot).toHaveCSS("background-color", white);
  await expect(dot).toHaveCSS("animation-duration", "2s");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(dot).toHaveCSS("animation-name", "none");
  await page.emulateMedia({ reducedMotion: "no-preference" });

  await page.getByRole("button", { name: "Mostrar prévia" }).click();
  await expect(page.locator("#stage")).toHaveClass(/live/);
  await expect(band).toHaveCount(0);
  await page.getByRole("button", { name: "Esconder prévia" }).click();
  await expect(band).toHaveText("Ao vivo para 1 pessoa");

  await presenting(page).click();
  await expect(panel.getByRole("heading")).toHaveText("Você parou de compartilhar");
  await expect(keiko).toHaveAttribute("src", SITTING);
  await expect(band).toHaveCount(0);
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("the room's gate screens say in a green label how many people share their screen in Keiko's rooms right now, refreshed every minute, hidden at none and never over the language select", async ({ browser }) => {
  const sharer = await openRoom();
  const owner = await ownerPage(browser, sharer);
  await share(owner.page);
  await expect(owner.page.locator("#sharing-now")).toHaveCount(0);
  await expect.poll(async () => Number(await (await fetch(`${BASE}/api/sharing`)).text()), { timeout: 30_000 }).toBeGreaterThanOrEqual(1);
  const sharing = Number(await (await fetch(`${BASE}/api/sharing`)).text());

  const room = await openRoom();
  const visitor = await guestPage(browser, `/${room}`);
  const label = visitor.page.locator("#sharing-now");
  await expect(visitor.page.getByLabel("Seu nome")).toBeVisible();
  await expect(label).toHaveText(sharing === 1 ? "1 pessoa compartilhando a tela agora" : `${sharing} pessoas compartilhando a tela agora`);
  await expect(label.locator(".dot")).toHaveCSS("background-color", "rgb(27, 127, 75)");
  await visitor.page.emulateMedia({ colorScheme: "dark" });
  await expect(label.locator(".dot")).toHaveCSS("background-color", "rgb(111, 214, 155)");
  await Promise.all([owner.context.close(), visitor.context.close()]);

  const counts = [3, 1, 0, 12];
  const page = await (await browser.newContext({ viewport: { width: 390, height: 844 }, colorScheme: "light" })).newPage();
  await page.clock.install();
  await page.route("**/api/sharing", (route) => route.fulfill({ json: counts[0] }));
  await page.goto(`${BASE}/${room}`);
  const shown = page.locator("#sharing-now");
  await expect(shown).toHaveText("3 pessoas compartilhando a tela agora");
  const apart = async () => {
    const [label, select] = [(await shown.boundingBox())!, (await page.getByRole("combobox", { name: /^(Idioma|Language)$/ }).boundingBox())!];
    const beside = label.x + label.width <= select.x;
    const below = label.y >= select.y + select.height;
    return { left: label.x, top: label.y < 100, beside, below, clear: beside || below };
  };
  expect(await apart()).toEqual({ left: 16, top: true, beside: false, below: true, clear: true });
  await page.getByLabel("Seu nome").fill("Lia");
  for (const [count, said] of [[1, "1 pessoa compartilhando a tela agora"], [0, ""], [12, "12 pessoas compartilhando a tela agora"]] as const) {
    counts.shift();
    await page.clock.fastForward("01:00");
    await expect(shown).toHaveText(said);
    if (!count) await expect(shown).toBeHidden();
  }
  await expect(page.getByLabel("Seu nome")).toBeFocused();
  await expect(page.getByLabel("Seu nome")).toHaveValue("Lia");
  await page.getByRole("combobox", { name: "Idioma" }).selectOption("en-us");
  await expect(shown).toHaveText("12 people sharing their screen now");
  await page.setViewportSize({ width: 1440, height: 900 });
  expect(await apart()).toEqual({ left: 16, top: true, beside: true, below: false, clear: true });
  await page.context().close();
});

test("the sharer is told when the network held every viewer back and the quality went down", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, true, (page) => page.addInitScript(NETWORK, { relay: false, squeezed: true }));
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect(owner.page.locator("#notice")).toHaveText("Parece que a sua conexão está um pouco lenta, então vou baixar a qualidade da transmissão até ela melhorar.", { timeout: 40_000 });
  await expect(bia.page.locator("#notice")).not.toHaveText("Parece que a sua conexão está um pouco lenta, então vou baixar a qualidade da transmissão até ela melhorar.");
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("the room ends at its expiry", async ({ browser }) => {
  const room = await openRoom({ expires_at: now() + 15 });
  const owner = await ownerPage(browser, room);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "room");
  await expect(bia.page.getByRole("heading", { name: "A sala acabou" })).toBeVisible({ timeout: 30_000 });
  await expect(owner.page.getByRole("heading", { name: "Sala encerrada" })).toBeVisible();
  await expect.poll(() => recorder.of(room, "room.ended").map((report) => report.body.reason), { timeout: 10_000 }).toEqual(["expired"]);
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("the card around the room names its server alone beside the server's picture, as the top bar does", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  const visitor = await guestPage(browser, `/${room}`);
  await expect(visitor.page.locator(".card-meta")).toHaveText("Toca do Keiko");
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "room");

  await owner.page.getByRole("button", { name: "Encerrar sala" }).click();
  await owner.page.getByRole("alertdialog").getByRole("button", { name: "Encerrar sala" }).click();
  await expect(bia.page.getByRole("heading", { name: "Ana encerrou a sala" })).toBeVisible();
  await expect(bia.page.locator(".card-meta")).toHaveText("Toca do Keiko");
  await expect(bia.page.locator(".card-meta img")).toBeVisible();
  await Promise.all([owner.context.close(), visitor.context.close(), bia.context.close()]);
});

test("a computer on a plain http address is told to open the secure one, and a phone keeps its own message", async ({ browser, playwright }) => {
  const room = await openRoom();
  const plain = await playwright.chromium.launch({ args: ["--host-resolver-rules=MAP salas.lan 127.0.0.1"] });
  const computer = await plain.newPage({ viewport: { width: 1280, height: 800 } });
  await computer.goto((await link(room, "owner")).replace("127.0.0.1", "salas.lan"));
  await computer.locator("#app[data-view=room]").waitFor();
  expect(await computer.evaluate(() => window.isSecureContext)).toBe(false);
  await expect(computer.locator("#share-why")).toHaveText("Para compartilhar, abra a sala pelo endereço seguro, que começa com https.");
  await expect(computer.locator('[data-key="share-cta"]')).toBeDisabled();
  await plain.close();

  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: PHONE });
  const owner = await phone.newPage();
  await owner.goto(await link(room, "owner"));
  await owner.locator("#app[data-view=room]").waitFor();
  await expect(owner.locator("#share-why")).toHaveText("Este navegador não compartilha a tela. Abra o link no computador, no Chrome, Edge, Firefox ou Safari.");
  await phone.close();
});

test("Chrome's own fake capture reaches a guest", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, false);
  await share(owner.page);
  const guest = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect.poll(async () => (await frames(guest.page)).frames, { timeout: 20_000 }).toBeGreaterThanOrEqual(30);
  await Promise.all([owner.context.close(), guest.context.close()]);
});

test("the owner picks what to share, and only the owner is told the call's sound goes along with the entire screen, until it is fixed", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, false, async (page) => {
    await page.addInitScript(PLATFORM, WINDOWS_11);
    await page.addInitScript(NETWORK, { relay: false, squeezed: false });
    await page.addInitScript(ASKED);
  });
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "room");
  const chooser = owner.page.getByRole("dialog", { name: "O que você vai compartilhar?" });
  const warning = owner.page.locator("#warning .warn");
  const pick = async (switching: boolean, choice: string) => {
    await owner.page.getByRole("button", { name: switching ? "Trocar tela" : "Compartilhar tela" }).first().click();
    await chooser.getByRole("button", { name: choice }).click();
  };

  await owner.page.locator('[data-key="share-cta"]').click();
  await expect(chooser.locator(".pk-n")).toHaveText(["Jogo ou aplicativo", "Aba do navegador", "Tela inteira"]);
  await expect(chooser.locator(".pk-d")).toHaveText(["Compartilhe um jogo ou aplicativo específico, incluindo seu áudio.", "Compartilhe uma aba específica do navegador, incluindo seu áudio.", "Compartilhe tudo o que aparece na sua tela.Desative o áudio para não transmitir as vozes da call do Discord."]);
  await expect(chooser.getByRole("button", { name: "Jogo ou aplicativo" })).toBeFocused();
  await owner.page.keyboard.press("ArrowDown");
  await expect(chooser.getByRole("button", { name: "Aba do navegador" })).toBeFocused();
  await owner.page.keyboard.press("Escape");
  await expect(chooser).toHaveCount(0);
  expect(await asked(owner.page)).toEqual([]);

  await pick(false, "Tela inteira");
  await presenting(owner.page).waitFor();
  expect((await asked(owner.page)).at(-1)).toMatchObject({ video: { displaySurface: "monitor" }, audio: { restrictOwnAudio: true }, systemAudio: "include", selfBrowserSurface: "exclude" });
  await expect(warning).toContainText("O som da call do Discord está indo junto para a sala.");
  await expect(warning.getByRole("button")).toHaveText(["Trocar para a janela do jogo", "Usar o som de uma aba", "Tirar o som", ""]);
  await expect.poll(async () => (await sending(owner.page)).audio, { timeout: 20_000 }).not.toBeNull();
  await expect.poll(() => bia.page.evaluate(() => ((document.querySelector("#screen") as HTMLVideoElement).srcObject as MediaStream | null)?.getAudioTracks().length ?? 0)).toBe(1);
  await expect(bia.page.locator("#warning .warn")).toHaveCount(0);

  const screen = await sending(owner.page);
  await warning.getByRole("button", { name: "Usar o som de uma aba" }).click();
  await expect(warning).toHaveCount(0);
  await expect(owner.page.locator("#notice")).toHaveText("O som está vindo da aba agora!");
  expect((await asked(owner.page)).at(-1)).toMatchObject({ video: { displaySurface: "browser" }, monitorTypeSurfaces: "exclude" });
  const tab = await sending(owner.page);
  expect(tab.video).toBe(screen.video);
  expect(tab.audio).not.toBeNull();
  expect(tab.audio).not.toBe(screen.audio);

  await pick(true, "Tela inteira");
  await expect(warning).toBeVisible();
  const before = await frames(bia.page);
  const whole = await sending(owner.page);
  await warning.getByRole("button", { name: "Tirar o som" }).click();
  await expect(warning).toHaveCount(0);
  await expect(owner.page.locator("#notice")).toHaveText("Transmitindo sem áudio agora!");
  expect(await sending(owner.page)).toEqual({ video: whole.video, audio: null });
  await expect.poll(async () => (await frames(bia.page)).frames).toBeGreaterThan(before.frames + 30);
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "room");

  await pick(true, "Tela inteira");
  await warning.getByRole("button", { name: "Trocar para a janela do jogo" }).click();
  await expect(warning).toHaveCount(0);
  expect((await asked(owner.page)).at(-1)).toMatchObject({ video: { displaySurface: "window" }, windowAudio: "window" });
  await expect.poll(async () => (await sending(owner.page)).audio).not.toBeNull();

  await pick(true, "Tela inteira");
  await warning.getByRole("button", { name: "Fechar" }).click();
  await expect(warning).toHaveCount(0);
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("where the system cannot send one app's sound, the chooser says so and a window goes without sound, told in the same words", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, false, async (page) => {
    await page.addInitScript(PLATFORM, WINDOWS_10);
    await page.addInitScript(ASKED);
  });
  const none = "Seu sistema não manda o som de uma janela só. Para ter som, use Aba do navegador.";
  const game = owner.page.getByRole("dialog", { name: "O que você vai compartilhar?" }).getByRole("button", { name: "Jogo ou aplicativo" });
  const warning = owner.page.locator("#warning .warn");

  await owner.page.locator('[data-key="share-cta"]').click();
  await expect(game).toHaveAccessibleDescription(none);
  await game.click();
  await presenting(owner.page).waitFor();
  expect((await asked(owner.page)).at(-1)).toMatchObject({ video: { displaySurface: "window" }, windowAudio: "exclude" });
  expect(await owner.page.evaluate(() => (window as unknown as { captured: MediaStream }).captured.getAudioTracks().length)).toBe(0);
  await expect(warning).toHaveText(none);
  await warning.getByRole("button", { name: "Fechar" }).focus();
  await owner.page.keyboard.press("Escape");
  await expect(warning).toHaveCount(0);
  await owner.context.close();
});

test("a viewer turns the screen's sound past 100 percent, and the browser keeps the volume for next time", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, false, (page) => page.addInitScript(PLATFORM, WINDOWS_11));
  await share(owner.page, "Aba do navegador");
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  const volume = bia.page.getByRole("slider", { name: "Volume da tela" });
  const turnOn = bia.page.locator('[data-key="sound-chip"]');

  await turnOn.click();
  await expect(volume).toHaveValue("100");
  await volume.fill("250");
  await expect(bia.page.locator(".vol-n")).toHaveText("250%");
  await expect.poll(() => level(bia.page)).toBe(2.5);
  expect(await bia.page.locator("#screen").evaluate((video: HTMLVideoElement) => video.muted)).toBe(true);

  await volume.fill("0");
  await expect.poll(() => level(bia.page)).toBe(0);
  await bia.page.getByRole("button", { name: "Ligar o som" }).click();
  await expect(volume).toHaveValue("250");
  await expect(bia.page.getByRole("button", { name: "Desligar o som" })).toBeVisible();

  await bia.page.reload();
  await expect(volume).toHaveValue("0");
  await turnOn.click();
  await expect(volume).toHaveValue("250");
  await expect.poll(() => level(bia.page)).toBe(2.5);
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("a shared tab's sound reaches the viewer as stereo music at 128 kb/s, with no voice processing, and plays at 48 kHz", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, false, (page) => page.addInitScript(NETWORK, { relay: false, squeezed: false }));
  await share(owner.page, "Aba do navegador");
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"), (page) => page.addInitScript(NETWORK, { relay: false, squeezed: false }));
  await expect.poll(async () => (await sound(owner.page)).target, { timeout: 20_000 }).toBe(128_000);

  const sent = await sound(owner.page);
  expect(sent.fmtp).toContain("stereo=1");
  expect(sent.fmtp).toContain("maxaveragebitrate=128000");
  expect(sent.fmtp).toContain("usedtx=0");
  expect(sent.settings).toMatchObject({ echoCancellation: false, noiseSuppression: false, autoGainControl: false });
  expect(sent.hint).toBe("music");
  const heard = await sound(bia.page);
  expect(heard.local).toContain("stereo=1");
  await bia.page.locator('[data-key="sound-chip"]').click();
  expect(await bia.page.evaluate(() => (window as unknown as { contexts: unknown[] }).contexts)).toContainEqual({ sampleRate: 48_000 });
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("when Keiko's picture cannot load, the card shows neither the picture's text nor his paws", async ({ browser }) => {
  const room = await openRoom();
  const visitor = await guestPage(browser, `${BASE}/${room}`, (page) => page.route("**/assets/keiko-sentado.png", (route) => route.abort()));

  await expect(visitor.page.locator("#join-name")).toBeVisible();
  await expect(visitor.page.getByText("Keiko, o corgi de óculos, espiando")).toHaveCount(0);
  await expect(visitor.page.locator(".paw")).toHaveCount(0);
  await expect(visitor.page.locator(".card")).toBeVisible();
  await visitor.context.close();
});

test("an owner who stops and shares again reaches the viewers who stayed", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect.poll(async () => isRed((await frames(bia.page)).pixel), { timeout: 20_000 }).toBe(true);

  await presenting(owner.page).click();
  await expect(bia.page.locator("#stage-msg h2")).toHaveText("Ana parou de compartilhar");
  await share(owner.page);
  await expect(bia.page.locator("#stage")).toHaveClass(/live/, { timeout: 15_000 });
  await expect.poll(async () => isBlue((await frames(bia.page)).pixel), { timeout: 15_000 }).toBe(true);
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("starting to share and stopping each play their own sound, once, for the owner and for a viewer, switching the screen plays none, and Avisos com som off keeps them quiet", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await bia.page.getByRole("button", { name: /^Configurações/ }).click();
  await share(owner.page);
  await expect.poll(() => heard(owner.page)).toEqual(notes("shared"));
  await expect.poll(() => heard(bia.page), { timeout: 20_000 }).toEqual(notes("shared"));

  await owner.page.getByRole("button", { name: "Trocar tela" }).first().click();
  await owner.page.getByRole("dialog", { name: "O que você vai compartilhar?" }).getByRole("button", { name: "Tela inteira" }).click();
  await expect.poll(async () => isBlue((await frames(bia.page)).pixel), { timeout: 15_000 }).toBe(true);
  expect([await heard(owner.page), await heard(bia.page)]).toEqual([notes("shared"), notes("shared")]);

  await presenting(owner.page).click();
  await expect.poll(() => heard(owner.page)).toEqual(notes("shared", "unshared"));
  await expect.poll(() => heard(bia.page)).toEqual(notes("shared", "unshared"));

  await bia.page.getByRole("switch", { name: /^Avisos com som/ }).uncheck();
  await share(owner.page);
  await expect(bia.page.locator("#stage")).toHaveClass(/live/, { timeout: 15_000 });
  await expect.poll(() => heard(owner.page)).toEqual(notes("shared", "unshared", "shared"));
  expect(await heard(bia.page)).toEqual(notes("shared", "unshared"));
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("a sharer who leaves the room is heard once by a viewer, as the end of the share, even with arrivals and departures on", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"), (page) => page.addInitScript(() => localStorage.setItem("keiko-rooms-sounds", '{"people":true}')));
  await expect(bia.page.locator("#stage")).toHaveClass(/live/, { timeout: 20_000 });
  await bia.page.getByRole("button", { name: /^Configurações/ }).click();
  await owner.context.close();
  await expect(bia.page.locator("#stage-msg h2")).toHaveText("Ana parou de compartilhar");
  await bia.page.waitForTimeout(1500);
  expect(await heard(bia.page)).toEqual(notes("unshared"));
  await bia.context.close();
});

test("the owner hears the start of a share only when the browser keeps the page's sounds out of it, and the end always, since nothing is captured by then", async ({ browser }) => {
  for (const [keptOut, start] of [[true, notes("shared")], [false, []]] as Array<[boolean, number[]]>) {
    const owner = await ownerPage(browser, await openRoom(), false, (page) => page.addInitScript(OWN_SOUND, keptOut));
    await share(owner.page);
    await owner.page.waitForTimeout(500);
    expect(await heard(owner.page)).toEqual(start);
    await presenting(owner.page).click();
    await expect.poll(() => heard(owner.page)).toEqual([...start, ...notes("unshared")]);
    await owner.context.close();
  }
});

test("a viewer whose connection drops is brought back however many tries it takes, and is offered Entrar de novo once the tries run out", async ({ browser }) => {
  const room = await openRoom();
  const wire = new Wire();
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"), async (page) => {
    await page.clock.install();
    await wire.cut(page);
  });
  const tried = async (times: number) => {
    const before = wire.dialled;
    await expect.poll(async () => bia.page.clock.runFor(1000).then(() => wire.dialled - before), { intervals: [50] }).toBe(times);
  };
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "room");

  wire.up = false;
  await wire.drop();
  await expect(bia.page.getByText("Tentando voltar à sala...")).toBeVisible();
  await tried(3);
  wire.up = true;
  await tried(1);
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "room");

  wire.up = false;
  await wire.drop();
  await tried(6);
  await expect(bia.page.getByRole("button", { name: "Entrar de novo" })).toBeVisible();
  wire.up = true;
  await bia.page.getByRole("button", { name: "Entrar de novo" }).click();
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "room");
  await bia.context.close();
});

test("the owner's second tab takes the room over: the first stops capturing, and the room no longer says it is shared", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, false, (page) => page.addInitScript(ASKED));
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect.poll(async () => (await frames(bia.page)).frames, { timeout: 20_000 }).toBeGreaterThan(5);

  const second = await owner.context.newPage();
  await second.goto(await link(room, "owner"));
  await expect(second.locator("#app")).toHaveAttribute("data-view", "room");
  await expect(owner.page.locator("#app")).toHaveAttribute("data-view", "replaced");
  await expect.poll(() => owner.page.evaluate(() => (window as unknown as { captured: MediaStream }).captured.getTracks().some((track) => track.readyState === "live"))).toBe(false);
  await expect(owner.page).toHaveTitle("Noite de jogo");
  await expect(bia.page.locator("#stage-msg h2")).toHaveText("Ana parou de compartilhar");
  await expect.poll(async () => (await fetch(`${BASE}/api/sharing`)).json()).toBe(0);
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("a connection that stopped answering without closing, as after the computer slept, is noticed and the viewer comes back on its own", async ({ browser }) => {
  const room = await openRoom();
  const wire = new Wire();
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"), async (page) => {
    await page.clock.install();
    await wire.cut(page);
  });
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "room");
  for (let half = 0; half < 3; half++) {
    await bia.page.clock.runFor(30_000);
    await bia.page.waitForTimeout(200);
  }
  expect(wire.dialled).toBe(1);

  wire.freeze();
  for (let half = 0; half < 3; half++) {
    await bia.page.clock.runFor(30_000);
    await bia.page.waitForTimeout(200);
  }
  await expect.poll(() => wire.dialled).toBe(2);
  await expect(bia.page.locator("#app")).toHaveAttribute("data-view", "room");
  await bia.context.close();
});

test("a screen picked after the room ended is let go at once", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, false, (page) => page.addInitScript(PICKER));
  await owner.page.locator('[data-key="share-cta"]').click();
  await owner.page.getByRole("button", { name: "Tela inteira" }).click();
  await expect.poll(() => owner.page.evaluate(() => (window as any).picker.open)).toBe(true);
  await admin({ op: "end", room });
  await expect(owner.page.getByRole("heading", { name: "Sala encerrada" })).toBeVisible();
  await owner.page.evaluate(() => (window as any).picker.choose());
  await expect.poll(() => owner.page.evaluate(() => (window as any).picker.stream?.getTracks().map((track: MediaStreamTrack) => track.readyState))).toEqual(["ended", "ended"]);
  await expect(owner.page.locator("#notice")).not.toHaveClass(/on/);
  await owner.context.close();
});

test("a visitor whose first request failed comes in with Entrar de novo", async ({ browser }) => {
  const room = await openRoom();
  let down = true;
  const visitor = await guestPage(browser, `/${room}`, (page) => page.route(`**/api/rooms/${room}`, (route) => (down ? route.fulfill({ status: 500, json: { error: "down" } }) : route.fallback())));
  const again = visitor.page.getByRole("button", { name: "Come in again" });
  await expect(again).toBeVisible();
  down = false;
  await again.click();
  await expect(visitor.page.getByLabel("Seu nome")).toBeVisible();
  await visitor.context.close();
});

test("an owner whose connection was down when the room expired is told so, and the screen stops being captured", async ({ browser }) => {
  const room = await openRoom();
  const wire = new Wire();
  const owner = await ownerPage(browser, room, false, async (page) => {
    await page.addInitScript(ASKED);
    await wire.cut(page);
  });
  await share(owner.page);
  wire.up = false;
  await wire.drop();
  await admin({ op: "update", room, expires_at: now() + 2 });
  await expect.poll(async () => (await (await fetch(`${BASE}/api/rooms/${room}`)).json()).over, { timeout: 20_000 }).toBe("expired");
  wire.up = true;
  await expect(owner.page.getByRole("heading", { name: "Sala encerrada" })).toBeVisible({ timeout: 20_000 });
  await expect(owner.page.getByText("A sala expirou e fechou automaticamente.")).toBeVisible();
  expect(await owner.page.evaluate(() => (window as unknown as { captured: MediaStream }).captured.getTracks().map((track) => track.readyState))).not.toContain("live");
  await owner.context.close();
});

test("settings that were on their way when the connection dropped do not block the next Salvar", async ({ browser }) => {
  const room = await openRoom();
  const wire = new Wire();
  const owner = await ownerPage(browser, room, true, (page) => wire.cut(page));
  wire.freeze();
  await owner.page.locator(".qb").click();
  await owner.page.getByRole("menuitemradio", { name: "720p a 60 fps" }).click();
  await owner.page.keyboard.press("s");
  await owner.page.getByLabel("Assunto").fill("Raide");
  await owner.page.getByRole("button", { name: "Salvar" }).click();
  await wire.drop();
  await expect(owner.page.locator("#app")).toHaveAttribute("data-view", "room", { timeout: 15_000 });
  await expect(owner.page.locator(".chip .res")).toHaveText("1080p");
  await expect(owner.page.getByLabel("Assunto")).toHaveValue("Raide");
  await owner.page.getByRole("button", { name: "Salvar" }).click();
  await expect(owner.page.locator("#save-why")).toHaveText("Salvo");
  await owner.context.close();
});

test("what Discord changes while the owner has the settings open is not undone by the owner's Salvar", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await owner.page.keyboard.press("s");
  await admin({ op: "update", room, subject: "Raide de hoje", seats: 5 });
  await expect(owner.page.getByLabel("Assunto")).toHaveValue("Raide de hoje");
  await expect(owner.page.getByRole("button", { name: "Salvar" })).toBeDisabled();
  await owner.page.getByLabel("Assunto").fill("Raide de amanhã");
  await owner.page.getByRole("button", { name: "Salvar" }).click();
  await expect(owner.page.locator("#save-why")).toHaveText("Salvo");
  expect(await (await admin({ op: "get", room })).json()).toMatchObject({ subject: "Raide de amanhã", seats: 5 });
  await owner.context.close();
});

test("a change from Discord does not take the field from an owner who is typing in the settings", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await owner.page.keyboard.press("s");
  await owner.page.getByRole("tab", { name: "Permissão" }).click();
  await owner.page.locator('[data-key="pw-add"]').click();
  const password = owner.page.locator("#cfg-password");
  await password.pressSequentially("pica");
  await password.press("ArrowLeft");
  await admin({ op: "update", room, seats: 5 });
  await expect(owner.page.locator('#cfg input[name="seats"]:checked')).toHaveValue("5");
  await owner.page.keyboard.type("poc");
  await expect(password).toHaveValue("picpoca");
  await expect(password).toBeFocused();
  await owner.context.close();
});

test("in English the screen is announced in English and the password suggested is made of English words", async ({ browser }) => {
  const room = await openRoom({ lc: "en-us" });
  const owner = await ownerPage(browser, room);
  await expect(owner.page.getByRole("main", { name: "Shared screen" })).toBeVisible();
  await owner.page.keyboard.press("s");
  await owner.page.getByRole("tab", { name: "Access" }).click();
  await owner.page.locator('[data-key="pw-add"]').click();
  await expect(owner.page.locator("#cfg-password")).toHaveValue(/^(bone|ball|treat|popcorn|paw|snout|biscuit|bark)\d\d$/);
  await owner.context.close();
});

test("the question before ending the room and the shortcuts take the keyboard, keep it inside and give it back", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  const opener = owner.page.locator('.bar [data-act="panel"][data-arg="end"]');
  await opener.focus();
  await owner.page.keyboard.press("Enter");
  const question = owner.page.getByRole("alertdialog");
  await expect(question.getByRole("button", { name: "Cancelar" })).toBeFocused();
  await owner.page.keyboard.press("Tab");
  await expect(question.getByRole("button", { name: "Encerrar sala" })).toBeFocused();
  await owner.page.keyboard.press("Tab");
  expect(await owner.page.evaluate(() => Boolean(document.activeElement?.closest("#stage, #bar, #docks, #sheet")))).toBe(false);
  await owner.page.keyboard.press("Escape");
  await expect(opener).toBeFocused();

  await owner.page.keyboard.press("?");
  await expect(owner.page.getByRole("dialog", { name: "Atalhos do teclado" }).getByRole("button", { name: "Fechar" })).toBeFocused();
  await owner.context.close();
});

test("a viewer who left before the owner could connect leaves nothing behind", async ({ browser }) => {
  const room = await openRoom();
  const wire = new Wire();
  wire.held = ["ice"];
  const owner = await ownerPage(browser, room, true, async (page) => {
    await page.addInitScript(NETWORK, { relay: false, squeezed: false });
    await wire.cut(page);
  });
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect(owner.page.locator(".cb.people .cl")).toHaveText("2 na sala");
  await bia.context.close();
  await expect(owner.page.locator(".cb.people .cl")).toHaveText("1 na sala");
  wire.release();
  await owner.page.keyboard.press("c");
  await owner.page.locator("#say-text").fill("oi");
  await owner.page.keyboard.press("Enter");
  await expect(owner.page.locator("#feed")).toContainText("oi");
  expect(await owner.page.evaluate(() => (window as any).peers.filter((peer: RTCPeerConnection) => peer.connectionState !== "closed").length)).toBe(0);
  await owner.context.close();
});

test("a viewer whose picture drops more than once is reconnected each time, and Tentar de novo is only for when that does not work", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"), (page) => page.addInitScript(NETWORK, { relay: false, squeezed: false }));
  const stage = bia.page.locator("#stage");
  const turns = async (state: RTCPeerConnectionState) =>
    bia.page.evaluate((now) => {
      const peer = (window as unknown as { peers: RTCPeerConnection[] }).peers.at(-1)!;
      Object.defineProperty(peer, "connectionState", { get: () => now, configurable: true });
      peer.dispatchEvent(new Event("connectionstatechange"));
    }, state);
  await expect(stage).toHaveClass(/live/, { timeout: 15_000 });
  for (let drop = 0; drop < 3; drop++) {
    await turns("failed");
    await expect(stage).toHaveClass(/live/);
    await turns("connected");
  }
  await turns("failed");
  await turns("failed");
  await expect(bia.page.getByRole("button", { name: "Tentar de novo" })).toBeVisible();
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("a source that closes while it is being handed to the viewers is not announced as shared", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, true, (page) =>
    page.addInitScript(() => {
      const native = navigator.mediaDevices.getDisplayMedia;
      navigator.mediaDevices.getDisplayMedia = async (options) => {
        const stream = await native.call(navigator.mediaDevices, options);
        const [video] = stream.getVideoTracks();
        setTimeout(() => {
          video!.stop();
          video!.dispatchEvent(new Event("ended"));
        });
        return stream;
      };
    }),
  );
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect(bia.page.locator("#stage-msg h2")).toBeVisible();
  await owner.page.locator('[data-key="share-cta"]').click();
  await owner.page.getByRole("button", { name: "Tela inteira" }).click();
  await expect(owner.page.locator("#notice")).toHaveText("Não consegui abrir a escolha de tela. Tente de novo.");
  await expect(presenting(owner.page)).toHaveCount(0);
  expect(await (await admin({ op: "get", room })).json()).toMatchObject({ sharing: false });
  await Promise.all([owner.context.close(), bia.context.close()]);
});
