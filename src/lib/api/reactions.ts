// Реакции «вдохновило», «полезно» и «хочу повторить» на пин (backend/reactions.py).

import { requestJson } from "@/lib/api/http";

export type ReactionKind = "inspired" | "useful" | "want";

export type Reactions = {
  counts: Record<ReactionKind, number>;
  mine: ReactionKind[];
};

export async function apiReactions(pinId: string): Promise<Reactions> {
  return requestJson<Reactions>(`/api/pin/${encodeURIComponent(pinId)}/reactions`);
}

export async function apiReact(pinId: string, kind: ReactionKind, on: boolean): Promise<void> {
  await requestJson(`/api/pin/${encodeURIComponent(pinId)}/reactions/${kind}`, {
    method: on ? "PUT" : "DELETE",
  });
}
