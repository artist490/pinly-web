// Модерация (backend/moderation.py): жалобы вошедших и очередь для панели.

import { isStatus, requestJson } from "@/lib/api/http";

export type ReportTargetType = "pin" | "board" | "user" | "group";
export type ReportReason = "spam" | "copyright" | "offensive";

export type AdminReport = {
  id: string;
  targetType: ReportTargetType;
  targetId: string;
  reason: ReportReason;
  createdAt: number;
  // жалоба от авто-модерации (reporter — система): бейдж в очереди
  autoReview?: boolean;
  detail?: string | null;
  target: {
    title: string | null;
    exists: boolean;
    hidden: boolean;
  };
};

/** Жалоба от вошедшего пользователя. 409 — эту цель он уже отметил. */
export async function apiReport(
  targetType: ReportTargetType,
  targetId: string,
  reason: ReportReason,
): Promise<{ duplicate: boolean }> {
  try {
    await requestJson("/api/reports", {
      method: "POST",
      body: JSON.stringify({ target_type: targetType, target_id: targetId, reason }),
    });
    return { duplicate: false };
  } catch (err) {
    if (isStatus(err, 409)) return { duplicate: true };
    throw err;
  }
}

export async function apiAdminReports(signal?: AbortSignal): Promise<AdminReport[]> {
  const data = await requestJson<{ reports: AdminReport[] }>("/api/admin/reports", { signal });
  return data.reports;
}

export type ResolveAction = "hide_pin" | "ban_user" | "dismiss";

export async function apiResolveReport(reportId: string, action: ResolveAction): Promise<void> {
  await requestJson(`/api/admin/reports/${reportId}/resolve`, {
    method: "POST",
    body: JSON.stringify({ action }),
  });
}

// --- апелляции (план расширения, A6) ---

export type AdminAppeal = {
  id: string;
  pinId: string;
  pinTitle: string;
  author: string;
  text: string;
  status: string;
  createdAt: number;
};

export type AppealAction = "restore" | "keep";

/** Очередь апелляций для панели. */
export async function apiAdminAppeals(signal?: AbortSignal): Promise<AdminAppeal[]> {
  const data = await requestJson<{ appeals: AdminAppeal[] }>("/api/admin/appeals", { signal });
  return data.appeals;
}

/** Апелляция автора на отклонённый/скрытый пин. */
export async function apiFileAppeal(pinId: string, text: string): Promise<void> {
  await requestJson("/api/appeals", {
    method: "POST",
    body: JSON.stringify({ pin_id: pinId, text }),
  });
}

/** Вердикт по апелляции: restore — пин возвращается, keep — скрытие остаётся. */
export async function apiResolveAppeal(appealId: string, action: AppealAction): Promise<void> {
  await requestJson(`/api/admin/appeals/${encodeURIComponent(appealId)}/resolve`, {
    method: "POST",
    body: JSON.stringify({ action }),
  });
}
