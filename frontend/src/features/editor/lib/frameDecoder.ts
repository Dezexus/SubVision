/**
 * Decodes single video frames in the browser (WebCodecs), so scrubbing does not
 * wait for the server to decode and send a JPEG. `decodeFrame` returns null
 * whenever the browser cannot do it; the caller then asks the server.
 */
import type { CanvasSink, Input } from 'mediabunny';
import { API_BASE } from '../../../shared/api';
import type { VideoMetadata } from '../../../types';

interface Decoder {
  input: Input;
  sink: CanvasSink;
  firstTimestamp: number;
}

interface Session {
  filename: string;
  decoder: Promise<Decoder | null>;
  /** Frames are decoded one at a time; a frame nobody waits for any more is skipped. */
  queue: Promise<unknown>;
}

let session: Session | null = null;

/**
 * Time to ask for: the frame shown at `index / fps` from the first video frame.
 * Half a frame absorbs timestamp rounding, as in the backend's `extract_frame_cv2`.
 */
export const frameTimestamp = (frameIndex: number, fps: number, firstTimestamp: number): number =>
  firstTimestamp + (frameIndex + 0.5) / fps;

async function openDecoder(metadata: VideoMetadata, file: File | null): Promise<Decoder | null> {
  // Above 8 bits (often HDR) the browser and the server convert colors differently.
  if (typeof VideoDecoder === 'undefined' || (metadata.bit_depth ?? 8) > 8) return null;
  const { ALL_FORMATS, BlobSource, CanvasSink, Input, UrlSource } = await import('mediabunny');
  const source = file
    ? new BlobSource(file)
    : new UrlSource(new URL(`${API_BASE}/uploads/${encodeURIComponent(metadata.filename)}`, window.location.href), {
        getRetryDelay: () => null,
      });
  const input = new Input({ formats: ALL_FORMATS, source });
  try {
    const track = await input.getPrimaryVideoTrack();
    if (track && (await track.canDecode())) {
      // Same geometry as server frames: square pixels, rotation metadata ignored.
      const sink = new CanvasSink(track, {
        width: metadata.width, height: metadata.height, fit: 'fill', rotation: 0, flip: false, poolSize: 1,
      });
      return { input, sink, firstTimestamp: await track.getFirstTimestamp() };
    }
  } catch (err) {
    input.dispose();
    throw err;
  }
  input.dispose();
  return null;
}

const toBlob = (canvas: HTMLCanvasElement | OffscreenCanvas): Promise<Blob | null> =>
  canvas instanceof HTMLCanvasElement
    ? new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.95))
    : canvas.convertToBlob({ type: 'image/jpeg', quality: 0.95 });

/** The frame as a JPEG, or null if the server has to provide it. Rejects only when aborted. */
export async function decodeFrame(
  metadata: VideoMetadata,
  file: File | null,
  frameIndex: number,
  signal: AbortSignal,
): Promise<Blob | null> {
  if (session?.filename !== metadata.filename) {
    closeFrameDecoder();
    session = { filename: metadata.filename, decoder: openDecoder(metadata, file), queue: Promise.resolve() };
  }
  const current = session!;
  const task = current.queue.then(async () => {
    signal.throwIfAborted();
    const decoder = await current.decoder;
    if (!decoder) return null;
    const frame = await decoder.sink.getCanvas(frameTimestamp(frameIndex, metadata.fps, decoder.firstTimestamp));
    return frame ? await toBlob(frame.canvas) : null;
  });
  current.queue = task.catch(() => undefined);
  try {
    return await task;
  } catch (err) {
    signal.throwIfAborted();
    console.warn('Browser decoding failed, using server frames', err);
    current.decoder = Promise.resolve(null);
    return null;
  }
}

export function closeFrameDecoder(): void {
  session?.decoder.then((decoder) => decoder?.input.dispose(), () => undefined);
  session = null;
}
