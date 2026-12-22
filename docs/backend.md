# SubVision Backend

Локальный бэкенд для распознавания и размытия вшитых субтитров.

## System Requirements (Docker)

| Компонент | Минимум |
|-----------|---------|
| GPU | NVIDIA с compute capability **7.5+** (RTX 2060 и новее) |
| VRAM | **6 GB** |
| RAM | **16 GB** |
| CPU | 6 ядер |
| Driver | NVIDIA **≥ 550** + [Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html) |
| Disk | ~15 GB под Docker-образы и модели Paddle |

### RTX 2060 (6 GB) — рекомендуемые настройки

Скопируйте [`.env.example`](../.env.example) в `.env`:

```env
SHM_SIZE=2gb
```

- Лимит загрузки видео: **4 GB** (nginx + backend синхронизированы)
- При сборке ничего не компилируется: время первой сборки worker — это загрузка Paddle и библиотек CUDA (несколько ГБ)
- При нехватке RAM: уменьшите длину обрабатываемого видео или освободите другие приложения

## Архитектура

```
nginx:7860 → api (FastAPI) → Valkey/Redis
                ↓ enqueue
             worker (ARQ + PaddleOCR + NVENC)
                ↓
           uploads/ (shared volume)
```

Пакет Python: `subvision` (`backend/subvision/`).

## Запуск (Docker Compose)

```bash
cp .env.example .env
docker compose up --build
```

## Разработка

```bash
cd backend
uv sync                 # создаёт .venv по uv.lock
uv run uvicorn subvision.main:app --reload --port 8000

# отдельный терминал — worker (нужен GPU-стек)
uv sync --extra worker
uv run arq subvision.worker.WorkerSettings
```

### Тесты

```bash
cd backend
uv run pytest -v
```

### Линтинг

```bash
cd backend
uv run ruff check subvision tests
uv run ruff format subvision tests
```

## Конфигурация

| Переменная | Default | Описание |
|------------|---------|----------|
| `LOG_LEVEL` | `INFO` | Уровень логов |
| `SHM_SIZE` | `2gb` | Shared memory worker-контейнера |
| `MEDIA_DIR` | `./media` | Папка с видео на ПК. Файлы из неё открываются без загрузки через браузер; папка подключается только для чтения |
| `BIND_ADDRESS` | `127.0.0.1` | Адрес интерфейса. `0.0.0.0` открывает его всей сети **без пароля** |
| `FILE_RETENTION_DAYS` | `7` | Через сколько дней без использования удаляются исходники и готовые видео; `0` — никогда |

Эти переменные Compose берёт из `.env` в корне репозитория. Без Docker бэкенд читает `backend/.env`, и там действуют ещё три:

| Переменная | Default | Описание |
|------------|---------|----------|
| `REDIS_URL` | `redis://redis:6379/0` | Valkey/Redis. Вне Docker: `redis://localhost:6379/0` |
| `MAX_UPLOAD_SIZE` | 4 GB | Лимит размера файла. В Docker тот же лимит задан ещё и в `nginx.conf` |
| `ALLOWED_ORIGINS` | `http://localhost:7860,…` | Адреса, которым разрешён CORS |

## Результат рендера

- Все звуковые дорожки копируются без пережатия. Если контейнер их не поддерживает, они переводятся в AAC 256k.
- У видео с переменной частотой кадров сохраняется время каждого кадра.
- Из `.webm` получается `.mkv`: H.264 в WebM запрещён.
- Исходники глубже 8 бит (в том числе HDR) рендерятся в HEVC 10 бит. Вне зоны субтитров кадр попадает в кодировщик без изменений. Цветовые теги и метаданные HDR10 сохраняются, HDR10+ и Dolby Vision — нет.
- Из `.avi` глубже 8 бит получается `.mkv`: AVI не поддерживает HEVC.

## Зависимости

- **API**: FastAPI, PyAV, OpenCV (CPU)
- **Worker**: PaddlePaddle GPU 3.3 (cu129), PaddleOCR (PP-OCRv6; для ru/korean — PP-OCRv5)

Зависимости описаны в `pyproject.toml`, точные версии — в `uv.lock`. Обновить их: `uv lock --upgrade`. Первый запуск `uv lock` скачивает колесо Paddle (2,2 ГБ), чтобы записать его контрольную сумму.
