import { useState, useEffect } from 'react';
import { useProcessingStore } from '../../../store/processingStore';
import { useVideoStore } from '../../../store/videoStore';
import { dragTime, type ProcessedSubtitle } from '../utils/timelineUtils';

interface DraggedEdge {
  id: number;
  edge: 'start' | 'end';
}

export const useSubtitleDrag = (
  scrollContainerRef: React.RefObject<HTMLDivElement | null>,
  isSnappingEnabled: boolean = true
) => {
  const [draggedEdge, setDraggedEdge] = useState<DraggedEdge | null>(null);

  useEffect(() => {
    if (!draggedEdge) return;

    const handleMouseMove = (e: MouseEvent) => {
      if (!scrollContainerRef.current) return;
      const { metadata, currentFrameIndex } = useVideoStore.getState();
      if (!metadata) return;

      const rect = scrollContainerRef.current.getBoundingClientRect();
      const containerWidth = scrollContainerRef.current.scrollWidth;
      const clickX = e.clientX - rect.left + scrollContainerRef.current.scrollLeft;
      const percent = clickX / containerWidth;
      const duration = metadata.total_frames / metadata.fps;
      const pointerTime = Math.max(0, Math.min(duration, percent * duration));

      const store = useProcessingStore.getState();
      const subtitles = store.subtitles;

      const targets = isSnappingEnabled
        ? [currentFrameIndex / metadata.fps, ...subtitles.filter((s) => s.id !== draggedEdge.id).flatMap((s) => [s.start, s.end])]
        : [];
      const newTime = dragTime(pointerTime, metadata.fps, containerWidth / duration, targets);

      const sub = subtitles.find((s) => s.id === draggedEdge.id);
      if (sub) {
        // The first move records one history step (see beginEdit on mousedown).
        if (draggedEdge.edge === 'start') {
          store.updateSubtitle(sub.id, { start: Math.min(newTime, sub.end - 0.05) });
        } else {
          store.updateSubtitle(sub.id, { end: Math.max(newTime, sub.start + 0.05) });
        }
      }
    };

    const handleMouseUp = () => {
      useProcessingStore.getState().endEdit();
      setDraggedEdge(null);
    };

    window.addEventListener('mousemove', handleMouseMove);
    window.addEventListener('mouseup', handleMouseUp);
    return () => {
      window.removeEventListener('mousemove', handleMouseMove);
      window.removeEventListener('mouseup', handleMouseUp);
    };
  }, [draggedEdge, scrollContainerRef, isSnappingEnabled]);

  const handleEdgeMouseDown = (e: React.MouseEvent, sub: ProcessedSubtitle, edge: 'start' | 'end') => {
    e.stopPropagation();
    useProcessingStore.getState().beginEdit();
    setDraggedEdge({ id: sub.id, edge });
  };

  return { draggedEdge, handleEdgeMouseDown };
};
