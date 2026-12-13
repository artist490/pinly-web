// Запуск сайта одной командой: FastAPI на 8000 и Next на 3000.
//
//   npm run dev:all     — режим разработки (next dev)
//   npm run start:all   — прод-режим (нужен предварительный npm run build)
//
// Оба процесса живут в одном терминале: если один упал, второй гасится, чтобы
// не остался полуживой сайт. Ctrl+C останавливает оба.

import { execFileSync, spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";

const mode = process.argv[2] === "start" ? "start" : "dev";
const root = process.cwd();
const python = process.platform === "win32" ? "python" : "python3";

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
function stop(child) {
  if (!child.pid || child.killed) return;
  if (process.platform === "win32") {
    // spawn(..., {shell:true}) на Windows запускает cmd.exe, и child.kill()
    // снимает только его: python и next остаются держать порты 3000/8000.
    // /T завершает всё дерево — это и было источником «порт занят».
    try {
      execFileSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" });
    } catch {
      // процесс уже завершился сам — так бывает с тем, кто упал первым
    }
    return;
  }
  child.kill("SIGTERM");
}

function shutdown(code) {
  if (stopping) return;
  stopping = true;
  for (const child of children) stop(child);
  setTimeout(() => process.exit(code), 300);
}

process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));

console.log(`Pinly: FastAPI :8000 + Next :3000 (${mode})`);
run("api", python, ["-m", "uvicorn", "backend.app:app", "--host", "127.0.0.1", "--port", "8000"]);
run("web", "npm", ["run", mode, "--", "--hostname", "0.0.0.0", "--port", "3000"]);
