/**
 * Инструменты агента: web-поиск (Bing → fallback DDG-lite), чтение страниц,
 * калькулятор. Вызываются ботом самостоятельно, когда модель возвращает
 * служебный протокол вида SEARCH|||<запрос> / FETCH|||<url> / CALC|||<выражение>.
 *
 * Безопасность: URL-фетч запрещает loopback, RFC1918, link-local и схему
 * file:/ftp:/gopher: — иначе запрос «прочти страницу» может достать внутренности
 * машины, на которой крутится бот.
 */

const SEARCH_MAX_RESULTS = 3;
const FETCH_TIMEOUT_MS = 20_000;
const SEARCH_TIMEOUT_MS = 15_000;

export class ToolError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ToolError";
  }
}

// ---------- Протокол: распознавание служебных инструкций модели ----------

export type AgentDirective = { kind: "SEARCH" | "FETCH" | "CALC"; payload: string };

const DIRECTIVE_RE = /^(SEARCH|FETCH|CALC)\|\|\|(.+)$/is;

/** Извлекает строгою директиву из текста ответа модели, если она там РОВНО одна. */
export function parseAgentDirective(text: string): AgentDirective | null {
  const candidates = [
    text.trim(),
    stripCodeFences(text).trim(),
    stripCodeFences(text).replace(/\s+/g, " ").trim(),
  ];
  for (const candidate of candidates) {
    const m = candidate.match(DIRECTIVE_RE);
    if (m) {
      return { kind: m[1] as AgentDirective["kind"], payload: m[2].trim() };
    }
  }
  return null;
}

function stripCodeFences(text: string): string {
  return text.replace(/```[a-zA-Z0-9_+-]*\s*/g, "").replace(/```/g, "").trim();
}

// ---------- URL-безопасность ----------

function isUnsafeHost(hostname: string): boolean {
  const h = hostname.toLowerCase().replace(/^\[|\]$/g, "");
  if (h === "localhost") return true;
  if (h === "::1" || h.startsWith("fe80:")) return true; // loopback/link-local IPv6
  const ipv4 = h.split(".").map(Number);
  if (ipv4.length === 4 && ipv4.every((n) => !Number.isNaN(n))) {
    const [a, b] = ipv4;
    if (a === 0 || a === 10 || a === 127 || a === 169 && b === 254 || a === 192 && b === 168) {
      return true;
    }
    if (a === 172 && b >= 16 && b <= 31) return true;
  }
  return false;
}

export function validatePublicUrl(rawUrl: string): { ok: true } | { ok: false; reason: string } {
  let url: URL;
  try {
    url = new URL(rawUrl);
  } catch {
    return { ok: false, reason: "невалидный URL" };
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    return { ok: false, reason: `недопустимая схема ${url.protocol}` };
  }
  if (isUnsafeHost(url.hostname)) {
    return { ok: false, reason: "запрещённые адреса (loopback/локальные сети)" };
  }
  return { ok: true };
}

// ---------- Помощники HTML ----------

function decodeEntities(s: string): string {
  return s
    .replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'");
}

// ---------- Калькулятор ----------

const SAFE_EXPR_RE = /^[0-9+\-*/().%\s^]*$/;

export function calculate(expression: string): string {
  const expr = expression.trim();
  if (!expr) throw new ToolError("пустое выражение");
  if (expr.length > 200) throw new ToolError("выражение слишком длинное");
  if (!SAFE_EXPR_RE.test(expr)) throw new ToolError("разрешены только цифры и операторы +-*/().%^");
  try {
    const value = Function(`"use strict"; return (${expr.replace(/\^/g, "**")});`)();
    if (typeof value !== "number" || !Number.isFinite(value)) throw new ToolError("расчёт дал не число");
    return String(Number(value.toPrecision(12)));
  } catch (err) {
    if (err instanceof ToolError) throw err;
    throw new ToolError(`нельзя вычислить: ${expr}`);
  }
}

// ---------- Веб-поиск ----------

async function fetchWithTimeout(url: string, init: RequestInit): Promise<Response> {
  return fetch(url, { ...init, signal: AbortSignal.timeout(SEARCH_TIMEOUT_MS) });
}

