/**
 * Telegram-бот для общения с ИИ (grammY + Bun + OpenAI-совместимый шлюз crowllm).
 * Память о диалогах — в оперативной памяти (Map), теряется при перезапуске.
 * Агентный слой: модель может запросить SEARCH / FETCH / CALC, бот сам
 * выполняет инструмент и возвращает результат в контекст (см. src/tools.ts).
 */

declare module "bun" {
  interface Env {
    TELEGRAM_BOT_TOKEN: string;
    OPENAI_API_KEY: string;
    OPENAI_MODEL?: string;
    OPENAI_MAX_TOKENS?: string;
    OPENAI_CHAT_URL?: string;
  }
}

import { Bot } from "grammy";

/** Урезанная структурная типизация контекста сообщения — нам не нужны full-TDE типы grammY. */
type LiveMessage = { message_id: number };

type TextChatCtx = {
  chat: { id: number; type: string };
  reply(text: string): Promise<unknown>;
};
import {
  calculate,
  fetchPageText,
  parseAgentDirective,
  runWebSearch,
  type AgentDirective,
} from "./tools";

// ---------- Конфигурация (Bun сам загрузит значения из .env) ----------
const TELEGRAM_TOKEN = Bun.env.TELEGRAM_BOT_TOKEN;
const OPENAI_API_KEY = Bun.env.OPENAI_API_KEY;
const OPENAI_MODEL = Bun.env.OPENAI_MODEL ?? "gpt-4o-mini";
const OPENAI_CHAT_URL = Bun.env.OPENAI_CHAT_URL ?? "https://api.openai.com/v1/chat/completions";
const OPENAI_MAX_TOKENS = Number(Bun.env.OPENAI_MAX_TOKENS ?? 2000);

if (!TELEGRAM_TOKEN) throw new Error("TELEGRAM_BOT_TOKEN не задан в .env");
if (!OPENAI_API_KEY) throw new Error("OPENAI_API_KEY не задан в .env");

const bot = new Bot(TELEGRAM_TOKEN);

// ---------- Системный промпт + протокол инструментов ----------
const SYSTEM_PROMPT = [
  "Ты — дружелюбный ИИ-ассистент Telegram-бота.",
  "Отвечай чётко и по существу, на языке пользователя (русский или английский).",
  "НЕ добавляй в начало ответа префиксы вроде «[Crow]:» или «[Автобот:».",
  "Короткие ответы: 3–7 предложений.",
].join(" ");

// Шлюз crowllm не поддерживает structured tool_calls (проверено),
// поэтому работаем текстовым протоколом: модель возвращает ровно одну служебную строку.
const AGENT_PROTOCOL = [
  "У тебя ЕСТЬ инструменты для поиска в интернете и точных вычислений.",
  "Если вопрос требует фактов реального времени (погода, курсы, новости, события) или расчёта — это не повод отказываться.",
  "НЕ пиши «я не могу/не знаю/спросите позже», если для ответа достаточно поиска или вычисления.",
  "Верни РОВНО одну строку в формате:",
  "  SEARCH|||короткий запрос для поиска в интернете",
  "  FETCH|||полный URL страницы для чтения",
  "  CALC|||выражение (только цифры и операторы +-*/().%^)",
  "Строка занимает ВЕСЬ ответ: без основной фразы-добавки, без Markdown-блоков, без перевода строки.",
  "После этого бот выполнит инструмент и пришлёт результат — дальше ответь пользователю.",
  "Если инструмент не сработал, бот пришлёт ошибку — тогда уже можно ответить текстом.",
].join("\n");

const AGENT_EXAMPLE = [
  "Примеры:",
  "Вопрос: Какая сейчас погода в Волгограде?",
  "Ответ: SEARCH|||погода в Волгограде прямо сейчас",
  "",
  "Вопрос: вычисли 438217 умножить на 619",
  "Ответ: CALC|||438217*619",
  "",
  "Вопрос: расскажи подробно про Bun runtime и ссылка на официальный сайт",
  "Ответ: FETCH|||https://bun.sh/docs",
].join("\n");

// Если модель упорно не пользуется протоколом, автодогон по ключевикам вопроса:
// типичные «интернет-факты», требующие поиска вне зависимости от её желания.
const NEEDS_INFO_RE =
  /погод|температур|курс (валют|бирж|доллар|евро|рубля?)|новост|событи|результат (матч|гонк|сч)\b|матч|расписан|сегодня|на выходных|кто выиграл|стоимост|сколько (стоит|стоимость)|обновлен|вышел (фильм|игр|обновлен)|выходи|последнии/i;

