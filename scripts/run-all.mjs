// Запуск сайта одной командой: FastAPI на 8000 и Next на 3000.
//
//   npm run dev:all     — режим разработки (next dev)
//   npm run start:all   — прод-режим (нужен предварительный npm run build)
//
// Оба процесса живут в одном терминале: если один упал, второй гасится, чтобы
// не остался полуживой сайт. Ctrl+C останавливает оба.

import { spawn, spawnSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const mode = process.argv[2] === "start" ? "start" : "dev";
const root = process.cwd();
const python = process.platform === "win32" ? "python" : "python3";

// Индекс пинов — производная от локальной базы, поэтому в git его не кладём:
// на чужой машине он ссылался бы на несуществующие пины. Собираем на старте,
// когда индекса нет или он от другой модели; в остальное время — не трогаем.
// Без пинов в базе индекс останется пустым, и векторный поиск мягко выключится.
function ensureIndex() {
  const cachePath = join(root, ".cache", "vectors.json");
  const model = process.env.EMBED_MODEL ?? "local-ruclip-b32-int8";
  const dim = Number(process.env.EMBED_DIMENSIONS ?? 512);
  if (existsSync(cachePath)) {
    try {
      const data = JSON.parse(readFileSync(cachePath, "utf8"));
      // backend/embeddings.py пишет STORE_VERSION (4): старая версия 3 не
      // центрирована и с текущими порогами несравнима, поэтому пересобираем.
      if (data.version === 4 && data.model === model && data.dim === dim) return;
      console.log("[index] кэш от другой модели или версии — пересобираю");
    } catch {
      console.log("[index] кэш повреждён — пересобираю");
    }
  } else {
    console.log("[index] индекса нет — строю из базы");
  }
  const res = spawnSync(python, ["-m", "backend.index_vectors", "--images"], {
    cwd: root,
    stdio: "inherit",
    shell: process.platform === "win32",
  });
  if (res.status !== 0) {
    console.warn("[index] индекс не собран — поиск по фото будет пуст");
  }
}

ensureIndex();

if (mode === "start" && !existsSync(join(root, ".next", "BUILD_ID"))) {
  console.error("Нет прод-сборки. Сначала выполните: npm run build");
  process.exit(1);
}

const children = [];

function run(name, command, args) {
  const child = spawn(command, args, {
    cwd: root,
    stdio: "inherit",
    env: process.env,
    shell: process.platform === "win32",
  });
  child.on("exit", (code) => {
    if (!stopping) {
      console.error(`\n[${name}] завершился с кодом ${code ?? "null"} — останавливаю остальные процессы`);
      shutdown(code ?? 1);
    }
  });
  children.push(child);
  return child;
}

let stopping = false;
function shutdown(code) {
  if (stopping) return;
  stopping = true;
  for (const child of children) {
    if (!child.killed) child.kill("SIGTERM");
  }
  setTimeout(() => process.exit(code), 300);
}

process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));

console.log(`Pinly: FastAPI :8000 + Next :3000 (${mode})`);
run("api", python, ["-m", "uvicorn", "backend.app:app", "--host", "127.0.0.1", "--port", "8000"]);
run("web", "npm", ["run", mode, "--", "--hostname", "0.0.0.0", "--port", "3000"]);
// Фоновый прогрев кеша по расписанию: только в прод-режиме, отключается
// переменной PINLY_WARM=0. Первый проход стартует с задержкой (15 с),
// чтобы сервер успел подняться.
if (mode === "start" && process.env.PINLY_WARM !== "0") {
  run("warm", "node", [join(root, "scripts", "warm.mjs"), "--loop"]);
}
