// Расширение соцблока: лента подписок с постами/активностью, рекомендации,
// челлендж недели и блокировки. Не заменяет social.ts — только дополняет.

import type { Pin } from "@/lib/pin";
import type { PublicBoard } from "@/lib/api/boards";
import { requestJson } from "@/lib/api/http";

export type SubscriptionActivity = {
  actor: { id: string; name: string; avatarUrl: string | null };
  kind: "save" | "pin" | "comment" | "board_post";
  pinId: string | null;
  pinTitle: string | null;
  boardId: string | null;
  boardTitle: string | null;
  at: number;
};

export type RecommendedAuthor = {
  id: string;
  name: string;
  avatarUrl: string | null;
  pinsCount: number;
  followers: number;
  isFollowing: boolean;
};

export type RecommendedBoard = {
  id: string;
  title: string;
  pinsCount: number;
  owner: { id: string; name: string };
};

export type Challenge = {
  tag: string;
  title: string;
  description: string;
  startsAt: number;
  endsAt: number;
  participants: number;
  pins: Pin[];
};

export type SubscriptionPost = PublicBoard & {
  owner: { id: string; name: string; avatarUrl: string | null };
};

export type SubscriptionsExt = {
  pins: Pin[];
  boards: PublicBoard[];
  posts: SubscriptionPost[];
  activity: SubscriptionActivity[];
};

export async function apiSubscriptionsExt(signal?: AbortSignal): Promise<SubscriptionsExt> {
  const data = await requestJson<Partial<SubscriptionsExt>>("/api/feed/subscriptions", { signal });
  return {
    pins: data.pins ?? [],
    boards: data.boards ?? [],
    posts: data.posts ?? [],
    activity: data.activity ?? [],
  };
}

export async function apiRecommendations(
  signal?: AbortSignal,
): Promise<{ authors: RecommendedAuthor[]; boards: RecommendedBoard[] }> {
  const data = await requestJson<{
    authors?: RecommendedAuthor[];
    boards?: RecommendedBoard[];
  }>("/api/me/recommendations", { signal });
  return {
    authors: data.authors ?? [],
    boards: data.boards ?? [],
  };
}

export async function apiCurrentChallenge(signal?: AbortSignal): Promise<Challenge | null> {
  const data = await requestJson<{ challenge?: Challenge | null }>("/api/challenges/current", {
    signal,
  });
  return data.challenge ?? null;
}

export async function apiBlockUser(userId: string): Promise<void> {
  await requestJson(`/api/users/${encodeURIComponent(userId)}/block`, {
    method: "PUT",
    body: "{}",
  });
}

export async function apiUnblockUser(userId: string): Promise<void> {
  await requestJson(`/api/users/${encodeURIComponent(userId)}/block`, { method: "DELETE" });
}
