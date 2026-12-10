# Pinly AI Bot — Telegram-бот для общения с ИИ

Стек: **Bun** (рантайм) + **grammY** (Telegram) + **OpenAI API** (модель).

## Быстрый старт

```bash
cd "bot tg"

# 1. Установить зависимости
bun install

# 2. Создать файл с секретами
copy .env.example .env   # Windows
# или: cp .env.example .env (Linux/macOS)

# 3. Запустить
bun run dev   # авто-перезагрузка при изменении кода
bun start     # production-режим
```

## Настройка токенов

1. **Telegram**: найди в Telegram @BotFather → `/newbot` → скопируй токен → вставь в `.env` (`TELEGRAM_BOT_TOKEN`).
2. **OpenAI**: dashboard.openai.com/api-keys → создай ключ → вставь в `.env` (`OPENAI_API_KEY`).
3. Модель меняется переменной `OPENAI_MODEL` (по умолчанию `gpt-4o-mini`).

## Что умеет бот

- `/start` — приветствие и очистка истории;
- `/new` / `/reset` — начать диалог с чистого листа;
- Помнит контекст диалога (последние 6 пар сообщений) в оперативной памяти;
- Показывает «бот печатает…» (`replyWithChatAction('typing')`) пока ИИ думает;
- Не падает при ошибках OpenAI (недоступен API, ошибка ключа, лимиты) — сообщает пользователю;
- Отвечает только в личных сообщениях;
- Все секреты только через `.env` (Bun подгружает его автоматически, `dotenv` не нужен).

## Важные ограничения

- Память — в оперативке: при перезапуске истории диалогов сбрасываются. Для постоянной памяти нужен Redis/DB.
- Ответы не стримятся: бот отвечает одним сообщением целиком. Для стриминга — `stream: true` + chunk-обработка.

## Использованные источники (дата проверки: 07.12.2026)

- Документация grammY (установка, `bot.command`, контекст, `bot.start`): <https://grammy.dev/getting-started> и <https://grammy.dev/guide/>
- Bun: переменные окружения (`Bun.env`, авто-загрузка `.env`), запуск `.ts` без сборки, `bun --watch`, `bun install`: <https://bun.sh/docs/runtime/env>
- Актуальная версия grammY (npm-реестр): 1.48.0 — <https://www.npmjs.com/package/grammy>
- OpenAI Chat Completions API (endpoint, заголовки `Authorization: Bearer`, формат `messages`, коды ошибок 401/429/500): <https://developers.openai.com/api/reference/resources/chat>
- DeepSeek и Gemini не использовались: документация DeepSeek по времени проверки отдавала 404.
