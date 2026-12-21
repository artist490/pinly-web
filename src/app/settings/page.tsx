"use client";

// Настройки аккаунта в одном месте: уведомления, пароль, выгрузка данных,
// удаление. Раньше пароль и удаление были спрятаны в профиле, а настроек
// уведомлений не было вовсе.
//
// Гейт как на /notifications: готовность сессии → панель входа. Это не
// защита (её держит бэкенд), а экономия клика и честное объяснение.

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  apiNotificationPrefs,
  apiSetNotificationPrefs,
  type NotificationPrefs,
} from "@/lib/api/notifications";
import { apiDeleteAccount, apiExportData } from "@/lib/api/auth";
import { useUser } from "@/lib/state/session";
import { useToast } from "@/components/ui/Toast";
import { PasswordForm } from "@/components/profile/PasswordForm";
import { DeleteAccountDialog } from "@/components/profile/DeleteAccountDialog";
import { Section } from "@/components/settings/Section";
import { SnowSettings } from "@/components/settings/SnowSettings";
import { WbChatSettings } from "@/components/settings/WbChatSettings";
import { SearchHistorySettings } from "@/components/settings/SearchHistorySettings";
import { WbChatLogo } from "@/components/ui/WbChatLogo";
import { SignInGate } from "@/components/ui/SignInGate";

// Подписи для типов уведомлений. Порядок — от частых к редким; сервер
// присылает словарь, неизвестные типы просто не рисуются.
const TYPE_LABELS: Array<{ type: string; label: string; hint: string }> = [
  { type: "like", label: "Лайки пинов", hint: "кто-то лайкнул ваш пин" },
  { type: "save", label: "Сохранения на доски", hint: "ваш пин сохранили" },
  { type: "comment", label: "Комментарии", hint: "комментарий под вашим пином" },
  { type: "reply", label: "Ответы на комментарии", hint: "ответили на ваш комментарий" },
  { type: "comment_like", label: "Лайки комментариев", hint: "оценили ваш комментарий" },
  { type: "follow", label: "Подписки", hint: "на вас подписались" },
  { type: "inspired", label: "Реакция «Вдохновило»", hint: "ваш пин вдохновил" },
  { type: "useful", label: "Реакция «Полезно»", hint: "ваш пин отметили полезным" },
  { type: "want", label: "Реакция «Хочу повторить»", hint: "хотят повторить ваш пин" },
  { type: "mention", label: "Упоминания", hint: "упомянули в комментарии" },
  { type: "board_post", label: "Новые подборки", hint: "подписка опубликовала подборку" },
  { type: "board_invite", label: "Соавторы досок", hint: "пригласили в соавторы" },
  { type: "group_pin", label: "Пины в ваших группах", hint: "в вашу группу добавили пин" },
  { type: "group_poster", label: "Права в группах", hint: "выдали право публиковать" },
  { type: "pin_published", label: "Публикация пинов", hint: "пин прошёл проверку и опубликован" },
  { type: "pin_rejected", label: "Отклонение пинов", hint: "пин не прошёл цензуру" },
  { type: "digest", label: "Дайджест на почту", hint: "раз в неделю: новое у ваших подписок" },
];

