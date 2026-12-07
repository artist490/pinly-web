@echo off
cd /d "%~dp0"
set "CROWLLM_API_KEY="
set /p CROWLLM_API_KEY=Paste CROWLLM_API_KEY and press Enter: 
if "%CROWLLM_API_KEY%"=="" (
  echo No key entered.
  pause
  exit /b 1
)
python -m pytest backend/tests/test_moderation_quality.py -n0 -s
echo.
pause
