"""Runtime control of which object classes the pipeline detects.

The detector and the tracker share one list object (ClassControl.active) that
this class mutates in place, so toggling a class from the dashboard takes
effect immediately: the detector stops reporting it, existing tracks expire
through the normal grace period (publishing a "disappeared" event), and the
status counts drop it.

No OpenCV, MQTT or camera needed — pure stdlib, unit-testable anywhere.
"""

from __future__ import annotations

import threading


class ClassControl:
    """Holds the full class list and the subset that is currently enabled."""

    def __init__(self, all_classes: list[str]):
        if not all_classes:
            raise ValueError("at least one class is required")
        self._all = list(all_classes)
        self._enabled = set(all_classes)
        self._lock = threading.Lock()
        # detector/tracker keep a reference to this list and see mutations
        self.active: list[str] = list(all_classes)

    @property
    def all(self) -> list[str]:
        return list(self._all)

    def enabled(self) -> list[str]:
        """Enabled classes, in the order of the full list."""
        with self._lock:
            return [name for name in self._all if name in self._enabled]

    def is_enabled(self, name: str) -> bool:
        with self._lock:
            return name in self._enabled

    def apply(self, enabled: list[str]) -> None:
        """Switch to exactly this set of classes (must be a subset of all)."""
        unknown = [name for name in enabled if name not in self._all]
        if unknown:
            raise ValueError(f"unknown classes: {', '.join(unknown)}")
        with self._lock:
            self._enabled = set(enabled)
            self.active[:] = [name for name in self._all if name in self._enabled]

    def toggle(self, name: str) -> None:
        """Flip one class; raises ValueError for unknown names."""
        if name not in self._all:
            raise ValueError(f"unknown class: {name}")
        with self._lock:
            if name in self._enabled:
                self._enabled.discard(name)
            else:
                self._enabled.add(name)
            self.active[:] = [c for c in self._all if c in self._enabled]

    def state(self) -> dict:
        return {"all": self.all, "enabled": self.enabled()}
