@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
title Pinly — запуск сайта

cd /d "%~dp0"

set "MODE="
set "NO_BROWSER=0"
set "AUTO_YES=0"

rem ── Разбор аргументов ──────────────────────────────────────────────
:parse
if "%~1"=="" goto parsed
set "ARG=%~1"
set "VALID=0"
if /i "%ARG%"=="dev" (set "MODE=dev" & set "VALID=1")
if /i "%ARG%"=="prod" (set "MODE=prod" & set "VALID=1")
if /i "%ARG%"=="rebuild" (set "MODE=rebuild" & set "VALID=1")
if /i "%ARG%"=="--no-open" (set "NO_BROWSER=1" & set "VALID=1")
if /i "%ARG%"=="--yes" (set "AUTO_YES=1" & set "VALID=1")
if /i "%ARG%"=="-h" goto usage
if /i "%ARG%"=="--help" goto usage
if /i "%ARG%"=="/?" goto usage
if "%VALID%"=="0" (
  echo Неизвестный параметр: %ARG%
  echo.
  goto usage
)
shift
goto parse

:parsed
echo ============================================================
echo   Pinly — запуск сайта: FastAPI :8000 + Next.js :3000
echo ============================================================
echo.

rem ── Проверка инструментов ──────────────────────────────────────────
where node >nul 2>&1
if errorlevel 1 (
  echo [ОШИБКА] Node.js не найден в PATH. Нужен Node 22: https://nodejs.org
  goto fail
)
set "NODE_VER="
for /f "delims=" %%v in ('node -v 2^>nul') do set "NODE_VER=%%v"

where python >nul 2>&1
if errorlevel 1 (
  echo [ОШИБКА] Python не найден в PATH. Нужен Python 3.13: https://www.python.org
  goto fail
)
set "PY_VER="
for /f "delims=" %%v in ('python --version 2^>^&1') do set "PY_VER=%%v"

echo [i] Обнаружено: Node %NODE_VER%, %PY_VER%

rem ── Зависимости ────────────────────────────────────────────────────
if exist "node_modules\next\package.json" goto npm_ok
echo [1/4] Зависимости Node не найдены — выполняю npm ci...
call npm ci
if errorlevel 1 (
  echo [ОШИБКА] npm ci завершился с ошибкой.
  goto fail
)
:npm_ok

python -c "import uvicorn, fastapi" >nul 2>&1
if not errorlevel 1 goto pip_ok
echo [2/4] Зависимости Python не найдены — выполняю pip install...
python -m pip install -r "backend\requirements.txt"
if errorlevel 1 (
  echo [ОШИБКА] pip install завершился с ошибкой.
  goto fail
)
:pip_ok

if exist ".env.local" goto env_ok
if not exist ".env.example" goto env_ok
echo [i] .env.local отсутствует — создаю из .env.example
copy /y ".env.example" ".env.local" >nul
:env_ok

rem ── Выбор режима ───────────────────────────────────────────────────
if defined MODE goto mode_ready
echo.
echo Выберите режим запуска:
echo   1 - Разработка: next dev, страницы собираются на лету
echo   2 - Продакшен: next start, сборка только при необходимости [по умолчанию]
echo   3 - Продакшен с полной пересборкой
echo.
choice /c 123 /n /t 15 /d 2 /m "Ваш выбор [2]: "
if errorlevel 3 set "MODE=rebuild"
if not errorlevel 3 if errorlevel 2 set "MODE=prod"
if not errorlevel 2 set "MODE=dev"
:mode_ready

rem ── Освобождение портов ────────────────────────────────────────────
set "BUSY="
call :port_pid 3000
if defined PID set "BUSY=!BUSY! 3000:!PID!"
call :port_pid 8000
if defined PID set "BUSY=!BUSY! 8000:!PID!"
if not defined BUSY goto ports_ok

