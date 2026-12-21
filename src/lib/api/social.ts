// Соцблок: профили, подписки, комментарии (backend/social.py).

import type { Pin } from "@/lib/pin";
import { isStatus, requestJson } from "@/lib/api/http";
import type { PublicBoard } from "@/lib/api/boards";

export type PublicUser = {
  id: string;
  displayName: string;
  avatarUrl: string | null;
  pinsCount: number;
  boardsCount: number;
  followers: number;
  following: number;
  isFollowing: boolean;
  isSelf: boolean;
  isBlockedByMe: boolean;
  badges: { id: string; label: string }[];
  createdAt: number;
};

export type Comment = {
  id: string;
  text: string;
  createdAt: number;
  likes: number;
  likedByMe: boolean;
  author: { id: string; name: string; avatarUrl: string | null };
  /** Упомянутые в тексте пользователи (@токен → профиль). */
  mentions: { id: string; name: string }[];
  /** Ответы — ровно один уровень: у ответа сам список всегда пустой. */
  replies: Comment[];
};

/** Витрина профиля целиком: карточка, открытые доски, первая порция пинов.
 *  Один и тот же набор собирают серверный рендер и клиентская дозагрузка. */
export type ProfileData = { profile: PublicUser; pins: Pin[]; boards: PublicBoard[] };

/** Профиль по id; null — пользователя нет (404). */
export async function apiPublicUser(
  userId: string,
  signal?: AbortSignal,
): Promise<PublicUser | null> {
  try {
    const data = await requestJson<{ user: PublicUser }>(`/api/users/${userId}`, { signal });
    return data.user;
  } catch (err) {
    if (isStatus(err, 404)) return null;
    throw err;
  }
}

export async function apiUserPins(userId: string, signal?: AbortSignal): Promise<Pin[]> {
  const data = await requestJson<{ pins: Pin[] }>(`/api/users/${userId}/pins`, { signal });
  return data.pins;
}

export async function apiUserBoards(
  userId: string,
  signal?: AbortSignal,
): Promise<PublicBoard[]> {
  const data = await requestJson<{ boards: PublicBoard[] }>(`/api/users/${userId}/boards`, {
    signal,
  });
  return data.boards;
}

export async function apiFollow(userId: string): Promise<void> {
  await requestJson(`/api/users/${userId}/follow`, { method: "POST", body: "{}" });
}

export async function apiUnfollow(userId: string): Promise<void> {
  await requestJson(`/api/users/${userId}/follow`, { method: "DELETE" });
}

export async function apiSubscriptions(
  signal?: AbortSignal,
): Promise<{ pins: Pin[]; boards: PublicBoard[] }> {
  return requestJson<{ pins: Pin[]; boards: PublicBoard[] }>("/api/feed/subscriptions", { signal });
}

export type PinSavers = {
  count: number;
  users: { id: string; name: string; avatarUrl: string | null }[];
};

/** Кто сохранил пин (только публичные доски, уникальные пользователи). */
export async function apiPinSavers(pinId: string, signal?: AbortSignal): Promise<PinSavers> {
  try {
    return await requestJson<PinSavers>(
      `/api/pin/${encodeURIComponent(pinId)}/savers`,
      { signal },
    );
  } catch (err) {
    if (isStatus(err, 404)) return { count: 0, users: [] };
    return { count: 0, users: [] };
  }
}

export async function apiComments(pinId: string, signal?: AbortSignal): Promise<Comment[]> {
  const data = await requestJson<{ comments: Comment[] }>(`/api/pin/${pinId}/comments`, { signal });
  return data.comments;
}

export type MentionSuggestion = { id: string; name: string; avatarUrl: string | null };

/** Подсказки @упоминаний в поле комментария: поиск по началу имени. */
export async function apiMentionSuggest(
  query: string,
  signal?: AbortSignal,
): Promise<MentionSuggestion[]> {
  const data = await requestJson<{ users: MentionSuggestion[] }>(
    `/api/users/suggest?q=${encodeURIComponent(query)}`,
    { signal },
  );
  return data.users ?? [];
}

export async function apiAddComment(
  pinId: string,
  text: string,
  parentId?: string,
): Promise<void> {
  await requestJson(`/api/pin/${pinId}/comments`, {
    method: "POST",
    body: JSON.stringify(parentId ? { text, parent_id: parentId } : { text }),
  });
}

export async function apiDeleteComment(commentId: string): Promise<void> {
  await requestJson(`/api/comments/${commentId}`, { method: "DELETE" });
}

export async function apiLikeComment(commentId: string): Promise<number> {
  const data = await requestJson<{ likes: number }>(`/api/comments/${commentId}/like`, {
    method: "PUT",
  });
  return data.likes;
}

export async function apiUnlikeComment(commentId: string): Promise<number> {
  const data = await requestJson<{ likes: number }>(`/api/comments/${commentId}/like`, {
    method: "DELETE",
  });
  return data.likes;
}
