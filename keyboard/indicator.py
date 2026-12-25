#!/usr/bin/env python3
"""GNOME top-bar battery indicator for the NuPhy Air60 V2 over Bluetooth."""

from __future__ import annotations

import os
import sys
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
gi.require_version("UPowerGlib", "1.0")
from gi.repository import AyatanaAppIndicator3 as AppIndicator  # noqa: E402
from gi.repository import Gio, Gtk, UPowerGlib  # noqa: E402

APP_ID = "cyberdeck-keyboard"
ICON = "input-keyboard-symbolic"
#: Prefix, because the keyboard appends its Bluetooth slot ("-1", "-2", ...).
MODEL_PREFIX = "NuPhy Air60 V2"


class KeyboardIndicator:
    def __init__(self) -> None:
        self._device: UPowerGlib.Device | None = None
        self._handler = 0

        self._indicator = AppIndicator.Indicator.new(
            APP_ID, ICON, AppIndicator.IndicatorCategory.HARDWARE
        )
        self._indicator.set_title("Keyboard battery")

        # AppIndicator shows nothing at all without a menu attached.
        self._model_row = Gtk.MenuItem(label="…", sensitive=False)
        self._updated_row = Gtk.MenuItem(label="…", sensitive=False)
        quit_item = Gtk.MenuItem(label="Quit")
        quit_item.connect("activate", lambda _w: Gtk.main_quit())
        menu = Gtk.Menu()
        for item in (self._model_row, self._updated_row, Gtk.SeparatorMenuItem(), quit_item):
            menu.append(item)
        menu.show_all()
        self._indicator.set_menu(menu)

        self._client = UPowerGlib.Client.new()
        self._client.connect("device-added", lambda _c, dev: self._attach(dev))
        self._client.connect("device-removed", lambda _c, path: self._detach(path))
        # Deprecated, but get_devices2() segfaults through PyGObject (UPower 1.91.1).
        for device in self._client.get_devices():
            self._attach(device)

    def _attach(self, device: UPowerGlib.Device) -> None:
        if not (device.props.model or "").startswith(MODEL_PREFIX):
            return
        if self._device is not None:
            self._device.disconnect(self._handler)
        self._device = device
        # update-time also changes when a reading repeats the same percentage.
        self._handler = device.connect("notify", self._on_notify)
        print(f"connected: {device.props.model}", flush=True)
        self._refresh()
        self._indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)

    def _detach(self, path: str) -> None:
        if self._device is None or self._device.get_object_path() != path:
            return
        self._device.disconnect(self._handler)
        self._device = None
        print("disconnected", flush=True)
        self._indicator.set_status(AppIndicator.IndicatorStatus.PASSIVE)

    def _on_notify(self, _device: UPowerGlib.Device, prop) -> None:
        if prop.name in ("percentage", "update-time"):
            self._refresh()

    def _refresh(self) -> None:
        props = self._device.props
        label = f"{props.percentage:.0f}%"
        updated = time.strftime("%a %H:%M", time.localtime(props.update_time))
        self._indicator.set_label(label, "100%")
        self._model_row.set_label(f"{props.model}: {label}")
        self._updated_row.set_label(f"Last reading: {updated}")
        # UPower keeps no history for this device, so the journal is the record.
        print(f"battery: {label} (reading from {updated})", flush=True)


def _on_upower_vanished(_conn, _name) -> None:
    # Our client would go stale silently; let systemd start a fresh one.
    print("UPower went away, exiting for a restart", file=sys.stderr, flush=True)
    os._exit(1)


def main() -> int:
    indicator = KeyboardIndicator()  # noqa: F841  (keeps the signal handlers alive)
    Gio.bus_watch_name(
        Gio.BusType.SYSTEM,
        "org.freedesktop.UPower",
        Gio.BusNameWatcherFlags.NONE,
        None,
        _on_upower_vanished,
    )
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
