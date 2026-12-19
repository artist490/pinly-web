"use client";

// Реакции под пином. Лайк («нравится») — отдельная кнопка в LikeButton.

import { useEffect, useState } from "react";
import { useToast } from "@/components/ui/Toast";
import { apiReact, apiReactions, type ReactionKind, type Reactions } from "@/lib/api/reactions";
import { useUser } from "@/lib/state/session";

const LABELS: Record<ReactionKind, string> = {
  inspired: "Вдохновило",
  useful: "Полезно",
  want: "Хочу повторить",
};
const KINDS: ReactionKind[] = ["inspired", "useful", "want"];
const EMPTY: Reactions = { counts: { inspired: 0, useful: 0, want: 0 }, mine: [] };

export function ReactionBar({ pinId }: { pinId: string }) {
  const { user } = useUser();
  const { show } = useToast();
  const [state, setState] = useState<Reactions | null>(null);
  const view = state ?? EMPTY;

  useEffect(() => {
    let cancelled = false;
    apiReactions(pinId)
      .then((data) => {
        if (!cancelled) setState(data);
      })
      // без счётчиков кнопки всё равно работают
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [pinId, user?.id]);

  const toggle = (kind: ReactionKind) => {
    if (!user) {
      show("Войдите, чтобы отметить пин.");
      return;
    }
    const on = !view.mine.includes(kind);
    const prev = view;
    setState({
      counts: { ...view.counts, [kind]: Math.max(0, view.counts[kind] + (on ? 1 : -1)) },
      mine: on ? [...view.mine, kind] : view.mine.filter((k) => k !== kind),
    });
    apiReact(pinId, kind, on).catch(() => {
      setState(prev);
      show("Реакция не записалась.");
    });
  };

  return (
    <div className="mt-4 flex flex-wrap gap-2" role="group" aria-label="Реакции">
      {KINDS.map((kind) => {
        const on = view.mine.includes(kind);
        const count = view.counts[kind];
        return (
          <button
            key={kind}
            type="button"
            onClick={() => toggle(kind)}
            aria-pressed={on}
            className={`min-h-11 rounded-full border px-4 text-sm transition-colors ${
              on ? "border-accent-strong text-accent-strong" : "border-border text-muted hover:bg-surface"
            }`}
          >
            {LABELS[kind]}
            {count > 0 && <span className="ml-2 tabular-nums">{count}</span>}
          </button>
        );
      })}
    </div>
  );
}
