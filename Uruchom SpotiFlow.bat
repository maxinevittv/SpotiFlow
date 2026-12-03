@echo off
chcp 65001 >nul
cd /d "%~dp0"
title SpotiFlow

rem Znajdz Pythona (launcher "py" albo "python")
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto :nopython

if not exist ".venv\Scripts\python.exe" (
    echo Pierwsze uruchomienie: przygotowuje srodowisko. To potrwa kilka minut...
    %PY% -m venv .venv
    if errorlevel 1 goto :nopython
)

echo Sprawdzam wymagane dodatki...
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt
if errorlevel 1 (
    echo.
    echo Nie udalo sie pobrac dodatkow. Sprawdz polaczenie z internetem i uruchom ponownie.
    pause
    exit /b 1
)

echo Uruchamiam SpotiFlow. Nie zamykaj tego okna, dopoki korzystasz z programu.
".venv\Scripts\python.exe" run.py
pause
exit /b 0

:nopython
echo.
echo Nie znaleziono Pythona. Zainstaluj go ze strony https://www.python.org/downloads/
echo i podczas instalacji zaznacz pole "Add python.exe to PATH". Potem uruchom ten plik ponownie.
pause
exit /b 1
