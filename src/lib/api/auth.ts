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

/** Результат регистрации: сессию выдаёт либо код из письма, либо (когда
 *  подтверждение отключено на сервере) сам запрос регистрации. */
export type RegisterResult =
  | { verificationRequired: true; email: string; wbchatEnabled?: boolean }
  | { verificationRequired: false; email: string; user: AccountUser };

export async function apiRegister(body: {
  email: string;
  password: string;
  displayName: string;
  consent: boolean;
}): Promise<RegisterResult> {
  // ключи совпадают с pydantic-моделью бэкенда (snake_case)
  return requestJson<RegisterResult>("/api/auth/register", {
    method: "POST",
    body: JSON.stringify({
      email: body.email,
      password: body.password,
      display_name: body.displayName,
      consent: body.consent,
    }),
  });
}

/** Подтвердить почту кодом; сервер в ответ ставит сессионную куку. */
export async function apiVerifyEmail(email: string, code: string): Promise<AccountUser> {
  const data = await requestJson<{ user: AccountUser }>("/api/auth/verify-email", {
    method: "POST",
    body: JSON.stringify({ email, code }),
  });
  return data.user;
}

// --- подтверждение почты через WB Chat-бота (backend/routers/auth.py) -----

export type WbChatVerifyStart = {
  /** Почта уже подтверждена — сессию можно забирать без кода. */
  alreadyVerified: boolean;
  /** Одноразовый код для команды /start КОД в боте. */
  code?: string;
  /** Когда код протухнет (мс с эпохи). */
  expiresAt?: number;
  /** Имя бота для инструкции на экране. */
  botName?: string;
  /** Ссылка на бота для кнопки, если настроена (PINLY_WBCHAT_BOT_URL). */
  botUrl?: string;
};

/** Начать активацию: сервер шлёт себе в бот одноразовый код под этот аккаунт.
 *  403/503 — бот выключен или нет пары email+пароль (пароль обязателен: без
 *  него чужой адрес можно было бы подтвердить только по email). */
export async function apiWbChatVerifyStart(
  email: string,
  password: string,
): Promise<WbChatVerifyStart> {
  return requestJson<WbChatVerifyStart>("/api/auth/wbchat/start", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

/** Забрать сессию после того, как бот погасил код (человек отправил
 *  /start КОД в чат). pending — бот ещё не подтвердил, пробуем позже. */
export type WbChatVerifyClaim =
  | { status: "pending" }
  | { status: "ok"; user: AccountUser; token?: string };

export async function apiWbChatVerifyClaim(code: string): Promise<WbChatVerifyClaim> {
  return requestJson<WbChatVerifyClaim>("/api/auth/wbchat/claim", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

/** Запросить письмо ещё раз. Ответ не зависит от того, есть ли аккаунт. */
export async function apiResendCode(email: string): Promise<void> {
  await requestJson("/api/auth/resend-code", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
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

/** Смена пароля: сервер гасит все сессии, включая текущую. */
export async function apiChangePassword(oldPassword: string, newPassword: string): Promise<void> {
  await requestJson("/api/auth/password", {
    method: "POST",
    body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
  });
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

/** Запросить ссылку сброса. Сервер отвечает одинаково для любого адреса. */
export async function apiForgotPassword(email: string): Promise<void> {
  await requestJson("/api/auth/password/forgot", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

/** Сменить пароль по ссылке из письма; все прежние сессии гасятся. */
export async function apiResetPassword(token: string, newPassword: string): Promise<void> {
  await requestJson("/api/auth/password/reset", {
    method: "POST",
    body: JSON.stringify({ token, new_password: newPassword }),
  });
}

/** Удаление требует пароль: одной угнанной куки недостаточно. */
export async function apiDeleteAccount(password: string): Promise<void> {
  await requestJson("/api/auth/account", {
    method: "DELETE",
    body: JSON.stringify({ password }),
  });
}

/**
 * Выгрузка своих данных. Не через requestJson: ответ — файл-вложение, а не
 * JSON для разбора. Сохраняем его ссылкой с download, имя берём из
 * Content-Disposition, если сервер его прислал.
 */
export async function apiExportData(): Promise<void> {
  const res = await fetch("/api/auth/export");
  if (!res.ok) throw new Error(`export ${res.status}`);
  const disposition = res.headers.get("content-disposition") ?? "";
  const match = /filename="([^"]+)"/.exec(disposition);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = match?.[1] ?? "pinly-export.json";
  document.body.appendChild(link);
  link.click();
  link.remove();
  // Освобождаем blob после клика: без revoke он висит до перезагрузки.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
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

/** Контекст запроса для телефона: какой браузер и IP просят вход. */
export type QrContext = {
  host: string;
  device: string;
  ip: string;
  createdAt: number;
};

export async function apiQrContext(token: string): Promise<QrContext> {
  return requestJson<QrContext>(
    `/api/auth/qr/${encodeURIComponent(token)}/context`,
  );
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
