@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist "_personal_backup\index.html" (
  echo Не найдена резервная копия _personal_backup\index.html.
  echo Откат отменён, чтобы не повредить существующие файлы.
  pause
  exit /b 1
)

if not exist "_personal_backup\app.js" (
  echo Не найдена резервная копия _personal_backup\app.js.
  echo Откат отменён, чтобы не повредить существующие файлы.
  pause
  exit /b 1
)

echo Восстанавливаю исходные web\index.html и web\app.js...
copy /y "_personal_backup\index.html" "web\index.html" >nul
copy /y "_personal_backup\app.js" "web\app.js" >nul

echo Удаляю добавленные файлы персонального слоя...
if exist "web\personal.css" (
  del /q "web\personal.css"
  echo [удалено] web\personal.css
)
if exist "web\personal.js" (
  del /q "web\personal.js"
  echo [удалено] web\personal.js
)
if exist "docs\personal-integration.md" (
  del /q "docs\personal-integration.md"
  echo [удалено] docs\personal-integration.md
)
if exist "_personal_backup" (
  rmdir /s /q "_personal_backup"
  echo [удалено] _personal_backup
)

echo.
echo Готово. Проект возвращён к состоянию до добавления персонального слоя.
echo Этот файл можно удалить вручную: rollback_personal.bat
echo.
pause
