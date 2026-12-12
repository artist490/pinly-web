"use client";

// Система: состояние окружения без секретов (ключи — только фактом
// «задан/не задан»), хранилище, миграции и журнал действий администратора.

import { useEffect, useState } from "react";
import { apiAdminAudit, apiAdminSystem, type AdminAuditEntry, type AdminSystem } from "@/lib/api/admin";
import { AdminShell } from "@/components/admin/AdminShell";
import { Badge, EmptyState, ErrorBanner, fmtBytes, fmtDate, relativeTime } from "@/components/admin/ui";

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-soft py-3 last:border-0">
      <span className="text-sm text-muted">{label}</span>
      <span className="text-sm font-semibold">{children}</span>
    </div>
  );
}

function YesNo({ value, okLabel = "задан", badLabel = "не задан" }: { value: boolean; okLabel?: string; badLabel?: string }) {
  return value ? <Badge tone="accent">{okLabel}</Badge> : <Badge tone="danger">{badLabel}</Badge>;
}

export default function AdminSystemPage() {
  const [system, setSystem] = useState<AdminSystem | null>(null);
  const [audit, setAudit] = useState<AdminAuditEntry[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    apiAdminSystem(controller.signal)
      .then(setSystem)
      .catch(() => setError("Не удалось загрузить состояние системы."));
    apiAdminAudit(controller.signal)
      .then(setAudit)
      .catch(() => undefined);
    return () => controller.abort();
  }, []);

  return (
    <AdminShell section="system">
      <ErrorBanner text={error} />
      {!system && !error && <p className="text-sm text-muted">Загрузка…</p>}

      {system && (
        <div className="grid gap-8 lg:grid-cols-2">
          <section aria-label="Окружение" className="rounded-2xl bg-surface-card px-4 py-2">
            <h2 className="pt-3 text-lg font-bold">Окружение</h2>
            <Row label="Режим (PINLY_ENV)">{system.env}</Row>
            <Row label="Владелец сайта задан"><YesNo value={system.ownerConfigured} /></Row>
            <Row label="Почта: транспорт">{system.mail.transport}</Row>
            <Row label="Почта: Brevo настроен"><YesNo value={system.mail.configured} /></Row>
            <Row label="Подтверждение почты при регистрации">
              {system.mail.verificationRequired ? <Badge tone="accent">требуется</Badge> : <Badge tone="danger">пропускается</Badge>}
            </Row>
            <Row label="Эмбеддинги">
              {system.embeddings.enabled ? (
                <span>
                  {system.embeddings.model} · {system.embeddings.dimensions} · векторов: {system.embeddings.vectors}
                </span>
              ) : (
                <Badge tone="danger">выключены</Badge>
              )}
            </Row>
            <Row label="Nemotron (авто-модерация и alt)"><YesNo value={system.nemotron.enabled} okLabel="включён" badLabel="выключен" /></Row>
            <Row label="Фоновые задачи">
              {system.jobs.enabled ? (system.jobs.inline ? "inline (тесты)" : "воркер") : <Badge tone="danger">выключены</Badge>}
            </Row>
            <Row label="Rate-limit отключён">
              {system.rateLimitDisabled ? <Badge tone="danger">да</Badge> : "нет"}
            </Row>
            <Row label="Миграции применено">{system.migrations}</Row>
          </section>

          <section aria-label="Хранилище" className="rounded-2xl bg-surface-card px-4 py-2">
            <h2 className="pt-3 text-lg font-bold">Хранилище</h2>
            <Row label="Каталог данных">{system.storage.dataDir}</Row>
            <Row label="База данных">{fmtBytes(system.storage.dbBytes)}</Row>
            <Row label="Загрузки">{`${system.storage.uploadsCount} файлов · ${fmtBytes(system.storage.uploadsBytes)}`}</Row>
            <Row label="Кэш (.cache)">{fmtBytes(system.storage.cacheBytes)}</Row>
            <Row label="Задачи по статусам">
              {Object.entries(system.jobs.byStatus).length === 0
                ? "—"
                : Object.entries(system.jobs.byStatus)
                    .map(([k, v]) => `${k}: ${v}`)
                    .join(" · ")}
            </Row>
          </section>

          <section aria-label="Журнал действий администратора" className="lg:col-span-2">
            <h2 className="text-lg font-bold">Журнал действий администратора</h2>
            {audit.length === 0 ? (
              <EmptyState text="Действий пока не было." />
            ) : (
              <ul className="mt-4 space-y-2">
                {audit.map((entry) => (
                  <li key={entry.id} className="flex flex-wrap items-center gap-3 rounded-2xl bg-surface-card px-4 py-3 text-sm">
                    <Badge>{entry.action}</Badge>
                    <span className="min-w-0 flex-1 truncate">
                      {entry.targetType}: {entry.targetId}
                      {entry.detail ? <span className="text-muted"> · {entry.detail}</span> : null}
                    </span>
                    <span className="text-xs text-muted">
                      {entry.actorEmail} · {relativeTime(entry.createdAt)} ({fmtDate(entry.createdAt)})
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}
    </AdminShell>
  );
}