const CALC_LIKE_RE = /\b(вычисл|перемнож|умножь|раздели|вынеси|возведи)\b/i;

const DIRECTIVE_LABEL: Record<AgentDirective["kind"], string> = {
  SEARCH: "поиск в интернете",
  FETCH: "чтение страницы",
  CALC: "расчёт",
};

// ---------- Параметры диалога ----------
const REQUEST_TIMEOUT_MS = 180_000; // бесплатный шлюз может думать пару минут со стримом
const MAX_AGENTS_STEPS = 4; // сколько раз подряд модель может запросить инструменты

interface ChatMessage {
  role: "system" | "user" | "assistant";
  content: string;
}

const histories = new Map<string, ChatMessage[]>();
const MAX_HISTORY_MESSAGES = 12;

function saveMessage(chatId: string, role: NonNullable<ChatMessage["role"]>, content: string): void {
  const history = histories.get(chatId) ?? [];
  history.push({ role, content });
  histories.set(chatId, history.slice(-MAX_HISTORY_MESSAGES));
}

function getHistory(chatId: string): ChatMessage[] {
  return histories.get(chatId) ?? [];
}

function resetHistory(chatId: string): void {
  histories.delete(chatId);
}

// ---------- Вызов ИИ (со стримингом) ----------
async function askModel(
  messages: ChatMessage[],
  onChunk: (chunk: string) => void,
): Promise<string> {
  const res = await fetch(OPENAI_CHAT_URL, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${OPENAI_API_KEY}`,
    },
    body: JSON.stringify({
      model: OPENAI_MODEL,
      messages,
      max_completion_tokens: OPENAI_MAX_TOKENS,
      stream: true,
    }),
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });

  if (!res.ok) {
    const details = await res.text();
    throw new Error(`API вернул HTTP ${res.status} (${details.slice(0, 200)})`);
  }

  const reader = res.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      for (const line of buffer.split("\n")) {
        const trimmed = line.trim();
        if (!trimmed.startsWith("data:")) continue;
        const payload = trimmed.slice(5).trim();
        if (payload === "[DONE]") continue;
        try {
          const json = JSON.parse(payload) as {
            choices?: { delta?: { content?: string } }[];
          };
          const delta = json.choices?.[0]?.delta?.content;
          if (typeof delta === "string" && delta.length > 0) onChunk(delta);
        } catch {
          // битый чанк — пропускаем
        }
      }
    }
  } catch (err) {
    if ((err as Error).name !== "TimeoutError") throw err;
    throw new Error("ИИ слишком долго думает (таймаут)");
  }

  return buffer.replace(/\n+/g, "\n").trim();
}

// ---------- Автозамыкающий цикл инструментов ----------
async function runAgent(ctx: TextChatCtx, messages: ChatMessage[]): Promise<string> {
  let live: LiveMessage | null = null;
  let lastShown = "⌛ ИИ думает…";
  let buffer = "";
  let searchAutoUsed = false;

  const show = async (text: string) => {
    if (!live) {
      live = (await ctx.reply(text)) as LiveMessage;
      lastShown = text;
    } else if (text !== lastShown) {
      try {
        await bot.api.editMessageText(ctx.chat.id, live.message_id, text);
        lastShown = text;
      } catch (err) {
        console.warn(`[edit] не смог обновить сообщение: ${String(err)}`);
      }
    }
  };

  const refreshTimer = setInterval(() => {
    if (buffer && buffer !== lastShown) show(buffer); // fire-and-forget; ошибки внутри show
  }, 400);

  try {
    await show("⌛ ИИ думает…");

    for (let step = 0; step <= MAX_AGENTS_STEPS; step++) {
      buffer = await askModel(messages, (chunk) => {
        buffer += chunk;
      });

      const directive = parseAgentDirective(buffer);
      if (!directive) {
        // Автодогон: вопрос явно требует фактов — сами запустим поиск,
        // даже если модель отреклась пользоваться протоколом.
        const userQuery =
          [...messages].reverse().find((m) => m.role === "user")?.content ?? "";
        const needsAutoSearch = !searchAutoUsed && NEEDS_INFO_RE.test(userQuery);
        if (needsAutoSearch) {
          searchAutoUsed = true;
          await show(`🔦 Авто-поиск по твоему вопросу…`);
          try {
            const data = await runWebSearch(userQuery);
            messages.push({
              role: "user",
              content: `Автопоиск по вопросу «${userQuery}» нашёл следующее:\n${data}\n\nСформулируй на основе этих данных ответ пользователю Telegram-бота.`,
            });
          } catch (err) {
            messages.push({
              role: "user",
              content: `Автопоиск не сработал (${err instanceof Error ? err.message : String(err)}). Так или иначе ответь пользователю текстом, но учти, что данных нет.`,
            });
          }
          continue;
        }

        const answer = buffer || "…";
        await show(answer);
        return answer;
      }

      // Модель запросила инструмент: бот выполняет его сам.
      await show(`🔎 ${DIRECTIVE_LABEL[directive.kind]}…`);
      let toolResult: string;
      try {
        toolResult = await executeDirective(directive);
      } catch (err) {
        toolResult = `⚠️ Инструмент не сработал: ${err instanceof Error ? err.message : String(err)}`;
      }

      messages.push({ role: "assistant", content: buffer });
      messages.push({
        role: "user",
        content: `Результат [${directive.kind}]:\n${toolResult}\n\nПродолжай разговор с посетителем Telegram-бота.`,
      });
      buffer = "";
    }

    return (
      "Извини, не смог завершить многошаговый поиск. Попробуй упростить вопрос или разбить его на части."
    );
  } finally {
    clearInterval(refreshTimer);
    // flush хвост, если поток оборвался посередине обновлений
    if (buffer && buffer !== lastShown) show(buffer);
  }
}

// Ошибка AbortSignal.timeout бросает Error с именем TimeoutError
async function executeDirective(directive: AgentDirective): Promise<string> {
  switch (directive.kind) {
    case "SEARCH":
      return runWebSearch(directive.payload);
    case "FETCH":
      return fetchPageText(directive.payload);
    case "CALC":
      return calculate(directive.payload);
  }
}

// ---------- Обработчики ----------

bot.command("start", (ctx) => {
  resetHistory(String(ctx.chat.id));
  return ctx.reply(
    [
      "👋 Привет!",
      "",
      "Я бот-чат с искусственным интеллектом. Просто напиши любой вопрос —",
      "я отвечу, помня контекст нашей беседы.",
      "",
      "К тому же я умею искать в интернете, читать страницы и считать",
      "сложные выражения — просто попроси.",
      "",
      "Команды:",
      "• /start — начало работы (очищает историю)",
      "• /new — начать диалог с чистого листа",
      "• /reset — то же самое",
    ].join("\n"),
  );
});

bot.command(["new", "reset"], (ctx) => {
  resetHistory(String(ctx.chat.id));
  return ctx.reply("🧹 История диалога очищена. Задай первый вопрос!");
});

bot.on("message:text", async (ctx) => {
  if (ctx.chat.type !== "private") {
    return ctx.reply("🤖 Я отвечаю только в личных сообщениях — напиши мне туда.");
  }

  const chatId = String(ctx.chat.id);
  const userText = ctx.message.text.trim();
  if (!userText) return;

  // Индикация загрузки: Telegram покажет «бот печатает…»
  await ctx.replyWithChatAction("typing");

  try {
    saveMessage(chatId, "user", userText);

    const systemPrompt = [SYSTEM_PROMPT, AGENT_PROTOCOL, AGENT_EXAMPLE].join("\n\n");
    const messages: ChatMessage[] = [{ role: "system", content: systemPrompt }, ...getHistory(chatId)];

    const answer = await runAgent(ctx, messages);
    saveMessage(chatId, "assistant", answer);
  } catch (err) {
    // Бот не падает: сообщаем пользователю об ошибке вежливо
    const details = err instanceof Error ? err.message : String(err);
    console.error(`[Ошибка ИИ] чат ${chatId}:`, details);
    await ctx
      .reply(
        `⚠️ К сожалению, я не смог получить ответ от ИИ. ` +
          `Попробуй ещё раз чуть позже. (Подробности: ${details})`,
      )
      .catch(() => {});
  }
});

// Если кто-то написал боту в группу/канал — мягко уводим в личку
bot.on("message", (ctx) => {
  if (ctx.chat.type !== "private") {
    return ctx.reply("💬 Я отвечаю только в личных сообщениях — напиши мне туда.");
  }
});

bot.catch((err) => {
  if (err instanceof Error) {
    console.error("[grammY ошибка]:", err.message);
  }
});

console.log(`Бот запущен. Токен: ${TELEGRAM_TOKEN.slice(0, 12)}... Модель: ${OPENAI_MODEL}`);

bot.start();
