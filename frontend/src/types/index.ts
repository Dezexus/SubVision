/**
 * Core TypeScript type definitions and interfaces for the application.
 */

export interface VideoMetadata {
  filename: string;
  original_filename: string;
  total_frames: number;
  width: number;
  height: number;
  fps: number;
  duration: number;
  display_aspect_ratio: number;
  /** Bits per color channel; missing in projects saved before it was reported. */
  bit_depth?: number;
}

/** A video in the user's folder on the server side. */
export interface LibraryFile {
  /** Relative to the folder, with forward slashes. */
  path: string;
  size: number;
  modified: number;
}

export interface LibraryListing {
  /** False when no folder is configured. */
  available: boolean;
  files: LibraryFile[];
}

export interface Language {
  code: string;
  name: string;
}

/** [x, y, width, height] in source-video pixels. */
export type Roi = [number, number, number, number];

export interface ProcessConfig {
  filename: string;
  client_id: string;
  roi: Roi;
  /** One ROI per subtitle track; overrides `roi` on the backend. */
  rois?: Roi[];
  preset: string;
  languages: string;
  step?: number;
  conf_threshold?: number;
  min_conf?: number;
  smart_skip?: boolean;
  motion_mse_thresh?: number;
  gap_tolerance?: number;
}

/** OCR settings in configStore (without session/video fields). */
export type OcrSettings = Omit<ProcessConfig, 'filename' | 'client_id' | 'roi' | 'rois'>;

export interface BlurSettings {
  mode: 'blur' | 'hybrid';
  /** Take each cue's zone from its `box`; cues without one use the position and size below. */
  fit_text?: boolean;
  /** Margin around the box in px. */
  fit_padding?: number;
  y: number;
  /** Which edge of the zone stays put as the cue length changes (text alignment). */
  align: 'center' | 'left' | 'right';
  /** Horizontal position of that anchor as a shift from the frame center, in px. */
  x_offset: number;
  font_size: number;
  sigma: number;
  feather: number;
  width_multiplier: number;
  height_multiplier?: number;
  encoder: string;
  /** Output quality, the same for every track; missing means normal. */
  quality?: 'normal' | 'high' | 'max';
}

export interface RenderConfig {
  filename: string;
  client_id: string;
  subtitles: SubtitleItem[];
  blur_settings: BlurSettings;
  /** Settings per subtitle track, indexed by `SubtitleItem.track`. */
  track_blur_settings?: BlurSettings[];
  original_filename?: string;
}

export interface SubtitleItem {
  id: number;
  start: number;
  end: number;
  text: string;
  conf: number;
  /** Subtitle region this cue came from; missing means 0. */
  track?: number;
  /** Where the text was recognised on the frame; missing for imported and added cues. */
  box?: Roi;
  isEdited?: boolean;
  /** The user confirmed that a doubtful text is right. */
  verified?: boolean;
}

export interface ToastMessage {
  id: string;
  type: 'success' | 'error' | 'info';
  message: string;
}

export type WebSocketMessage =
  | { type: 'log'; message: string; job_id?: string }
  | { type: 'progress'; current: number; total: number; eta: string; job_id?: string }
  | { type: 'subtitle_new'; item: SubtitleItem; job_id?: string }
  | { type: 'subtitles_replace'; items: SubtitleItem[]; job_id?: string }
  | { type: 'finish'; success: boolean; download_url?: string; download_filename?: string; error?: string; subtitles?: SubtitleItem[]; region?: Roi | null; frame?: number | null; track?: number; job_id?: string }
  | { type: 'pong'; job_id?: string };
export interface SessionStatus {
  has_active_job: boolean;
  job_id: string | null;
  filename?: string | null;
  kind?: string | null;
  last_state?: WebSocketMessage | null;
}
