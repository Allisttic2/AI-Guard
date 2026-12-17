"""Turn per-frame detections into appeared/disappeared events.

The message contract (shared/message_schema.md) says: publish an event only
when something changes, never every frame. This tracker keeps one track per
visible object and matches them frame to frame by bounding-box overlap (IoU).

A track survives a few frames without a match (the grace period) so that
flickering detections do not spam the server with disappear/appear pairs.
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_IOU_THRESHOLD = 0.3
DEFAULT_GRACE_FRAMES = 12  # ~0.4 s at 30 fps


@dataclass
class Event:
    """One change to publish on t4/detections."""

    object: str
    event: str  # "appeared" or "disappeared"
    confidence: float


def iou(a, b) -> float:
    """Intersection over union of two (x1, y1, x2, y2) boxes."""
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


class _Track:
    __slots__ = ("class_name", "bbox", "confidence", "missed", "track_id")

    def __init__(self, class_name: str, bbox, confidence: float, track_id: int):
        self.class_name = class_name
        self.bbox = bbox
        self.confidence = confidence  # highest seen while the object is tracked
        self.missed = 0
        self.track_id = track_id


class EventTracker:
    """Feed it detections per frame; it returns the events caused by changes."""

    def __init__(
        self,
        classes: list[str],
        iou_threshold: float = DEFAULT_IOU_THRESHOLD,
        grace_frames: int = DEFAULT_GRACE_FRAMES,
    ):
        # Keep the caller's list object so runtime toggling (ClassControl) is
        # reflected in counts() without rebuilding the tracker.
        self.classes = classes
        self.iou_threshold = iou_threshold
        self.grace_frames = grace_frames
        self._tracks: list[_Track] = []
        self._next_id = 1

    def update(self, detections) -> list[Event]:
        """Process one frame's detections. Returns the events for this frame."""
        events: list[Event] = []

        # 1. Match existing tracks to detections (greedy, best IoU first,
        #    only within the same class).
        matched_tracks: set[int] = set()
        matched_dets: set[int] = set()
        candidates = []
        for ti, track in enumerate(self._tracks):
            for di, det in enumerate(detections):
                if det.class_name != track.class_name:
                    continue
                score = iou(track.bbox, det.bbox)
                if score >= self.iou_threshold:
                    candidates.append((score, ti, di))
        candidates.sort(key=lambda c: c[0], reverse=True)
        for _score, ti, di in candidates:
            if ti in matched_tracks or di in matched_dets:
                continue
            matched_tracks.add(ti)
            matched_dets.add(di)
            track, det = self._tracks[ti], detections[di]
            track.bbox = det.bbox
            track.confidence = max(track.confidence, det.confidence)
            track.missed = 0

        # 2. Expire tracks that have been missing longer than the grace period.
        kept = []
        for ti, track in enumerate(self._tracks):
            if ti in matched_tracks:
                kept.append(track)
                continue
            track.missed += 1
            if track.missed > self.grace_frames:
                events.append(Event(track.class_name, "disappeared", track.confidence))
            else:
                kept.append(track)
        self._tracks = kept

        # 3. Unmatched detections start new tracks.
        for di, det in enumerate(detections):
            if di in matched_dets:
                continue
            self._tracks.append(_Track(det.class_name, det.bbox, det.confidence, self._next_id))
            self._next_id += 1
            events.append(Event(det.class_name, "appeared", det.confidence))

        return events

    def counts(self) -> dict[str, int]:
        """Tracks per class right now. Every class is always included, also 0."""
        result = {name: 0 for name in self.classes}
        for track in self._tracks:
            if track.class_name in result:
                result[track.class_name] += 1
        return result