interface SearchResult {
  title: string;
  url: string;
  snippet: string;
}

/** Bing RSS (&format=rss) — стабильный XML вместо JS-heavy HTML. */
function parseBingRss(xml: string): SearchResult[] {
  const results: SearchResult[] = [];
  const re = /<item>[\s\S]*?<title>([\s\S]*?)<\/title>[\s\S]*?<link>([\s\S]*?)<\/link>[\s\S]*?<description>([\s\S]*?)<\/description>/g;
  let m: RegExpExecArray | null;
  while (results.length < SEARCH_MAX_RESULTS && (m = re.exec(xml))) {
    results.push({
      title: decodeEntities(m[1].trim()),
      url: decodeEntities(stripTags(m[2]).trim()),
      snippet: decodeEntities(stripTags(m[3]).trim()),
    });
  }
  return results;
}

function parseDdgLite(html: string): SearchResult[] {
  const results: SearchResult[] = [];
  const linkRe = /class="result-link"[^>]*>\s*<a href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/g;
  const snippetRe = /class="result-snippet"[^>]*>([^<]{10,})/g;
  let m: RegExpExecArray | null;
  while (results.length < SEARCH_MAX_RESULTS && (m = linkRe.exec(html))) {
    results.push({ url: decodeEntities(m[1]), title: decodeEntities(stripTags(m[2]).trim()), snippet: "" });
  }
  let s: RegExpExecArray | null;
  let idx = 0;
  while ((s = snippetRe.exec(html)) && idx < results.length) {
    results[idx].snippet = decodeEntities(s[1].trim());
    idx++;
  }
  return results;
}

function stripTags(s: string): string {
  return s.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
}

function formatResults(results: SearchResult[]): string {
  if (!results.length) return "Поиск не дал результатов.";
  const lines = results.map(
    (r, i) => `${i + 1}. ${r.title}\n${r.url}\n${r.snippet ? stripTags(r.snippet) : ""}`.trim(),
  );
  return `Найдено ${results.length} совпадения:\n` + lines.join("\n\n");
}

export async function runWebSearch(query: string): Promise<string> {
  const ua =
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36";
  const attempts = [
    ["bing-rss", `https://www.bing.com/search?q=${encodeURIComponent(query)}&format=rss`, parseBingRss],
    [
      "duckduckgo-lite",
      `https://lite.duckduckgo.com/lite/?q=${encodeURIComponent(query)}`,
      parseDdgLite,
    ],
  ] as const;

  let lastError = "";
  for (const [name, url, parser] of attempts) {
    try {
      const res = await fetchWithTimeout(url, {
        headers: { "User-Agent": ua },
      });
      if (!res.ok) {
        lastError = `${name}: HTTP ${res.status}`;
        continue;
      }
      const results = parser(await res.text());
      if (results.length) return formatResults(results);
      lastError = `${name}: результаты не распарсились`;
    } catch (err) {
      lastError = `${name}: ${err instanceof Error ? err.message : String(err)}`;
    }
  }
  throw new ToolError(`поиск не сработал (${lastError})`);
}

// ---------- Чтение страницы ----------

export async function fetchPageText(rawUrl: string): Promise<string> {
  const check = validatePublicUrl(rawUrl);
  if (!check.ok) throw new ToolError(check.reason);

  let text: string;
  try {
    const res = await fetch(rawUrl, {
      headers: {
        "User-Agent":
          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
      },
      signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
    });
    if (!res.ok) throw new ToolError(`страница вернула HTTP ${res.status}`);
    text = await res.text();
  } catch (err) {
    if (err instanceof ToolError) throw err;
    throw new ToolError(`не удалось скачать страницу: ${err instanceof Error ? err.message : String(err)}`);
  }

  // Ржуanking-to-text: убираем скрипты/стили/теги, ограничиваем размер
  const cleaned = decodeEntities(
    text
      .replace(/<script[\s\S]*?<\/script>/gi, " ")
      .replace(/<style[\s\S]*?<\/style>/gi, " ")
      .replace(/<!--[\s\S]*?-->/g, " ")
      .replace(/<[^>]+>/g, " "),
  );
  const squashed = cleaned.replace(/\s+/g, " ").trim();
  return squashed.slice(0, 8000);
}
