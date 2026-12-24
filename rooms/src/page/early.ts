import { ROOM_ID } from "../protocol";

const room = location.pathname.replace(/^\/+|\/+$/g, "");
if (ROOM_ID.test(room)) (window as Window & { face?: Promise<Response> }).face = fetch(`/api/rooms/${room}`, { cache: "no-store" });
