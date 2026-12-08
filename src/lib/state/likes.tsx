"use client";

// Лайки пинов: аноним — localStorage; вошедший — БД через /api/likes.
// Ошибка записи не молчит: показываем тост и сверяемся с сервером.

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { apiLike, apiLikes, apiUnlike } from "@/lib/api/likes";
import { useToast } from "@/components/ui/Toast";
import { useUser } from "@/lib/state/session";
import { readJson, writeJson } from "@/lib/storage";

const KEY = "pinly:likes:v1";

const readLocal = () => readJson<string[]>(KEY, []);

// Список лайков держим и массивом (для записи в localStorage), и Set (для
// проверки). includes по массиву — линейный поиск, и на странице пина с
// десятками карточек «похожего» это заметно; has по Set — O(1).
type LikesState = { ids: string[]; set: Set<string> };

function toState(ids: string[]): LikesState {
  return { ids, set: new Set(ids) };
}

type LikesContextValue = {
  isLiked: (pinId: string) => boolean;
  toggle: (pinId: string) => void;
};

const LikesContext = createContext<LikesContextValue | null>(null);

export function LikesProvider({ children }: { children: ReactNode }) {
  const { user, ready } = useUser();
  const { show } = useToast();
  const [liked, setLiked] = useState<LikesState>(() => toState([]));

  useEffect(() => {
    if (!ready) return;
    let cancelled = false;
    Promise.resolve(user ? apiLikes() : readLocal())
      .then((likes) => {
        if (!cancelled) setLiked(toState(likes));
      })
      .catch(() => {
        // бэкенд недоступен — локальный список
        if (!cancelled) setLiked(toState(readLocal()));
      });
    return () => {
      cancelled = true;
    };
  }, [user, ready]);

  const isLiked = useCallback((pinId: string) => liked.set.has(pinId), [liked]);

  const toggle = useCallback(
    (pinId: string) => {
      const has = liked.set.has(pinId);
      const ids = has ? liked.ids.filter((id) => id !== pinId) : [pinId, ...liked.ids];
      setLiked(toState(ids));

      if (!user) {
        writeJson(KEY, ids);
        return;
      }

      ;(has ? apiUnlike(pinId) : apiLike(pinId))
        .then(() => undefined)
        .catch(() => {
          show(has ? "Лайк не убрать — сервер недоступен." : "Лайк не записался.");
          // возвращаем состояние в соответствие с сервером
          apiLikes()
            .then((server) => setLiked(toState(server)))
            .catch(() => undefined);
        });
    },
    [liked, user, show],
  );

  const value = useMemo(() => ({ isLiked, toggle }), [isLiked, toggle]);

  return <LikesContext.Provider value={value}>{children}</LikesContext.Provider>;
}

export function useLikes(): LikesContextValue {
  const ctx = useContext(LikesContext);
  if (!ctx) throw new Error("useLikes must be used inside LikesProvider");
  return ctx;
}
