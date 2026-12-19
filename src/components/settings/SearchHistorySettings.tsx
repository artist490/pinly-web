"use client";

// История поиска в настройках: что искали, когда и сколько раз. Запросы
// хранятся на сервере для персональной ленты; человек может удалить один
// запрос или всю историю.

import { useCallback, useEffect, useState } from "react";
import { useToast } from "@/components/ui/Toast";

type HistoryItem = {
  id: number;
  kind: "text" | "image";
  query: string;
  category: string;
  uses: number;
  lastUsedAt: number;
};

function formatWhen(ms: number): string {
  return new Date(ms).toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" });
}

export function SearchHistorySettings() {
  const { show } = useToast();
  const [items, setItems] = useState<HistoryItem[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const res = await fetch("/api/search/history?limit=50", { signal });
      if (!res.ok) throw new Error(String(res.status));
      const data = (await res.json()) as { items?: HistoryItem[] };
      setItems(data.items ?? []);
      setFailed(false);
    } catch (err) {
      if ((err as Error)?.name === "AbortError") return;
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const id = window.setTimeout(() => void load(controller.signal), 0);
    return () => {
      window.clearTimeout(id);
      controller.abort();
    };
  }, [load]);

  const removeOne = async (id: number) => {
    const prev = items;
    setItems((list) => (list ? list.filter((it) => it.id !== id) : list));
    const res = await fetch(`/api/search/history/${id}`, { method: "DELETE" }).catch(() => null);
    if (!res?.ok) {
      setItems(prev ?? null);
      show("Не удалось удалить запрос.");
    }
  };

  const clearAll = async () => {
    if (!items?.length) return;
    setBusy(true);
    const res = await fetch("/api/search/history", { method: "DELETE" }).catch(() => null);
    if (res?.ok) {
      setItems([]);
      show("История поиска очищена.");
    } else {
      show("Не удалось очистить историю.");
    }
    setBusy(false);
  };

  if (failed) {
    return <p className="text-sm text-muted">История поиска недоступна: сервер не отвечает.</p>;
  }
  if (!items) return <p className="text-sm text-muted">Загрузка…</p>;
  if (items.length === 0) {
    return (
      <p className="text-sm text-muted">
        История поиска пуста. Здесь появятся ваши запросы — по ним подбирается лента.
      </p>
    );
  }

  return (
    <div>
      <ul className="divide-y divide-border-soft">
        {items.map((it) => (
          <li key={it.id} className="flex items-center justify-between gap-3 py-2.5">
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold">
                {it.kind === "image" ? "Поиск по фото" : it.query}
              </p>
              <p className="text-xs text-muted">
                {formatWhen(it.lastUsedAt)}
                {it.uses > 1 ? ` · ${it.uses} раз` : ""}
                {it.category ? ` · ${it.category}` : ""}
              </p>
            </div>
            <button
              type="button"
              onClick={() => void removeOne(it.id)}
              aria-label={`Удалить запрос ${it.kind === "image" ? "по фото" : it.query}`}
              className="shrink-0 rounded-full border border-border-soft px-3 py-1 text-xs text-muted hover:bg-surface-hover"
            >
              Удалить
            </button>
          </li>
        ))}
      </ul>
      <button
        type="button"
        onClick={() => void clearAll()}
        disabled={busy}
        className="mt-3 min-h-10 rounded-full border border-danger px-4 text-sm font-semibold text-danger hover:bg-danger/10 disabled:opacity-50"
      >
        {busy ? "Очищаем…" : "Очистить историю"}
      </button>
    </div>
  );
}
