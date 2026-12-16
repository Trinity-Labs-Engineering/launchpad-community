from __future__ import annotations

from typing import Any

from webkiosk.usb_transfer import storage_status
from webkiosk.file_manager import FILE_MANAGER


def _category(label: str, size: int, color: str) -> dict[str, Any]:
    return {"label": label, "size": max(0, size), "color": color}


def storage_report() -> dict[str, Any]:
    """Return root-calculated aggregate usage without exposing protected paths."""
    values = storage_status()
    trash_size = FILE_MANAGER.trash_size()
    return {
        "ok": True,
        "userVolume": {
            "total": values["user_total"],
            "used": values["user_used"],
            "available": values["user_available"],
            "categories": [
                _category("Song recordings", values["user_recordings"], "#a78bfa"),
                _category("Downloads", values["user_downloads"], "#38bdf8"),
                _category("Update bundles", values["user_updates"], "#f59e0b"),
                _category("Imports", values["user_imports"], "#34d399"),
                _category("Trash", trash_size, "#f87171"),
                _category("Other user files", values["user_other"] - trash_size, "#94a3b8"),
            ],
        },
        "trashSize": trash_size,
        "dataPartition": {
            "total": values["data_total"],
            "used": values["data_used"],
            "available": values["data_available"],
            "categories": [
                _category("Transfer drive reservation", values["data_transfer_image"], "#fb7185"),
                _category("Artemis app data", values["data_app"], "#60a5fa"),
                _category("Logs", values["data_logs"], "#fbbf24"),
                _category("System data", values["data_system"], "#c084fc"),
                _category("Settings and cache", values["data_settings"], "#22c55e"),
                _category("Other protected data", values["data_other"], "#64748b"),
            ],
        },
        "message": "Storage figures are root-calculated summaries. Protected Artemis files are never exposed here.",
    }
