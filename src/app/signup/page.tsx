"use client";

// Регистрация с явным согласием на обработку персональных данных (152-ФЗ).
// Факт согласия логирует сервер: consent_log (user_id, версия документа, UA).

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiRegister } from "@/lib/api/auth";
import { isStatus } from "@/lib/api/http";
import { AuthError, AuthShell, AuthSubmit } from "@/components/auth/AuthShell";
import { EmailCodeStep } from "@/components/auth/EmailCodeStep";
import { WbChatVerifyStep } from "@/components/auth/WbChatVerifyStep";
import { WbChatLogo } from "@/components/ui/WbChatLogo";
import { useAuthFlow } from "@/components/auth/useAuthFlow";
import { track } from "@/lib/track";
import { Field } from "@/components/ui/Field";
import { resetOnboarding } from "@/lib/onboarding";

// ?next= — вернуться на страницу подтверждения QR: телефон мог прийти сюда,
// потому что на нём ещё нет аккаунта. Читаем в момент перехода, а не в
// эффекте: значение нужно только в обработчике (там window уже есть).
// Только внутренние пути: «//evil.com» браузер понял бы как чужой сайт.
function afterSignup(): string {
  const raw = new URLSearchParams(window.location.search).get("next");
  return raw && raw.startsWith("/") && !raw.startsWith("//") ? raw : "/boards?welcome=1";
}

export default function SignupPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [consent, setConsent] = useState(false);
  // адрес, на который ушёл код: пока он задан, показываем второй шаг
  const [pendingEmail, setPendingEmail] = useState<string | null>(null);
  // второй шаг: подтверждение кодом из письма ИЛИ активация через WB Chat-бота.
  // Режим выбираем по ответу сервера: если бот включён — через чат как основной
  // путь, если выключен — сразу код из письма (иначе кнопка ведёт в 503).
  const [wbChatMode, setWbChatMode] = useState(false);
  const { busy, error, start, finish, fail, stop } = useAuthFlow();

  // Событие было объявлено с самого начала и ниоткуда не вызывалось: без него
  // не видно, сколько людей дошло до формы и отвалилось на ней.
  useEffect(() => {
    track.signupOpen();
  }, []);

  const signUp = async (e: React.FormEvent) => {
    e.preventDefault();
    start();
    if (!consent) {
      // fail, а не setError: кнопка не должна залипать disabled после отказа
      fail("Без согласия на обработку персональных данных регистрация невозможна.");
      return;
    }
    try {
      // Сессии ещё нет: сервер завёл аккаунт и отправил код на почту.
      // Дальше — ввод кода; только он подтверждает, что адрес действительно
      // принадлежит человеку, и лишь тогда выдаётся кука.
      const result = await apiRegister({
        email,
        password,
        displayName: displayName.trim(),
        consent,
      });
      // Подтверждение почты отключено на сервере: сессия уже выдана —
      // шага с кодом нет, сразу идём дальше как после ввода кода.
      if (!result.verificationRequired) {
        await complete();
        return;
      }
      stop();
      setWbChatMode(Boolean(result.wbchatEnabled));
      setPendingEmail(result.email);
    } catch (err) {
      fail(
        isStatus(err, 409)
          ? "Такой email уже зарегистрирован."
          : isStatus(err, 503)
            ? "Отправка писем временно недоступна. Попробуйте позже."
            : isStatus(err, 429)
              ? "Слишком много попыток регистрации. Подождите несколько минут."
              : isStatus(err, 400)
                ? "Проверьте данные: корректный email, пароль от 8 символов, согласие на обработку данных."
                : "Сервер регистрации недоступен. Попробуйте позже.",
      );
    }
  };

  // Код верный: новый аккаунт проходит вступление и подсказки заново — на
  // устройстве могли остаться флаги гостя, а человеку нужно увидеть, что тут есть.
  const complete = async () => {
    resetOnboarding();
    window.dispatchEvent(new Event("pinly:onboarding:reset"));
    // не в ленту чужих картинок, а к своим доскам — там объяснение, что
    // показывать заказчику
    await finish(afterSignup());
  };

  return (
    <AuthShell
      title={pendingEmail ? "Проверьте почту" : "Регистрация"}
      question="Уже есть аккаунт?"
      href="/login"
      linkLabel="Войти"
    >
      {pendingEmail ? (
        wbChatMode ? (
          <WbChatVerifyStep
            email={pendingEmail}
            password={password}
            onVerified={complete}
            onBack={() => setWbChatMode(false)}
          />
        ) : (
          <>
            <EmailCodeStep
              email={pendingEmail}
              intro="Мы отправили шестизначный код на"
              onVerified={complete}
              onBack={() => setPendingEmail(null)}
            />
            <div className="mt-4 flex items-center gap-3 text-xs text-muted">
              <span className="h-px flex-1 bg-border-soft" />
              или подтвердите через WB Chat
              <span className="h-px flex-1 bg-border-soft" />
            </div>
            <button
              type="button"
              onClick={() => setWbChatMode(true)}
              className="mt-2 inline-flex w-full min-h-11 items-center justify-center gap-2 rounded-full border border-border-soft px-5 text-sm font-semibold hover:bg-surface-hover"
            >
              <WbChatLogo size={24} className="h-6 w-6 shrink-0" />
              Активировать аккаунт через WB Chat
            </button>
          </>
        )
      ) : (
        <form onSubmit={signUp} className="mt-8 space-y-4">
        <Field
          label="Имя"
          autoComplete="nickname"
          value={displayName}
          onChange={setDisplayName}
          hint="Как вас показывать в ленте и комментариях"
        />
        <Field
          label="Email"
          type="email"
          autoComplete="email"
          required
          value={email}
          onChange={setEmail}
        />
        <Field
          label="Пароль"
          type="password"
          autoComplete="new-password"
          required
          minLength={8}
          value={password}
          onChange={setPassword}
          hint="Минимум 8 символов"
        />

        <label className="flex items-start gap-3 rounded-2xl bg-surface-card p-4 text-sm leading-relaxed text-muted">
          <input
            type="checkbox"
            checked={consent}
            onChange={(e) => setConsent(e.target.checked)}
            className="mt-1 h-4 w-4 shrink-0 accent-accent"
          />
          <span>
            Я даю согласие на обработку моих персональных данных (email, имя и публикуемое мной содержимое), в том числе на передачу их обработчикам, перечисленным в Политике, включая трансграничную передачу, в соответствии с{" "}
            <Link
              href="/privacy"
              target="_blank"
              rel="noopener noreferrer"
              className="font-semibold text-accent-strong hover:underline"
            >
              Политикой конфиденциальности
            </Link>{" "}
            и принимаю{" "}
            <Link
              href="/terms"
              target="_blank"
              rel="noopener noreferrer"
              className="font-semibold text-accent-strong hover:underline"
            >
              Пользовательское соглашение
            </Link>{" "}
            в соответствии с Федеральным законом №152-ФЗ «О персональных данных».
          </span>
        </label>

          <AuthError message={error} />
          <AuthSubmit busy={busy} label="Зарегистрироваться" busyLabel="Создаём аккаунт…" />
        </form>
      )}
    </AuthShell>
  );
}
