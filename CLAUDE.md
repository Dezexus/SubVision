# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

SubVision detects, extracts, and removes hardcoded subtitles from video: PaddleOCR for extraction and OpenCV for blur/inpaint rendering.

## Commands

Run backend commands from `backend/`. `cache_dir` (`uploads`) is relative to the working directory.

```bash
# Backend
uv sync                                     # .venv from uv.lock
uv run pytest -v                            # needs ffmpeg in PATH, no Redis or GPU
uv run pytest tests/test_jobs_cancel.py::test_parse_client_id_from_job_id  # single test
uv run ruff check subvision tests
uv run ruff format subvision tests
uv run uvicorn subvision.main:app --reload --port 8000
uv sync --extra worker                      # worker only, Linux with the GPU stack
uv run python -m subvision.worker

# Frontend (from frontend/)
npm run dev                                 # proxies /api and /ws to localhost:8000
npm test                                    # vitest
npx vitest run src/shared/lib/textGeometry.test.ts
npm run lint
npx tsc -b                                  # typecheck
npm run build

# Full stack (from repo root), served at http://localhost:7860
docker compose up --build
```

- Typecheck with `npx tsc -b`, not `tsc --noEmit`. The root `tsconfig.json` only holds project references, so `--noEmit` checks zero files.
- Settings read `.env` from the working directory, so the repo-root `.env` is not loaded when running from `backend/`. Compose reads the root `.env` but passes on only the variables named in `docker-compose.yml`. Outside Docker, set `REDIS_URL=redis://localhost:6379/0`; the default host `redis` only resolves inside Compose.
- Both images share the `python-base` stage (Debian, system ffmpeg with NVENC, the `uv.lock` environment in `/opt/venv`); the worker adds Paddle through the `worker` extra. Nothing is compiled. Compose mounts `./backend` into both `api` and `worker`, so Python changes only need a container restart.
- The worker image targets CUDA 12.9 and has to support RTX 50xx (`sm_120`). Paddle and any `nvidia-*-cu12` wheels must stay on CUDA 12.8 or newer, or kernels fail with `no kernel image is available`; the build asserts this in `backend/docker_check.py`. Paddle's errors do not raise, so a mismatch shows up as slow or wrong OCR, not a crash.
- OpenCV is the CPU `opencv-contrib-python`, not the headless build: PaddleX requires it by that name, and two OpenCV wheels would overwrite each other in `cv2/`.
- Dependencies: edit `backend/pyproject.toml`, then run `uv lock`. The first lock on a machine downloads the 2.2 GB Paddle wheel to hash it. Both ffmpeg 5.1 (Docker) and current releases have to accept the command lines the code builds.

## Architecture

```
nginx:7860 → api (FastAPI) → Valkey/Redis ← worker (GPU)
                    └── uploads/ shared volume ──┘
```

**Two runtimes, one package.** `subvision.main` (API) and `subvision.worker` share `backend/subvision/`, but the `api` image has no CUDA or Paddle. Anything the API imports must work on CPU, including `rendering/blur_preview.py`, which runs in the API process. Keep GPU-only imports in worker-side paths or inside functions. Only Paddle and NVENC use the GPU. Image work is OpenCV on the CPU on purpose: the zones are small, so uploading them costs more than the work.

**Packages.** `api/` holds routers and schemas, `core/` holds shared infrastructure, `domain/` holds pydantic models, `processing/` holds OCR, and `rendering/` holds blur/inpaint output. Pipelines depend only on the `Protocol`s in `processing/interfaces.py` and `rendering/interfaces.py`. The concrete `RedisEventBus`, `TaskReporter`, and `RedisCancellationToken` live in `worker.py`.

### Job lifecycle

This flow spans `api/routers/processing.py`, `core/jobs.py`, `worker.py`, and `frontend/src/hooks/useProcessingSocket.ts`.