echo.
echo [ВНИМАНИЕ] Заняты порты (порт:PID):!BUSY!
if "%AUTO_YES%"=="1" goto kill_busy
choice /c YN /n /m "Завершить эти процессы и продолжить? [Y/N] "
if errorlevel 2 goto cancelled
:kill_busy
for %%x in (!BUSY!) do (
  for /f "tokens=1,2 delims=:" %%a in ("%%x") do (
    taskkill /F /T /PID %%b >nul 2>&1
  )
)
timeout /t 1 /nobreak >nul 2>&1
:ports_ok

rem ── Сборка для продакшена ──────────────────────────────────────────
set "NEED_BUILD=0"
if /i "%MODE%"=="rebuild" set "NEED_BUILD=1"
if /i "%MODE%"=="prod" (
  if not exist ".next\BUILD_ID" (
    set "NEED_BUILD=1"
  ) else (
    call :sources_newer
    if errorlevel 1 set "NEED_BUILD=1"
  )
)
if "%NEED_BUILD%"=="0" goto build_done
echo [3/4] Собираю продакшен-сборку: npm run build...
call npm run build
if errorlevel 1 (
  echo [ОШИБКА] Сборка не удалась. Вывод выше.
  goto fail
)
:build_done

rem ── Запуск ─────────────────────────────────────────────────────────
if /i "%MODE%"=="dev" (
  echo [4/4] Режим разработки. Сайт: http://localhost:3000
) else (
  echo [4/4] Продакшен-режим. Сайт: http://localhost:3000
)
echo       С телефона в той же Wi-Fi — по IP компьютера на порту 3000.
echo       Остановка — Ctrl+C.
echo.
if "%NO_BROWSER%"=="0" call :open_browser_when_ready

if /i "%MODE%"=="dev" (
  node scripts\run-all.mjs dev
) else (
  node scripts\run-all.mjs start
)
set "EXIT_CODE=%errorlevel%"
echo.
if not "%EXIT_CODE%"=="0" echo [ВНИМАНИЕ] Процессы остановились с кодом %EXIT_CODE%.
pause
exit /b %EXIT_CODE%

rem ── Подпрограммы ───────────────────────────────────────────────────

:port_pid
set "PID="
for /f "tokens=5" %%a in ('netstat -ano -p TCP 2^>nul ^| findstr /r /c:":%~1 .*LISTENING"') do (
  if not "%%a"=="0" set "PID=%%a"
)
exit /b 0

:sources_newer
powershell -NoProfile -ExecutionPolicy Bypass -Command "$b = Get-Item '.next\BUILD_ID' -ErrorAction SilentlyContinue; if (-not $b) { exit 1 }; $n = Get-ChildItem -Path 'src','public','shared','next.config.ts','package.json','package-lock.json' -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -gt $b.LastWriteTime } | Select-Object -First 1; if ($n) { exit 1 } else { exit 0 }" >nul 2>&1
exit /b %errorlevel%

:open_browser_when_ready
where powershell >nul 2>&1
if errorlevel 1 exit /b 0
start "" /min powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "for ($i = 0; $i -lt 240; $i++) { try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://localhost:3000' -TimeoutSec 2; if ($r.StatusCode -ge 200) { Start-Process 'http://localhost:3000'; break } } catch {}; Start-Sleep -Seconds 2 }"
exit /b 0

:usage
echo Использование: start-pinly.bat [режим] [параметры]
echo.
echo Режимы:
echo   dev       разработка (next dev), страницы собираются на лету
echo   prod      продакшен (next start), сборка только если её нет или код новее
echo   rebuild   продакшен с принудительной пересборкой
echo.
echo Параметры:
echo   --no-open     не открывать браузер автоматически
echo   --yes         не спрашивать подтверждения при освобождении портов
echo   -h, --help    эта справка
echo.
echo Без аргументов скрипт покажет меню и через 15 секунд выберет prod.
exit /b 0

:fail
echo.
echo Запуск прерван.
pause
exit /b 1

:cancelled
echo.
echo Запуск отменён.
pause
exit /b 0
