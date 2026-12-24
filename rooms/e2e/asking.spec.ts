import { expect, test, type Page } from "@playwright/test";
import { BASE, SCREENS, Wire, admin, frames, guestPage, heard, knock, link, notes, openRoom, ownerPage, screens, share, visitors } from "./helpers";

const BIA = "1500000000000000005";
const view = (page: Page, name: string) => expect(page.locator("#app")).toHaveAttribute("data-view", name);
const people = (page: Page, count: number) => expect(page.getByRole("button", { name: `Mostrar quem está na sala (${count})` })).toBeVisible();
const answer = (owner: Page, name: string) => owner.getByRole("dialog", { name: "Pessoas" }).getByRole("button", { name }).click();

test("a person the owner removed does not come back with the Discord button: the page shows who they are, they ask, and the owner decides", async ({ browser }) => {
  const room = await openRoom({ password: "pipoca" });
  const owner = await ownerPage(browser, room);
  const url = await link(room, "guest", BIA, "Bia");
  const bia = await guestPage(browser, url);
  await view(bia.page, "room");
  await owner.page.keyboard.press("p");
  await owner.page.getByRole("button", { name: "Tirar Bia da sala" }).click();
  await view(bia.page, "removed");

  const discord = await bia.context.newPage();
  await discord.goto(url);
  await view(discord, "join");
  for (const page of [bia.page, discord]) {
    if (page === bia.page) await page.getByRole("button", { name: "Pedir de novo" }).click();
    await expect(page.locator(".me")).toHaveText("BBia");
    await expect(page.getByRole("button", { name: "Usar outro nome" })).toHaveCount(0);
    await expect(page.locator("#join-name, #join-password")).toHaveCount(0);
  }
  await people(owner.page, 1);
  await discord.getByRole("button", { name: "Pedir para entrar" }).click();
  await view(discord, "waiting");
  await answer(owner.page, "Aprovar Bia");
  await view(discord, "room");
  await people(owner.page, 2);
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("after three noes the page says the visitor cannot ask again in this room and takes the ask button away, in both languages and after a reload", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await owner.page.keyboard.press("p");
  const { page, context } = await knock(browser, room, "Zé");
  for (let turn = 0; turn < 2; turn += 1) {
    await answer(owner.page, "Recusar Zé");
    await view(page, "denied");
    await page.getByRole("button", { name: "Pedir de novo" }).click();
    await page.getByRole("button", { name: "Entrar como visitante" }).click();
    await view(page, "waiting");
  }
  await answer(owner.page, "Recusar Zé");
  await view(page, "limit");
  await page.reload();
  await view(page, "limit");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Você já pediu 3 vezes para entrar");
  await expect(page.locator(".card")).toContainText("Não dá mais para pedir nesta sala. Se achar que foi engano, fale com Ana no Discord.");
  await expect(page.locator(".card").getByRole("button")).toHaveCount(0);
  await page.locator('[data-change="lang"]').selectOption("en-us");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("You've already asked 3 times to come in");
  await expect(page.locator(".card")).toContainText("You can't ask again in this room. If you think it was a mistake, talk to Ana on Discord.");
  await Promise.all([owner.context.close(), context.close()]);
});

test("asking and leaving the waiting room uses a try, and the third one ends on the limit too", async ({ browser }) => {
  const room = await openRoom();
  const { page, context } = await knock(browser, room, "Zé");
  for (let turn = 0; turn < 2; turn += 1) {
    await page.getByRole("button", { name: "Sair da sala de espera" }).click();
    await view(page, "join");
    await page.getByRole("button", { name: "Entrar como visitante" }).click();
    await view(page, "waiting");
  }
  await page.getByRole("button", { name: "Sair da sala de espera" }).click();
  await view(page, "limit");
  await context.close();
});

test("an approved visitor comes straight back after a reload, in a new tab, after leaving and after the connection drops, always as one person", async ({ browser }) => {
  const room = await openRoom({ password: "pipoca" });
  const owner = await ownerPage(browser, room);
  await share(owner.page);
  await owner.page.keyboard.press("p");
  const wire = new Wire();
  const bia = await guestPage(browser, `/${room}`, async (page) => {
    await wire.cut(page);
    await page.addInitScript(SCREENS);
  });
  await bia.page.getByLabel("Seu nome").fill("Bia");
  await bia.page.getByLabel("Senha da sala").fill("pipoca");
  await bia.page.getByRole("button", { name: "Entrar como visitante" }).click();
  await answer(owner.page, "Aprovar Bia");
  await view(bia.page, "room");
  await admin({ op: "update", room, access: "invite" });

  await bia.page.reload();
  await view(bia.page, "room");
  await expect.poll(async () => (await screens(bia.page)).map(([shown]) => shown)).toEqual(["loading", "room"]);
  await expect.poll(async () => (await frames(bia.page)).frames, { timeout: 15_000 }).toBeGreaterThan(5);
  await people(owner.page, 2);

  await wire.drop();
  await view(bia.page, "lost");
  await view(bia.page, "room");
  await people(owner.page, 2);

  await bia.page.getByRole("button", { name: "Sair da sala" }).click();
  await people(owner.page, 1);
  await bia.page.getByRole("button", { name: "Entrar de novo" }).click();
  await view(bia.page, "room");

  const tab = await bia.context.newPage();
  await tab.goto(`/${room}`);
  await view(tab, "room");
  await view(bia.page, "replaced");
  await expect(bia.page.getByRole("heading", { level: 1 })).toHaveText("A sala abriu em outra aba ou aparelho");
  await people(owner.page, 2);
  await bia.page.getByRole("button", { name: "Usar esta aba" }).click();
  await view(bia.page, "room");
  await view(tab, "replaced");
  await people(owner.page, 2);
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("a personal link holds one device at a time: the last one that opens it stays, and the first can take the room back", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await share(owner.page);
  const personal = await link(room, "guest", BIA, "Bia");
  const computer = await guestPage(browser, personal);
  await view(computer.page, "room");
  const phone = await guestPage(browser, personal);
  await view(phone.page, "room");
  await view(computer.page, "replaced");
  await expect(computer.page.getByRole("heading", { level: 1 })).toHaveText("A sala abriu em outra aba ou aparelho");
  await people(owner.page, 2);

  await computer.page.getByRole("button", { name: "Usar esta aba" }).click();
  await view(computer.page, "room");
  await view(phone.page, "replaced");
  await expect.poll(async () => (await frames(computer.page)).frames, { timeout: 15_000 }).toBeGreaterThan(5);
  await people(owner.page, 2);
  await Promise.all([owner.context.close(), computer.context.close(), phone.context.close()]);
});

test("a visitor whose connection drops while waiting keeps the place in the line, and the owner hears one knock", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room);
  await owner.page.mouse.click(5, 5);
  const wire = new Wire();
  const bia = await guestPage(browser, `/${room}`, (page) => wire.cut(page));
  await bia.page.getByLabel("Seu nome").fill("Bia");
  await bia.page.getByRole("button", { name: "Entrar como visitante" }).click();
  await view(bia.page, "waiting");
  await expect(owner.page.getByRole("button", { name: "1 esperando" })).toBeVisible();
  await wire.drop();
  await view(bia.page, "lost");
  await view(bia.page, "waiting");
  await bia.page.reload();
  await view(bia.page, "waiting");
  await owner.page.keyboard.press("p");
  await expect(owner.page.locator(".wr")).toHaveCount(1);
  expect(await heard(owner.page)).toEqual(notes("knock"));
  await answer(owner.page, "Aprovar Bia");
  await view(bia.page, "room");
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("from 20 people waiting the owner searches the line by name, with no care for case or accents, and the field stays until it is cleared", async ({ browser }) => {
  const names = ["João Pedro", "Marina", "JOAO Vitor", "Théo", ...Array.from({ length: 15 }, (_, at) => `Visita ${at + 1}`)];
  const room = await openRoom({ seats: null, plan: "premium", limits: { viewers: null, quality: "1440p30", hours: null } });
  const owner = await ownerPage(browser, room);
  const { page } = owner;
  const field = page.getByRole("searchbox", { name: "Buscar por nome" });
  const rows = page.locator(".wr .mb-n");
  const line = await visitors(room, names);
  await page.keyboard.press("p");
  await expect(rows).toHaveCount(19);
  await expect(field).toHaveCount(0);

  const last = await visitors(room, ["Lia"]);
  await expect(rows).toHaveCount(20);
  await field.fill("joao");
  await expect(rows).toHaveText(["João Pedro", "JOAO Vitor"]);
  await expect(page.locator(".ps-n")).toHaveText("20");
  await field.fill("theo");
  await expect(rows).toHaveText(["Théo"]);

  await field.fill("Beto");
  await expect(rows).toHaveCount(0);
  await expect(page.getByText('Não achei ninguém com "Beto" na sala de espera.')).toBeVisible();
  await page.getByRole("button", { name: "Limpar busca" }).last().click();
  await expect(rows).toHaveCount(20);
  await expect(field).toBeFocused();

  await field.pressSequentially("vitor");
  await page.getByRole("button", { name: "Aprovar JOAO Vitor" }).click();
  await expect(page.locator(".ps-n")).toHaveText("19");
  await expect(field).toHaveValue("vitor");
  await field.press("Escape");
  await expect(rows).toHaveCount(19);
  await expect(field).toHaveCount(0);
  await expect(page.getByRole("dialog", { name: "Pessoas" })).toBeVisible();
  line.close();
  last.close();
  await expect(rows).toHaveCount(0);
  await owner.context.close();
});
