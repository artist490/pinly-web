"use client";

// Цифры по своим пинам: сколько раз открыли, сохранили и дочитали слайды.
// Свои действия бэкенд не считает, поэтому здесь только то, что сделали другие.

import Link from "next/link";
import { useEffect, useState } from "react";
import { countLabel } from "@/lib/plural";

type Stats = {
  days: number;
  totals: { views: number; saves: number; slides: number };
  pins: { id: string; title: string; views: number; saves: number; slides: number }[];
};

const TOP = 10;

export function AuthorStats() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/ev/author?days=30", { signal: controller.signal })
      .then((res) => {
        if (!res.ok) throw new Error(String(res.status));
        return res.json();
      })
      .then((data: Stats) => setStats(data))
      .catch((err: Error) => {
        if (err.name !== "AbortError") setError("Цифры не загрузились.");
      });
    return () => controller.abort();
  }, []);

  if (error) return <p className="mt-3 text-sm text-danger">{error}</p>;
  if (!stats || stats.pins.length === 0) return null;

  const { totals } = stats;
  const top = stats.pins.slice(0, TOP);

  return (
    <section className="mt-10">
      <h2 className="text-lg font-bold">Статистика пинов</h2>
      <p className="mt-2 text-sm">
        За {countLabel(stats.days, "день", "дня", "дней")}: {countLabel(totals.views, "просмотр", "просмотра", "просмотров")},{" "}
        {countLabel(totals.saves, "сохранение", "сохранения", "сохранений")},{" "}
        {countLabel(totals.slides, "листание", "листания", "листаний")}.
      </p>

      <ul className="mt-4 divide-y divide-black/5 rounded-2xl bg-surface-card">
        {top.map((pin) => (
          <li key={pin.id} className="flex items-center gap-4 px-4 py-3 text-sm">
            <Link href={`/pin/${pin.id}`} className="min-w-0 flex-1 truncate font-semibold hover:underline">
              {pin.title}
            </Link>
            <span className="shrink-0 text-muted">{pin.views} просм.</span>
            <span className="shrink-0 text-muted">{pin.saves} сохр.</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
