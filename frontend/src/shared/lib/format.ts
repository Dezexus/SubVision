/** Formats a byte count as MB or GB. */
export const formatFileSize = (bytes: number): string =>
  bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(1)} GB` : `${Math.max(0.1, bytes / 1024 ** 2).toFixed(1)} MB`;

/**
 * Formats total seconds into a readable timestamp string (HH:MM:SS.ms).
 */
export const formatTimeDisplay = (totalSeconds: number): string => {
  // Whole hundredths first: 6.52 * 100 is 651.99… in floating point.
  totalSeconds = Math.floor(Math.max(0, totalSeconds) * 100 + 1e-6) / 100;
  const h = Math.floor(totalSeconds / 3600);
  const m = Math.floor((totalSeconds % 3600) / 60);
  const s = Math.floor(totalSeconds % 60);
  const ms = Math.round((totalSeconds % 1) * 100);

  const mStr = m.toString().padStart(2, '0');
  const sStr = s.toString().padStart(2, '0');
  const msStr = ms.toString().padStart(2, '0');

  if (h > 0) {
    return `${h}:${mStr}:${sStr}.${msStr}`;
  }
  return `${mStr}:${sStr}.${msStr}`;
};