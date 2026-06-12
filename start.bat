@echo off
echo ========================================
echo   Запуск мессенджера "Чат-Молния"
echo ========================================

:: Проверка Docker
where docker >nul 2>&1
if %errorlevel% neq 0 (
    echo [ОШИБКА] Docker не установлен! Установите Docker Desktop и перезагрузите компьютер.
    pause
    exit /b
)

:: Проверка Python
where python >nul 2>&1
if %errorlevel% neq 0 (
    echo [ОШИБКА] Python не найден! Установите Python 3.10+ и добавьте в PATH.
    pause
    exit /b
)

:: Запуск контейнеров БД и phpMyAdmin
echo [1/4] Запуск базы данных...
docker-compose up -d
if %errorlevel% neq 0 (
    echo [ОШИБКА] Не удалось запустить Docker-контейнеры. Проверьте, работает ли Docker.
    pause
    exit /b
)

:: Переход в папку backend
cd backend

:: Создание виртуального окружения, если его нет
if not exist venv (
    echo [2/4] Создание виртуального окружения...
    python -m venv venv
)

:: Активация окружения и установка зависимостей
echo [3/4] Установка Python-зависимостей...
call venv\Scripts\activate
pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo [ОШИБКА] Не удалось установить зависимости. Проверьте интернет-соединение.
    pause
    exit /b
)

:: Запуск сервера в отдельном окне
echo [4/4] Запуск сервера API...
start "Backend" venv\Scripts\python.exe main.py

:: Возвращаемся в корень и открываем фронтенд
cd ..
echo ========================================
echo   Мессенджер запущен!
echo   Открываем чат в браузере...
echo ========================================
start "" frontend\index.html

pause