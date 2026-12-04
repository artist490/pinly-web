// Аккаунт и сессия (backend/accounts.py).

import { isStatus, requestJson, requestMultipart } from "@/lib/api/http";

export type AccountUser = {
  id: string;
  email: string;
  displayName: string;
  avatarUrl?: string | null;
  /** Владелец сайта (PINLY_OWNER_EMAIL): видит ссылку на панель модерации. */
  isAdmin?: boolean;
  createdAt: number;
};

export type MeResult =
  | { status: "ok"; user: AccountUser } // сервер жив, сессия есть
  | { status: "anon" } // сервер жив, сессии нет
  | { status: "down" }; // бэкенд не запущен

export async function apiMe(): Promise<MeResult> {
  try {
    const data = await requestJson<{ user: AccountUser }>("/api/auth/me");
    return { status: "ok", user: data.user };
  } catch (err) {
    if (isStatus(err, 401)) return { status: "anon" };
    return { status: "down" };
  }
}

export async function apiRegister(body: {
  email: string;
  password: string;
  displayName: string;
  consent: boolean;
}): Promise<AccountUser> {
  // ключи совпадают с pydantic-моделью бэкенда (snake_case)
  const data = await requestJson<{ user: AccountUser }>("/api/auth/register", {
    method: "POST",
    body: JSON.stringify({
      email: body.email,
      password: body.password,
      display_name: body.displayName,
      consent: body.consent,
    }),
  });
  return data.user;
}

export async function apiLogin(email: string, password: string): Promise<AccountUser> {
  const data = await requestJson<{ user: AccountUser }>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  return data.user;
}

export async function apiLogout(): Promise<void> {
  await requestJson("/api/auth/logout", { method: "POST", body: "{}" });
}

export async function apiUpdateDisplayName(displayName: string): Promise<void> {
  await requestJson("/api/auth/me", {
    method: "PATCH",
    body: JSON.stringify({ display_name: displayName }),
  });
}

export async function apiUploadAvatar(file: File): Promise<void> {
  const form = new FormData();
  form.set("file", file);
  await requestMultipart<undefined>("/api/auth/avatar", form);
}

export async function apiDeleteAccount(): Promise<void> {
  await requestJson("/api/auth/account", { method: "DELETE" });
}

// --- вход по QR-коду (backend/qrlogin.py) ---

export type QrStart = {
  token: string;
  /** Сколько секунд код остаётся действительным. */
  expiresIn: number;
  /** Адрес, зашитый в QR: уже с сетевым IP, а не с localhost. */
  approveUrl: string;
  imageUrl: string;
};

/** pending — ждём телефон; approved — подтверждён, можно забирать; claimed —
 * код уже использован; expired — истёк; unknown — сервер его не знает. */
export type QrStatus = "pending" | "approved" | "claimed" | "expired" | "unknown";

/**
 * Начать вход по QR. origin передаём сами: за прокси бэкенд видит только
 * 127.0.0.1:8000 и не может восстановить настоящий адрес сайта.
 */
export async function apiQrStart(origin: string): Promise<QrStart> {
  return requestJson<QrStart>("/api/auth/qr/start", {
    method: "POST",
    body: JSON.stringify({ origin }),
  });
}

export async function apiQrStatus(token: string): Promise<QrStatus> {
  const data = await requestJson<{ status: QrStatus }>(
    `/api/auth/qr/${encodeURIComponent(token)}/status`,
  );
  return data.status;
}

/** Подтверждение с телефона: требует активной сессии на нём. */
export async function apiQrApprove(token: string): Promise<void> {
  await requestJson(`/api/auth/qr/${encodeURIComponent(token)}/approve`, {
    method: "POST",
    body: "{}",
  });
}

/** Компьютер забирает подтверждение и получает свою сессионную куку. */
export async function apiQrClaim(token: string): Promise<AccountUser> {
  const data = await requestJson<{ user: AccountUser }>(
    `/api/auth/qr/${encodeURIComponent(token)}/claim`,
    { method: "POST", body: "{}" },
  );
  return data.user;
}
