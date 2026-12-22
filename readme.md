# SubVision

Detect, extract, and blur hardcoded subtitles using **PaddleOCR** and **OpenCV**.

![SubVision Interface](docs/screenshot_editor.png)

## Features

- **GPU-accelerated OCR** – PaddleOCR with smart frame skipping and multi-language support.
- **Smart blur & inpaint** – Hybrid mode restores background texture inside the text area, then applies smooth blur around it.
- **Real-time preview** – See blur/inpaint results instantly while adjusting parameters.
- **Faithful output** – Keeps variable frame rate timing and every audio track, with selectable quality. 10-bit and HDR10 sources stay 10-bit.
- **Modular architecture** – Independent OCR and rendering pipelines, domain stores on the frontend.
- **Live progress** – WebSocket updates during processing and rendering.

## Quick Start (Docker)

```bash
git clone https://github.com/Dezexus/SubVision.git
cd SubVision
cp .env.example .env
docker compose up --build
```
Open http://localhost:7860.

> **Note:** The first worker build downloads several GB of CUDA libraries. Requires NVIDIA GPU + Container Toolkit. See [docs/backend.md](docs/backend.md) for hardware requirements.

## Manual Setup (Development)

### 1. Valkey / Redis
```bash
docker run -p 6379:6379 -d valkey/valkey:8-alpine
```

### 2. API
```bash
cd backend
uv sync                                           # https://docs.astral.sh/uv/
uv run uvicorn subvision.main:app --reload --port 8000
```

### 3. Worker
```bash
cd backend
uv sync --extra worker                            # Linux, needs an NVIDIA GPU
uv run arq subvision.worker.WorkerSettings
```

### 4. Frontend
```bash
cd frontend
npm install
npm run dev
```

## Usage

1. Upload a video, or open one from the folder set as `MEDIA_DIR` in `.env`.
2. **Recognition**: draw a box around the subtitles, pick their language → **Recognize subtitles**. For text elsewhere in the frame, add a track above the timeline and draw its box.
3. **Editing**: go through the cues marked "Worth checking", fix text and timing, export SRT if you need it.
4. **Removal from video**: drag or resize the zone on the frame, choose blur or background restoration → **Save video without subtitles**.
5. Download the video.

## Backend Docs

See [docs/backend.md](docs/backend.md) for system requirements, configuration, and testing.
