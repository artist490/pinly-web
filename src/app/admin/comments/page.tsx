"use client";

// Комментарии: поиск по тексту и удаление (с ответами и лайками — тот же
// каскад, что у обычного удаления комментария).

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiAdminCommentDelete, apiAdminComments, type AdminComment } from "@/lib/api/admin";
import { AdminShell } from "@/components/admin/AdminShell";
import { ActionButton, EmptyState, ErrorBanner, Pager, SearchBar, fmtDate } from "@/components/admin/ui";
import { ConfirmDialog } from "@/components/ui/Confirm";

const PAGE_SIZE = 50;

export default function AdminCommentsPage() {
  const [comments, setComments] = useState<AdminComment[]>([]);
  const [total, setTotal] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const [confirmDelete, setConfirmDelete] = useState<AdminComment | null>(null);

  useEffect(() => {
    // Загрузка запускается в эффекте, а состояние меняется только в
    // промис-колбэках: синхронный setState внутри эффекта — лишний рендер
    // и ошибка react-hooks/set-state-in-effect.
    const controller = new AbortController();
    apiAdminComments({ q, limit: PAGE_SIZE, offset }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setComments(res.items);
        setTotal(res.total);
        setError(null);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("Не удалось загрузить комментарии.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoaded(true);
      });
    return () => controller.abort();
  }, [q, offset]);

  const act = async (comment: AdminComment) => {
    if (busyId) return;
    setBusyId(comment.id);
    setError(null);
    try {
      await apiAdminCommentDelete(comment.id);
      setComments((prev) => prev.filter((c) => c.id !== comment.id));
      setTotal((t) => Math.max(0, t - 1));
    } catch {
      setError("Не удалось удалить комментарий — обновите список и попробуйте ещё раз.");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <AdminShell section="comments">
      <SearchBar value={q} onChange={(v) => { setQ(v); setOffset(0); }} placeholder="Поиск по тексту комментария" />

      <ErrorBanner text={error} />
      {!loaded && <p className="mt-8 text-sm text-muted">Загрузка…</p>}
      {loaded && comments.length === 0 && <EmptyState text="Комментариев не найдено." />}

      <ul className="mt-6 space-y-3">
        {comments.map((comment) => (
          <li key={comment.id} className="flex flex-wrap items-start gap-3 rounded-2xl bg-surface-card px-4 py-3">
            <div className="min-w-0 flex-1">
              <p className="text-sm">{comment.text}</p>
              <p className="mt-1 text-xs text-muted">
                {comment.author.name}
                {comment.author.email ? ` · ${comment.author.email}` : ""} · {fmtDate(comment.createdAt)} ·{" "}
                <Link href={`/pin/${comment.pinId}`} className="hover:text-accent-strong hover:underline">
                  пин
                </Link>
              </p>
            </div>
            <ActionButton danger onClick={() => setConfirmDelete(comment)} disabled={busyId === comment.id}>
              Удалить
            </ActionButton>
          </li>
        ))}
      </ul>

      <Pager total={total} limit={PAGE_SIZE} offset={offset} onChange={setOffset} />

      <ConfirmDialog
        open={confirmDelete !== null}
        title="Удалить комментарий?"
        body={confirmDelete ? `Комментарий будет удалён вместе с ответами и лайками: «${confirmDelete.text.slice(0, 120)}»` : ""}
        confirmLabel="Удалить комментарий"
        onConfirm={() => {
          if (confirmDelete) void act(confirmDelete);
          setConfirmDelete(null);
        }}
        onCancel={() => setConfirmDelete(null)}
      />
    </AdminShell>
  );
}
