"use client";

// Кто сохранил пин: стопка аватаров и число сохранивших. Только публичные
// доски и уникальные пользователи — счётчик отдаёт бэкенд.

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiPinSavers, type PinSavers } from "@/lib/api/social";
import { countLabel } from "@/lib/plural";
import { Avatar } from "@/components/ui/Avatar";

const MAX_AVATARS = 8;

export function SaversRow({ pinId }: { pinId: string }) {
  const [data, setData] = useState<PinSavers | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    apiPinSavers(pinId, controller.signal)
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [pinId]);

  if (!data || data.count <= 0) return null;

  return (
    <div className="mt-3 flex flex-wrap items-center gap-2 text-[13px] text-muted">
      {data.users.length > 0 && (
        <div className="flex -space-x-2">
          {data.users.slice(0, MAX_AVATARS).map((u) => (
            <Link
              key={u.id}
              href={`/profile/${u.id}`}
              title={u.name}
              aria-label={u.name}
              className="rounded-full ring-2 ring-background transition-opacity hover:opacity-90"
            >
              <Avatar name={u.name} url={u.avatarUrl} size={24} />
            </Link>
          ))}
        </div>
      )}
      <span>Сохранили {countLabel(data.count, "человек", "человека", "человек")}</span>
    </div>
  );
}
