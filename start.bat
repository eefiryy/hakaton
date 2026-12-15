@echo off
chcp 65001 >nul
cd /d "%~dp0"

set HF_HUB_OFFLINE=1
set TRANSFORMERS_OFFLINE=1
set PYTHONDONTWRITEBYTECODE=1

where py >nul 2>nul
if errorlevel 1 (
  echo.
  echo Не найден Python Launcher "py".
  echo Установите Python 3.11+ и повторите запуск.
  echo.
  pause
  exit /b 1
)

rem Если сервер уже запущен - просто открываем сайт.
where curl.exe >nul 2>nul
if not errorlevel 1 (
  curl.exe -s -o NUL --max-time 2 http://127.0.0.1:8000/api/health
  if not errorlevel 1 (
    echo Сервер уже работает. Открываю http://127.0.0.1:8000
    start "" http://127.0.0.1:8000/?v=personal3
    exit /b 0
  )
)

if not exist "data\index\manifest.json" (
  echo Подготовка демо-данных...
  py -m mentor.cli demo
)

echo.
echo Запускаю сервер ИИ-наставника...
start "AI mentor - server" cmd /k "chcp 65001 >nul && py -m mentor.cli serve"

echo Ожидаю запуск сервера...
set /a tries=0

:waitloop
set /a tries+=1
where curl.exe >nul 2>nul
if errorlevel 1 (
  ping -n 6 127.0.0.1 >nul
  goto ready
)
curl.exe -s -o NUL --max-time 2 http://127.0.0.1:8000/api/health && goto ready
if %tries% GEQ 20 goto timeout
ping -n 2 127.0.0.1 >nul
goto waitloop

:ready
echo Сервер готов. Открываю http://127.0.0.1:8000
start "" http://127.0.0.1:8000/?v=personal3
exit /b 0

:timeout
echo.
echo Сервер не ответил за 20 секунд.
echo Посмотрите окно "AI mentor - server" - там должна быть ошибка.
echo.
pause
exit /b 1
