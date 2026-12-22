import type { BlurSettings, Roi } from '../../types';

/** Text used to size a zone when no cue is on screen. */
export const PLACEHOLDER_TEXT = 'Preview Text Size';

export interface TextRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Mirrors backend subvision/rendering/geometry.py estimate_text_width. */
export function estimateTextWidth(text: string, fontSizePx: number, multiplier: number): number {
  return Math.ceil(textUnits(text) * fontSizePx * multiplier);
}

/** Approximate text width in units of the font size. */
function textUnits(text: string): number {
  let width = 0.0;
  for (const char of text) {
    if (/[\u4e00-\u9fa5\u3040-\u30ff\uac00-\ud7af\uff00-\uffef]/.test(char)) {
      width += 1.1;
    } else if (/[mwWM@OQG]/.test(char)) {
      width += 0.95;
    } else if (/[A-Z]/.test(char)) {
      width += 0.8;
    } else if (/[0-9]/.test(char)) {
      width += 0.65;
    } else if (/[il1.,!I|:;tfj]/.test(char)) {
      width += 0.35;
    } else {
      width += 0.65;
    }
  }
  return width;
}

/** Margin around the recognised text when the settings do not say (domain/models.py). */
export const DEFAULT_FIT_PADDING = 8;

/** Whether the zone of a cue follows the place where its text was recognised. */
export const isFitted = (settings: Pick<BlurSettings, 'fit_text'>, box: Roi | undefined): box is Roi =>
  settings.fit_text !== false && !!box && box[2] > 0 && box[3] > 0;

/** Mirrors backend calculate_text_roi (green frame): around `box`, or estimated from the text. */
export function calculateTextRect(
  text: string,
  frameWidth: number,
  frameHeight: number,
  settings: Pick<BlurSettings, 'y' | 'font_size' | 'width_multiplier' | 'height_multiplier'>
    & { x_offset?: number; align?: BlurSettings['align'] } & Pick<BlurSettings, 'fit_text' | 'fit_padding'>,
  box?: Roi,
): TextRect {
  if (!text) {
    return { x: 0, y: 0, w: 0, h: 0 };
  }
  if (isFitted(settings, box)) {
    const pad = settings.fit_padding ?? DEFAULT_FIT_PADDING;
    const x = Math.max(0, box[0] - pad);
    const y = Math.max(0, box[1] - pad);
    return {
      x,
      y,
      w: Math.min(frameWidth, box[0] + box[2] + pad) - x,
      h: Math.min(frameHeight, box[1] + box[3] + pad) - y,
    };
  }

  let yPos = settings.y;
  if (yPos > frameHeight) {
    yPos = frameHeight - 50;
  }

  const fontSizePx = settings.font_size;
  const widthMultiplier = settings.width_multiplier ?? 1.0;
  const heightMultiplier = settings.height_multiplier ?? 1.5;

  const lines = text.split('\n');
  let maxLineWidth = 0;
  for (const line of lines) {
    const lineWidth = estimateTextWidth(line, fontSizePx, widthMultiplier);
    if (lineWidth > maxLineWidth) {
      maxLineWidth = lineWidth;
    }
  }
  const numLines = lines.length;

  const textH = Math.floor((fontSizePx + 4) * numLines * heightMultiplier);
  const textW = maxLineWidth;

  // The anchor is the zone's center, left or right edge per `align`, so the
  // edge that matches the text alignment stays put as the cue length changes.
  const offset = settings.x_offset ?? 0;
  const half = Math.floor(frameWidth / 2);
  const anchored = settings.align === 'left'
    ? half + offset
    : settings.align === 'right'
      ? half + offset - textW
      : Math.floor((frameWidth - textW) / 2) + offset;
  // Keep a shifted zone inside the frame (a centered one is unaffected).
  const x = Math.min(anchored, Math.max(0, frameWidth - textW));
  const y = yPos - textH;

  const finalX = Math.max(0, x);
  const finalY = Math.max(0, y);
  const finalW = Math.min(frameWidth - finalX, textW);
  const finalH = Math.min(frameHeight - finalY, textH);

  return { x: finalX, y: finalY, w: finalW, h: finalH };
}

/** Mirrors backend blur_reach and hybrid_reach: how far the effect spreads beyond the zone. */
function effectReach(settings: Pick<BlurSettings, 'mode' | 'feather' | 'font_size'>): { x: number; y: number } {
  if (settings.mode === 'blur') return { x: settings.feather, y: settings.feather };
  return {
    x: Math.max(12, Math.floor(settings.font_size * 0.5)),
    y: Math.max(20, Math.floor(settings.font_size * 1.4)),
  };
}

/** The part of the frame the effect may change around a zone. */
export function effectRect(
  rect: TextRect,
  frameWidth: number,
  frameHeight: number,
  settings: Pick<BlurSettings, 'mode' | 'feather' | 'font_size'>,
): TextRect {
  const reach = effectReach(settings);
  const x = Math.max(0, rect.x - reach.x);
  const y = Math.max(0, rect.y - reach.y);
  return {
    x,
    y,
    w: Math.min(frameWidth, rect.x + rect.w + reach.x) - x,
    h: Math.min(frameHeight, rect.y + rect.h + reach.y) - y,
  };
}

/** Inverse of `calculateTextRect`: settings that put the zone of `text` exactly at `rect`. */
export function settingsFromRect(
  text: string,
  frameWidth: number,
  rect: TextRect,
  settings: Pick<BlurSettings, 'font_size' | 'align'>,
): Pick<BlurSettings, 'y' | 'x_offset' | 'width_multiplier' | 'height_multiplier'> {
  const lines = text.split('\n');
  const units = Math.max(...lines.map(textUnits));
  const half = Math.floor(frameWidth / 2);
  const x_offset = settings.align === 'left'
    ? rect.x - half
    : settings.align === 'right'
      ? rect.x + rect.w - half
      : rect.x - Math.floor((frameWidth - rect.w) / 2);
  return {
    y: rect.y + rect.h,
    x_offset,
    // Half a pixel inside, so rounding in calculateTextRect lands on the same size.
    width_multiplier: units > 0 ? (rect.w - 0.5) / (units * settings.font_size) : 1,
    height_multiplier: (rect.h + 0.5) / ((settings.font_size + 4) * lines.length),
  };
}
