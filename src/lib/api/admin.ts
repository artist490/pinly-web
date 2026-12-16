// Клиент админки (backend/admin.py + routers/admin.py): обзор, пользователи,
// пины, группы, комментарии, задачи, система и журнал действий.
// Очередь жалоб и апелляций остаётся в moderation.ts — там же её типы.

import { queryString, requestJson } from "@/lib/api/http";
import type { Pin } from "@/lib/pin";

export type AdminOverview = {
  users: { total: number; new7d: number; blocked: number; unverified: number };
  pins: { total: number; new7d: number; hidden: number; processing?: number };
  boards: { total: number };
  groups: { total: number; hidden: number };
  comments: { total: number; new7d: number };
  reportsOpen: number;
  appealsOpen: number;
  likes: number;
  chats: number;
  messages: number;
  jobs: { queued: number; failed: number; running: number };
  events7d: number;
  visitors7d: number;
  daily: { day: string; visit: number; pinView: number }[];
  topPins: { id: string; title: string; likes: number }[];
  topAuthors: { id: string; name: string; pins: number }[];
  recentUsers: { id: string; name: string; email: string; createdAt: number | null }[];
};

export type AdminUser = {
  id: string;
  email: string;
  displayName: string;
  avatarUrl: string | null;
  isBlocked: boolean;
  emailVerified: boolean;
  createdAt: number | null;
  counts: {
    pins: number;
    boards: number;
    comments: number;
    followers: number;
    following: number;
    likes: number;
    groups: number;
    chats: number;
  };
};

export type AdminUserDetail = AdminUser & {
  recentPins: Pin[];
  recentComments: { id: string; pinId: string; text: string; createdAt: number | null }[];
  boards: { id: string; title: string; isSecret: boolean; createdAt: number | null }[];
  groups: { id: string; title: string; role: string }[];
};

export type AdminPin = Pin & {
  userId: string;
  authorEmail: string | null;
  authorBlocked: boolean;
  isHidden: boolean;
  processingError?: string | null;
  createdAt: number | null;
  commentsCount: number;
  reportsCount: number;
};

export type AdminGroup = {
  id: string;
  title: string;
  description: string;
  category: string;
  createdAt: number;
  membersCount: number;
  pinsCount: number;
  owner: { id: string; name: string };
  isHidden: boolean;
};

export type AdminComment = {
  id: string;
  pinId: string;
  text: string;
  createdAt: number | null;
  author: { id: string; name: string; email: string | null };
};

export type AdminJob = {
  id: string;
  kind: string;
  status: string;
  attempts: number;
  maxAttempts: number;
  lastError: string | null;
  runAt: number | null;
  createdAt: number | null;
  updatedAt: number | null;
};

export type AdminSystem = {
  env: string;
  ownerConfigured: boolean;
  mail: { transport: string; configured: boolean; verificationRequired: boolean };
  embeddings: {
    enabled: boolean;
    model: string | null;
    dimensions: number | null;
    vectors: number;
  };
  nemotron: { enabled: boolean };
  jobs: {
    enabled: boolean;
    inline: boolean;
    byStatus: Record<string, number>;
  };
  storage: {
    dataDir: string;
    dbBytes: number;
    uploadsCount: number;
    uploadsBytes: number;
    cacheBytes: number;
  };
  migrations: number;
  rateLimitDisabled: boolean;
};

export type AdminAuditEntry = {
  id: number;
  actorEmail: string;
  action: string;
  targetType: string;
  targetId: string;
  detail: string;
  createdAt: number | null;
};

export type AdminUserAction = "block" | "unblock" | "verify" | "unverify" | "delete";
export type AdminPinAction = "hide" | "unhide" | "delete";
export type AdminGroupAction = "hide" | "unhide" | "delete";
export type AdminJobAction = "retry" | "cancel" | "delete";

type Page<T> = { items: T[]; total: number };

async function page<T>(path: string, key: string, params: Record<string, string | number | undefined>, signal?: AbortSignal): Promise<Page<T>> {
  const data = await requestJson<Record<string, unknown>>(`${path}${queryString(params)}`, { signal });
  return { items: (data[key] as T[]) ?? [], total: (data.total as number) ?? 0 };
}

export async function apiAdminOverview(signal?: AbortSignal): Promise<AdminOverview> {
  return requestJson<AdminOverview>("/api/admin/overview", { signal });
}

export async function apiAdminUsers(
  params: { q?: string; status?: string; sort?: string; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<Page<AdminUser>> {
  return page<AdminUser>("/api/admin/users", "users", params, signal);
}

export async function apiAdminUserDetail(userId: string, signal?: AbortSignal): Promise<AdminUserDetail> {
  return requestJson<AdminUserDetail>(`/api/admin/users/${encodeURIComponent(userId)}`, { signal });
}

export async function apiAdminUserAction(userId: string, action: AdminUserAction): Promise<void> {
  await requestJson(`/api/admin/users/${encodeURIComponent(userId)}/action`, {
    method: "POST",
    body: JSON.stringify({ action }),
  });
}

export async function apiAdminPins(
  params: { q?: string; status?: string; sort?: string; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<Page<AdminPin>> {
  return page<AdminPin>("/api/admin/pins", "pins", params, signal);
}

export async function apiAdminPinAction(pinId: string, action: AdminPinAction): Promise<void> {
  await requestJson(`/api/admin/pins/${encodeURIComponent(pinId)}/action`, {
    method: "POST",
    body: JSON.stringify({ action }),
  });
}

export async function apiAdminGroups(
  params: { q?: string; status?: string; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<Page<AdminGroup>> {
  return page<AdminGroup>("/api/admin/groups", "groups", params, signal);
}

export async function apiAdminGroupAction(groupId: string, action: AdminGroupAction): Promise<void> {
  await requestJson(`/api/admin/groups/${encodeURIComponent(groupId)}/action`, {
    method: "POST",
    body: JSON.stringify({ action }),
  });
}

export async function apiAdminComments(
  params: { q?: string; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<Page<AdminComment>> {
  return page<AdminComment>("/api/admin/comments", "comments", params, signal);
}

export async function apiAdminCommentDelete(commentId: string): Promise<void> {
  await requestJson(`/api/admin/comments/${encodeURIComponent(commentId)}/action`, {
    method: "POST",
    body: JSON.stringify({ action: "delete" }),
  });
}

export async function apiAdminJobs(
  params: { status?: string; limit?: number; offset?: number },
  signal?: AbortSignal,
): Promise<Page<AdminJob>> {
  return page<AdminJob>("/api/admin/jobs", "jobs", params, signal);
}

export async function apiAdminJobAction(jobId: string, action: AdminJobAction): Promise<void> {
  await requestJson(`/api/admin/jobs/${encodeURIComponent(jobId)}/action`, {
    method: "POST",
    body: JSON.stringify({ action }),
  });
}

export async function apiAdminSystem(signal?: AbortSignal): Promise<AdminSystem> {
  return requestJson<AdminSystem>("/api/admin/system", { signal });
}

export async function apiAdminAudit(signal?: AbortSignal): Promise<AdminAuditEntry[]> {
  const data = await requestJson<{ audit: AdminAuditEntry[] }>("/api/admin/audit", { signal });
  return data.audit;
}