1. A router enqueues a job with ID `{ocr|find|blur}_{client_id}_{8hex}`. This format is a contract: `parse_client_id_from_job_id`, `job_kind`, and the frontend's `bindActiveJobId` all parse it.
2. `_register_active_job` records the job and cancels the client's previous one, so each client has one active job. The worker runs one job at a time because all jobs share one GPU.
   The queue is a Redis list (`core/queue.py`), so configs must survive JSON. There must be only one worker: at start it takes every job left in `jobs:running` for a victim of the previous worker, reports it as failed and does not rerun it.
3. Worker events go through Redis pub/sub on `ws_{client_id}`. The API relays them to `/ws/{client_id}`.
4. Events are also persisted for reconnects: progress and `finish` in `job_status:{job_id}`, `finish` alone in `client_last_state:{client_id}`. `RedisEventBus` sends nothing after `finish`, so progress never overwrites it. `_run_job` publishes `finish` before it clears `active_job`.
5. The frontend recovers through `GET /api/session/status/{client_id}`, then calls `POST /api/session/ack` so a terminal state is delivered once.

Clears of `active_job` and acks of `client_last_state` are compare-and-delete Lua scripts in `core/jobs.py`, because a replaced job's late cleanup must not clobber its successor.

Cancellation sets the Redis key `job:{id}:cancel`, which the worker polls at most once per second through `RedisCancellationToken`. A pipeline stops only by raising `TaskCancelledError` (`raise_if_cancelled` in `core/cancellation.py`); `TaskReporter` methods raise it too, so reporter calls are also cancellation points. The user-facing error string is exactly `"Task Cancelled"`.

To add a job kind, update `TASKS` in `worker.py`, `job_kind`, and `bindActiveJobId`. To add a WebSocket event, also update `WebSocketMessage` in `frontend/src/types/index.ts`.

### Frame times

`core/timeline.py` maps frame numbers to real times. OCR, refinement and effect maps work in nominal time (`frame / average fps`); `Timeline.to_real` converts finished cues, and `to_nominal` converts them back for a render. Both are no-ops for a constant frame rate. Times count from the first video frame, even if the container starts earlier. The frontend's frame index means `time * fps`, and `extract_frame_cv2` finds the frame shown at that time.

### Pipelines

- **OCR** (`processing/pipeline.py`): sample every `step` frames → crop ROI → skip unchanged frames by motion → Paddle, in batches of `OCR_BATCH` → `SubtitleAggregator` → `edge_refine` re-OCRs around each boundary for frame-accurate timing, reusing text already read on the same frames (`known_texts`). There is no denoising: on noisy and heavily compressed copies it did not improve the text and took a third of the time. Every OCR call runs detection plus recognition: recognition alone on the full ROI misreads text at confidence above the threshold. `processing/presets.py` holds the one set of defaults; a request may override each value.
- **Region search** (`processing/region_finder.py`, job kind `find`): reads whole frames spread over the video and takes the lines that keep one place and alignment while their text changes. Text that stays (a watermark) is left out, and the region is cut so that it does not touch it: OCR would glue it to every cue. The frontend keeps the job in the OCR slot (`activeOcrJobId`).
- **Cue boxes**: OCR stores `box` (`[x, y, w, h]` in frame pixels) with each cue, and `calculate_text_roi` builds the removal zone from it when `fit_text` is on. Cues without a box (SRT import, added by hand) fall back to the size estimated from the text. `calculateTextRect` in the frontend mirrors this.
- **Tracks**: `ProcessConfig.rois` holds up to 3 ROIs; each is a subtitle track with its own `ImagePipeline` and `SubtitleAggregator`, and items carry `track` (missing means 0). An empty ROI means the whole frame only for track 0; empty extra regions are skipped. Edge refine runs all tracks in one video pass and snaps abutting cues only within a track. Rendering builds one effect per track from `track_blur_settings` (falling back to `blur_settings`), and SRT export writes one file per track.
- **Render** (`rendering/pipeline.py`): `build_effect` (`rendering/effects/factory.py`) picks `BlurEffect`, or `InpaintEffect` alone for `hybrid` mode. In `hybrid` the background under the text comes from a frame next to the cue (`effects/references.py`, kept as JPEG crops) wherever the scene is still the same; TELEA plus the band blur is the fallback, per pixel (`effects/composition.py`). Do not stack them: `InpaintEffect` blurs its own band, and a full-ROI blur would smear the reconstructed background. Both effects spread beyond the text zone: `blur_reach` and `hybrid_reach` in `rendering/geometry.py` say how far, and `effectReach` in the frontend mirrors them for the outline. The preview is always drawn by the server with the render's code, and gets the cue's times to build the same text mask (`cue_work_area`). `rendering/cue_frames.py` says which frames a cue covers, for both effects. Frames go through `VideoWriter`: NVENC through PyAV if its wheel has it, otherwise piped to the system ffmpeg's `h264_nvenc`, with libx264 as the last fallback. Then `FFmpegTranscoder` copies every audio track (AAC only if the container refuses the codec) and restores aspect ratio. Variable frame rate frames are piped as NUT, because raw video has no timestamps. WebM sources render to MKV. Effects run in threads (`core/parallel.py`), so `apply` must not keep state between frames.
- **Deep color** (`rendering/deep_color.py`): sources above 8 bits render to 10-bit HEVC. Effects still see 8-bit BGR; only the pixels they change are written back to the 10-bit planes. NVENC in ffmpeg before 8 drops HDR10 metadata, so the writer inserts the SEI itself.
- Paddle GPU memory is released before rendering.

