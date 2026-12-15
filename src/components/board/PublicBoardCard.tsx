"use client";

// Превью чужой доски: коллаж из трёх пинов + название. Используется на
// публичном профиле и во вкладке «Подписки».

import Link from "next/link";
import type { PublicBoard } from "@/lib/api/boards";
import { pinCountLabel, boardPinCount } from "@/lib/plural";
import { IconPin } from "@/components/ui/Icons";
import { PinImage } from "@/components/feed/PinCard";

export function PublicBoardCard({
  board,
  className = "",
}: {
  board: PublicBoard;
  /** Дополнительный класс: на профиле карточка получает профильный подъём. */
  className?: string;
}) {
  const preview = board.pins.slice(0, 3);
  return (
    <li>
      <Link
        href={`/board/${board.id}`}
        className={`block rounded-2xl bg-surface-card p-4 hover:bg-surface-hover ${className}`}
      >
        <div className="flex aspect-[3/2] w-full overflow-hidden rounded-xl bg-surface">
          {preview.length === 0 ? (
            <div className="grid w-full place-items-center text-muted">
              <IconPin size={28} />
            </div>
          ) : (
            <div className="flex h-full w-full">
              {preview.map((pin) => (
                <PinImage
                  key={pin.id}
                  pin={pin}
                  sizes="(max-width: 640px) 45vw, (max-width: 1024px) 28vw, 18vw"
                  wrapperClassName="w-1/3 h-full rounded-none"
                  className="h-full w-full rounded-none object-cover"
                />
              ))}
              {preview.length < 3 &&
                Array.from({ length: 3 - preview.length }).map((_, i) => (
                  <div key={i} className="h-full w-1/3 bg-surface" />
                ))}
            </div>
          )}
        </div>
        <p className="mt-2 truncate font-semibold">{board.title}</p>
        <p className="text-sm text-muted">{pinCountLabel(boardPinCount(board))}</p>
      </Link>
    </li>
  );
}
