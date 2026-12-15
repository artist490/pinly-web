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
  const [attempt, setAttempt] = useState(0);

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
  }, [attempt]);

  if (error) {
    return (
      <section className="mt-10">
        <h2 className="profile-title">Статистика пинов</h2>
        <div className="profile-board-card mt-4 flex-row items-center justify-between gap-4">
          <p className="text-sm text-muted">{error}</p>
          <button
            type="button"
            onClick={() => {
              setError(null);
              setAttempt((n) => n + 1);
            }}
            className="profile-btn profile-btn-secondary profile-btn-sm"
          >
            Повторить
          </button>
        </div>
      </section>
    );
  }
  if (!stats || stats.pins.length === 0) return null;

  const { totals } = stats;
  const top = stats.pins.slice(0, TOP);

  return (
    <section className="mt-10">
      <h2 className="profile-title">Статистика пинов</h2>
      <p className="mt-2 text-sm text-muted">
        За {countLabel(stats.days, "день", "дня", "дней")} — то, что сделали другие
        пользователи.
      </p>

      <div className="mt-4 grid gap-4 sm:grid-cols-3">
        <div className="profile-stat">
          <span className="profile-stat-value">{totals.views.toLocaleString("ru-RU")}</span>
          <span className="profile-stat-label">
            {countLabel(totals.views, "просмотр", "просмотра", "просмотров")}
          </span>
        </div>
        <div className="profile-stat">
          <span className="profile-stat-value">{totals.saves.toLocaleString("ru-RU")}</span>
          <span className="profile-stat-label">
            {countLabel(totals.saves, "сохранение", "сохранения", "сохранений")}
          </span>
        </div>
        <div className="profile-stat">
          <span className="profile-stat-value">{totals.slides.toLocaleString("ru-RU")}</span>
          <span className="profile-stat-label">
            {countLabel(totals.slides, "листание", "листания", "листаний")}
          </span>
        </div>
      </div>

      <ul className="mt-4 divide-y divide-border-soft overflow-hidden rounded-2xl bg-surface-card">
        {top.map((pin) => (
          <li key={pin.id} className="flex items-center gap-4 px-4 py-3 text-sm">
            <Link
              href={`/pin/${pin.id}`}
              className="min-w-0 flex-1 truncate font-semibold hover:text-accent-strong"
            >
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
