import { expect, test, type Page } from "@playwright/test";
import { BASE, CANVAS_CAPTURE, NETWORK, TOOLS, encoding, frames, guestPage, link, openRoom, ownerPage, share } from "./helpers";

const NO_H264 = () => {
  const peer = RTCPeerConnection.prototype as unknown as { createAnswer(): Promise<RTCSessionDescriptionInit> };
  const native = peer.createAnswer;
  peer.createAnswer = async function (this: RTCPeerConnection) {
    const codecs = RTCRtpReceiver.getCapabilities("video")!.codecs.filter(({ mimeType }) => mimeType !== "video/H264");
    for (const transceiver of this.getTransceivers()) if (transceiver.receiver.track.kind === "video") transceiver.setCodecPreferences(codecs);
    return native.call(this);
  };
};
const ORDERED = () => {
  const seen: string[][] = [];
  (window as unknown as { ordered: string[][] }).ordered = seen;
  const native = RTCRtpTransceiver.prototype.setCodecPreferences;
  RTCRtpTransceiver.prototype.setCodecPreferences = function (codecs) {
    seen.push(codecs.map(({ mimeType }) => mimeType));
    return native.call(this, codecs);
  };
};

async function sentCodecs(page: Page): Promise<string[]> {
  return page.evaluate(async () => {
    const codecs: string[] = [];
    for (const peer of (window as unknown as { peers: RTCPeerConnection[] }).peers.filter((one) => one.connectionState === "connected")) {
      const stats = await peer.getStats();
      stats.forEach((report: Record<string, any>) => {
        if (report.type === "outbound-rtp" && report.kind === "video") codecs.push((stats as unknown as Map<string, { mimeType: string }>).get(report.codecId)?.mimeType ?? "?");
      });
    }
    return codecs.sort();
  });
}

const ordered = (page: Page) => page.evaluate(() => (window as unknown as { ordered: string[][] }).ordered);
const watch = (page: Page) => page.addInitScript(NETWORK, { relay: false, squeezed: false });

test("with the test tools the owner switches the video format while sharing, every viewer keeps watching the same share, and the numbers say what really goes out", async ({ browser }) => {
  const room = await openRoom({}, TOOLS);
  const owner = await ownerPage(browser, room, true, watch, TOOLS);
  await share(owner.page);
  const viewers = [];
  for (const [sub, name] of [["1500000000000000005", "Bia"], ["1600000000000000006", "Caio"]] as const) viewers.push(await guestPage(browser, await link(room, "guest", sub, name, TOOLS), watch));
  await owner.page.keyboard.press("s");
  const formats = owner.page.getByRole("radiogroup", { name: "Formato do vídeo" });
  const sent = owner.page.locator("#sent");
  await expect(formats.getByRole("radio")).toHaveCount(4);
  await expect(formats.getByRole("radio", { name: "H264" })).toBeChecked();
  await expect(sent).toContainText(/H264, 640x360 a \d+ fps, para 2 pessoas/, { timeout: 15_000 });

  const connections = await owner.page.evaluate(() => (window as unknown as { peers: unknown[] }).peers.length);
  for (const format of ["VP8", "VP9", "AV1", "H264"]) {
    await formats.locator("label", { hasText: format }).click();
    await expect.poll(() => sentCodecs(owner.page), { timeout: 15_000 }).toEqual([`video/${format}`, `video/${format}`]);
    await expect(sent).toContainText(new RegExp(`${format}, 640x360 a \\d+ fps, para 2 pessoas`), { timeout: 15_000 });
    await expect(sent).not.toContainText("não funcionou");
    for (const { page } of viewers) {
      const { frames: before } = await frames(page);
      await expect.poll(async () => (await frames(page)).frames).toBeGreaterThan(before + 5);
      expect((await frames(page)).pixel[0]).toBeGreaterThan(200);
    }
  }
  expect(await owner.page.evaluate(() => (window as unknown as { peers: unknown[] }).peers.length)).toBe(connections);
  await expect(owner.page.getByRole("button", { name: "Salvar" })).toBeDisabled();
  await Promise.all([owner.context.close(), ...viewers.map(({ context }) => context.close())]);
});

