// Патч node:http для передачи адреса клиента. Импортируется только из
// Node-сборки instrumentation.ts: этот модуль трогает node:http, которого
// в Edge-рантайме нет.

import type { IncomingMessage, Server } from "node:http";

const HEADER = "x-forwarded-for";

// Подпись emit из EventEmitter: apply ниже требует массив той же формы,
// что и перегрузки Server.emit, иначе TS выбирает самую узкую (upgrade).
type Emit = (this: Server, event: string | symbol, ...args: unknown[]) => boolean;

/** IPv4-mapped IPv6 и loopback приводим к одному виду; unix-сокеты пропускаем. */
function normaliseAddress(raw: string | undefined): string | null {
  if (!raw) return null;
  let address = raw;
  if (address.startsWith("::ffff:")) address = address.slice("::ffff:".length);
  if (address === "::1" || address === "0:0:0:0:0:0:0:1") return "127.0.0.1";
  // unix-сокет (путь) и зона IPv6 (%eth0) — адреса клиента в них нет
  if (address.includes("/") || address.includes("%")) return null;
  return address;
}

function appendClientAddress(req: IncomingMessage): void {
  const address = normaliseAddress(req.socket?.remoteAddress);
  if (!address) return;
  const current = req.headers[HEADER];
  const previous = Array.isArray(current) ? current.join(", ") : current;
  req.headers[HEADER] = previous ? `${previous}, ${address}` : address;
}

export async function patchHttpServer(): Promise<void> {
  const http = await import("node:http");
  const proto = http.Server.prototype;
  // register вызывается один раз на процесс, но защищаемся от двойного вызова
  if (proto.emit.name === "pinlyEmit") return;

  const original = proto.emit as unknown as Emit;
  const patched = function (this: Server, event: string | symbol, ...args: unknown[]): boolean {
    if (event === "request") {
      const req = args[0] as IncomingMessage | undefined;
      if (req?.headers) appendClientAddress(req);
    }
    return original.call(this, event, ...args);
  };
  Object.defineProperty(patched, "name", { value: "pinlyEmit" });
  proto.emit = patched as unknown as typeof proto.emit;
}