function NotificationSettings() {
  const { show } = useToast();
  const [prefs, setPrefs] = useState<NotificationPrefs | null>(null);
  const [failed, setFailed] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    apiNotificationPrefs(controller.signal)
      .then(setPrefs)
      .catch((err: unknown) => {
        // Отмена — это не сбой: StrictMode в dev монтирует эффект дважды и
        // обрывает первый запрос. Без этой проверки «недоступно» залипало бы
        // навсегда, хотя второй запрос уже принёс данные.
        if ((err as Error)?.name === "AbortError") return;
        setFailed(true);
      });
    return () => controller.abort();
  }, []);

  const toggle = async (type: string) => {
    if (!prefs) return;
    const next = { ...prefs, [type]: !prefs[type] };
    // Оптимистично: переключатель не должен ждать сети.
    setPrefs(next);
    setSaving(true);
    try {
      setPrefs(await apiSetNotificationPrefs({ [type]: next[type] }));
    } catch {
      // Откат к серверному состоянию — иначе интерфейс врёт о настройке.
      setPrefs(prefs);
      show("Настройка не сохранилась.");
    } finally {
      setSaving(false);
    }
  };

  if (failed) {
    return <p className="text-sm text-muted">Настройки недоступны: сервер не отвечает.</p>;
  }
  if (!prefs) {
    return <p className="text-sm text-muted">Загрузка…</p>;
  }

  return (
    <ul className="divide-y divide-border-soft">
      {TYPE_LABELS.filter((item) => item.type in prefs).map((item) => {
        const on = prefs[item.type];
        return (
          <li key={item.type} className="flex items-center justify-between gap-4 py-3">
            <div className="min-w-0">
              <p className="text-sm font-semibold">{item.label}</p>
              <p className="text-xs text-muted">{item.hint}</p>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={on}
              aria-label={item.label}
              disabled={saving}
              onClick={() => void toggle(item.type)}
              className={`relative h-6 w-11 shrink-0 rounded-full transition-colors disabled:opacity-60 ${
                on ? "bg-accent-fill" : "bg-surface-hover"
              }`}
            >
              <span
                className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all ${
                  on ? "left-[22px]" : "left-0.5"
                }`}
              />
            </button>
          </li>
        );
      })}
    </ul>
  );
}

function DeleteAccount() {
  const { show } = useToast();
  const { signOut } = useUser();
  const [open, setOpen] = useState(false);
  const router = useRouter();

  const confirm = async (password: string) => {
    try {
      await apiDeleteAccount(password);
      // Сбрасываем локального пользователя, иначе шапка покажет удалённый аккаунт.
      await signOut();
      show("Аккаунт удалён.");
      router.push("/");
      router.refresh();
    } catch (err) {
      // Диалог сам покажет текст ошибки и останется открытым.
      throw err;
    }
  };

  return (
    <>
      <p className="text-sm text-muted">
        Пины, доски, комментарии и лайки стираются вместе с аккаунтом. Отменить нельзя.
      </p>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="mt-3 min-h-11 rounded-full border border-danger px-5 text-sm font-semibold text-danger hover:bg-danger/10"
      >
        Удалить аккаунт
      </button>
      <DeleteAccountDialog open={open} onCancel={() => setOpen(false)} onConfirm={confirm} />
    </>
  );
}

function ExportData() {
  const { show } = useToast();
  const [busy, setBusy] = useState(false);

  const download = async () => {
    setBusy(true);
    try {
      await apiExportData();
      show("Файл с вашими данными скачан.");
    } catch {
      show("Не удалось выгрузить данные.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <p className="text-sm text-muted">
        Скачать всё, что вы создали: профиль, пины, доски, комментарии, лайки,
        подписки — одним файлом JSON.
      </p>
      <button
        type="button"
        onClick={() => void download()}
        disabled={busy}
        className="mt-3 min-h-11 rounded-full bg-foreground px-5 text-sm font-semibold text-background hover:opacity-90 disabled:opacity-50"
      >
        {busy ? "Готовим файл…" : "Скачать мои данные"}
      </button>
    </div>
  );
}

export default function SettingsPage() {
  const { user, ready, enabled } = useUser();

  if (!ready) {
    return <p className="py-20 text-center text-sm text-muted">Загрузка…</p>;
  }

  if (!enabled || !user) {
    return (
      <SignInGate
        title="Настройки — для своих"
        hint="Войдите, чтобы менять уведомления и данные аккаунта."
      />
    );
  }

  return (
    <div className="mx-auto w-full max-w-shell px-4 py-8">
      <h1 className="text-2xl font-extrabold sm:text-3xl">Настройки</h1>
      <p className="mt-2 text-sm text-muted">
        {user.displayName} · {user.email}
      </p>

      <div className="mt-6 space-y-5">
        <Section
          title="Уведомления"
          description="Выключенный тип не создаётся вовсе: колокольчик не покажет его и письмо не уйдёт."
        >
          <NotificationSettings />
        </Section>

        <Section
          title="WB Chat"
          description="Уведомления в мессенджере WB Chat: привязка по одноразовому коду."
          icon={<WbChatLogo size={24} className="h-6 w-6 shrink-0" />}
        >
          <WbChatSettings />
        </Section>

        <Section
          title="История поиска"
          description="Запросы и векторы фото, по которым подбирается ваша лента. Можно удалить отдельный запрос или всю историю."
        >
          <SearchHistorySettings />
        </Section>

        <Section
          title="Пароль"
          description="После смены все прежние сессии гасятся — включая текущую."
        >
          <PasswordForm email={user.email} />
        </Section>

        {/* Секция «Оформление» скрывается сама вне новогоднего окна: в
            остальное время страница выглядит как прежде. */}
        <SnowSettings />

        <Section title="Мои данные">
          <ExportData />
        </Section>

        <Section title="Удаление аккаунта">
          <DeleteAccount />
        </Section>

        <p className="text-center text-sm text-muted">
          <Link href={`/profile/${user.id}`} className="font-semibold text-accent-strong hover:underline">
            Перейти в профиль
          </Link>
        </p>
      </div>
    </div>
  );
}