test("a viewer whose browser has no H264 watches in another format while the others get H264, and the test tools say so", async ({ browser }) => {
  const room = await openRoom({}, TOOLS);
  const owner = await ownerPage(browser, room, true, async (page) => {
    await watch(page);
    await page.addInitScript(ORDERED);
  }, TOOLS);
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia", TOOLS), async (page) => page.addInitScript(NO_H264));
  await owner.page.keyboard.press("s");
  await expect(owner.page.locator("#sent")).toContainText("O H264 não funcionou aqui, então a imagem está saindo em VP8.", { timeout: 20_000 });
  expect(await sentCodecs(owner.page)).toEqual(["video/VP8"]);
  await expect.poll(async () => (await frames(bia.page)).frames).toBeGreaterThan(5);

  const caio = await guestPage(browser, await link(room, "guest", "1600000000000000006", "Caio", TOOLS));
  await expect.poll(() => sentCodecs(owner.page), { timeout: 15_000 }).toEqual(["video/H264", "video/VP8"]);
  await expect(owner.page.locator("#sent")).toContainText("1 pessoa não recebe H264, então para ela a imagem sai em VP8.", { timeout: 15_000 });
  await expect(owner.page.locator("#sent")).not.toContainText("não funcionou");
  for (const order of await ordered(owner.page)) {
    expect(order.slice(0, order.lastIndexOf("video/H264") + 1)).toEqual(expect.arrayContaining(["video/H264"]));
    expect(new Set(order.slice(0, order.lastIndexOf("video/H264") + 1))).toEqual(new Set(["video/H264"]));
    expect(order).toEqual(expect.arrayContaining(["video/VP8", "video/rtx", "video/ulpfec"]));
  }
  await Promise.all([owner.context.close(), bia.context.close(), caio.context.close()]);
});

test("with the test tools the resolution gives way at 60 fps only after the first ten seconds, and the frame rate again when picked back", async ({ browser }) => {
  const room = await openRoom({}, TOOLS);
  const owner = await ownerPage(browser, room, true, watch, TOOLS);
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia", TOOLS));
  const began = Date.now();
  const degradation = async () => (await encoding(owner.page))?.degradation;
  await expect.poll(degradation, { timeout: 15_000 }).toBe("maintain-resolution");
  await owner.page.keyboard.press("s");
  const falls = owner.page.getByRole("radiogroup", { name: "O que cai quando o computador não aguenta" });
  await expect(falls.getByRole("radio", { name: /^Quadros/ })).toBeChecked();
  await falls.locator("label", { hasText: "Resolução" }).click();
  await owner.page.waitForTimeout(3000);
  expect(await degradation()).toBe("maintain-resolution");
  await expect.poll(degradation, { timeout: 15_000 }).toBe("maintain-framerate");
  expect(Date.now() - began).toBeGreaterThan(9000);
  await falls.locator("label", { hasText: "Quadros" }).click();
  await expect.poll(degradation).toBe("maintain-resolution");
  await Promise.all([owner.context.close(), bia.context.close()]);
});

test("without the test tools the picture goes out in H264 and the format is not offered", async ({ browser }) => {
  const room = await openRoom();
  const owner = await ownerPage(browser, room, false, async (page) => {
    await watch(page);
    await page.addInitScript(ORDERED);
    await page.addInitScript(CANVAS_CAPTURE);
  }, BASE);
  await share(owner.page);
  const bia = await guestPage(browser, await link(room, "guest", "1500000000000000005", "Bia"));
  await expect.poll(() => sentCodecs(owner.page), { timeout: 15_000 }).toEqual(["video/H264"]);
  await owner.page.keyboard.press("s");
  await expect(owner.page.getByRole("dialog", { name: "Configurações da sala" })).toBeVisible();
  await expect(owner.page.getByText("Formato do vídeo")).toHaveCount(0);
  await expect(owner.page.locator("#sent")).toHaveCount(0);
  expect((await ordered(owner.page)).map((order) => order[0])).toEqual(["video/H264"]);
  expect((await encoding(owner.page))?.degradation).toBe("maintain-resolution");
  await Promise.all([owner.context.close(), bia.context.close()]);
});
