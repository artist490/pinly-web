// Клиент привязки WB Chat-бота: /api/wbchat/*.
//
// Код привязки — одноразовый секрет. На экране он живёт до первого
// успешного /start в боте; статус перечитывается опросом, чтобы человеку
// не приходилось вручную обновлять страницу после привязки.

import { requestJson } from "@/lib/api/http";

export type WbChatStatus = {
  enabled: boolean;
  linked: boolean;
  linkedAt: number | null;
  botName: string;
};

export type WbChatLinkCode = {
  code: string;
  expiresAt: number;
  botName: string;
};

export async function apiWbChatStatus(signal?: AbortSignal): Promise<WbChatStatus> {
  return requestJson("/api/wbchat/status", { signal });
}

export async function apiWbChatLinkCode(): Promise<WbChatLinkCode> {
  return requestJson("/api/wbchat/link-code", { method: "POST" });
}

export async function apiWbChatUnlink(): Promise<void> {
  await requestJson("/api/wbchat/link", { method: "DELETE" });
}