### Storage

`core/library.py` lists the user's folder (`MEDIA_DIR`, mounted read-only at `/media`). Opening a video copies it into storage, so deletion and retention never touch the original.

Jobs read the source in place (`StorageManager.source_path`) and write into `work_dir()`, inside `uploads/.temp`. `publish` is a rename on the same volume, so an unfinished render is never visible.

The names of Redis keys and their lifetimes are in `core/jobs.py`.

Client-supplied names pass `validate_filename`, which rejects paths with HTTP 400, and `StorageManager` refuses to leave its directory. `cleanup_loop` (`core/cleanup.py`) deletes files unused for `FILE_RETENTION_DAYS`, except those with a `pending_jobs:{file}` key; starting a job refreshes a file's age.

### Frontend

Video frames are decoded in the browser by `features/editor/lib/frameDecoder.ts` (WebCodecs through Mediabunny). `GET /api/video/frame` is the fallback, and both must pick the same frame for an index.

React 19, Zustand, TanStack Query, Tailwind 4. `src/features/<domain>/` holds `components/`, `hooks/`, `queries/`, and `mutations/`, and `src/shared/` holds the API client, utilities, and UI. Stores in `src/store/` are split by domain; `processingStore` owns subtitles, undo/redo, and job state.

- The layout is one side panel per stage (`store/workspace.ts`: `ocr`, `edit`, `blur`) next to the shared frame and timeline. A stage's main action, its progress and its result all live in the panel footer. Jobs are started through `hooks/useStartJob.ts` and stopped through `hooks/useStopJob.ts`, whatever their kind.
- The current frame in `videoStore` is the source of truth for playback; `usePlayer` moves it while playing and pauses when anything else changes it.
- Cues with confidence below `REVIEW_CONF` (`shared/lib/cues.ts`) are offered for review. It must stay above the OCR threshold, which has already dropped everything lower.
- UI strings go through i18n. `ru.ts` is typed as `TranslationDict` from `en.ts`, so add every key to both locales.
- API URLs are same-origin by default, through the Vite proxy in dev and nginx in Docker (`VITE_API_URL` overrides this).
- Vitest runs in the `node` environment and only picks up `src/**/*.test.ts`, so `.test.tsx` files will not run.
- New WebSocket paths outside `/ws/` need an nginx upgrade block. The 4 GB upload limit is set in both `nginx.conf` and `MAX_UPLOAD_SIZE`, so change them together.
