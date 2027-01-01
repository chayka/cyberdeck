#!/usr/bin/env python3
"""GNOME top-bar control for the Hailo-10H: temperature while awake, sleep and wake."""

from __future__ import annotations

import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
from gi.repository import AyatanaAppIndicator3 as AppIndicator  # noqa: E402
from gi.repository import Gio, GLib, Gtk  # noqa: E402

APP_ID = "cyberdeck-hailo10h"
ICON = "power-profile-performance-symbolic"
TEMPERATURE_COMMAND = ["/usr/local/bin/hailo10h-temperature"]
#: Each reading opens the chip for a moment, so not more often than useful.
POLL_SECONDS = 30

SYSTEMD = "org.freedesktop.systemd1"
POWER_UNIT = "hailo10h-power.service"
KEEP_AWAKE_UNIT = "hailo10h-keep-awake.service"
OLLAMA_UNIT = "hailo-ollama.service"


class SystemdUnits:
    """Tracks the state of some systemd units over D-Bus, and starts and stops them."""

    def __init__(self, units: list[str], bus_type: Gio.BusType = Gio.BusType.SYSTEM) -> None:
        self._units = units
        self._bus_type = bus_type
        self._bus: Gio.DBusConnection | None = None
        self._unit_states: dict[str, str] = {}

    def connect(self, on_change) -> None:
        self._bus = Gio.bus_get_sync(self._bus_type)
        self._call("Subscribe")
        for unit in self._units:
            self._bus.signal_subscribe(
                SYSTEMD, "org.freedesktop.DBus.Properties", "PropertiesChanged", self._path(unit),
                f"{SYSTEMD}.Unit", Gio.DBusSignalFlags.NONE, self._on_signal, unit, on_change,
            )
        self.reload()

    def state(self, unit: str) -> str:
        """ActiveState: active, activating, deactivating, inactive or failed."""
        return self._unit_states[unit]

    def reload(self) -> None:
        for unit in self._units:
            reply = self._bus.call_sync(
                SYSTEMD, self._path(unit), "org.freedesktop.DBus.Properties", "Get",
                GLib.Variant("(ss)", (f"{SYSTEMD}.Unit", "ActiveState")), None, Gio.DBusCallFlags.NONE, 5000,
            )
            self._unit_states[unit] = reply.unpack()[0]

    # Take the state from the signal: asking about an unloaded unit loads it, which
    # sends this signal again, so asking from here would loop.
    def _on_signal(self, _bus, _sender, _path, _interface, _signal, arguments, unit, on_change) -> None:
        state = arguments.unpack()[1].get("ActiveState")
        if state and state != self._unit_states.get(unit):
            self._unit_states[unit] = state
            on_change()

    def _path(self, unit: str) -> str:
        return self._call("LoadUnit", GLib.Variant("(s)", (unit,)))[0]

    def start(self, unit: str) -> None:
        self._call("StartUnit", GLib.Variant("(ss)", (unit, "replace")))

    def stop(self, unit: str) -> None:
        self._call("StopUnit", GLib.Variant("(ss)", (unit, "replace")))

    def _call(self, method: str, arguments: GLib.Variant | None = None) -> tuple:
        reply = self._bus.call_sync(
            SYSTEMD, "/org/freedesktop/systemd1", f"{SYSTEMD}.Manager", method,
            arguments, None, Gio.DBusCallFlags.NONE, 5000,
        )
        return reply.unpack()


class HailoIndicator:
    """The top-bar item: a label, a status row, and the two switches."""

    def __init__(self, units: SystemdUnits) -> None:
        self._units = units
        self._temperature = ""
        self._reading = False
        self._refresh_queued = False
        self._power_state = ""

        self._indicator = AppIndicator.Indicator.new(APP_ID, ICON, AppIndicator.IndicatorCategory.HARDWARE)
        self._indicator.set_title("Hailo-10H")
        self._status_row = Gtk.MenuItem(label="…", sensitive=False)
        self._wake_item = Gtk.MenuItem(label="Wake and keep awake")
        self._wake_item.connect("activate", lambda _item: self._run(self._wake))
        self._sleep_item = Gtk.MenuItem(label="Sleep now")
        self._sleep_item.connect("activate", lambda _item: self._run(self._sleep))
        quit_item = Gtk.MenuItem(label="Quit")
        quit_item.connect("activate", lambda _item: Gtk.main_quit())
        menu = Gtk.Menu()
        for item in (self._status_row, self._wake_item, self._sleep_item, Gtk.SeparatorMenuItem(), quit_item):
            menu.append(item)
        menu.show_all()
        self._indicator.set_menu(menu)

    def start(self) -> None:
        self._units.connect(self._queue_refresh)
        self._indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
        self._poll()
        GLib.timeout_add_seconds(POLL_SECONDS, self._poll)

    def _poll(self) -> bool:
        self._units.reload()
        self._refresh()
        self._read_temperature()
        return GLib.SOURCE_CONTINUE

    # systemd sends several signals per change; one refresh covers them.
    def _queue_refresh(self) -> None:
        if not self._refresh_queued:
            self._refresh_queued = True
            GLib.timeout_add(200, self._refresh)

    def _refresh(self) -> bool:
        self._refresh_queued = False
        state, previous = self._units.state(POWER_UNIT), self._power_state
        self._power_state = state
        if state != "active":
            self._temperature = ""
        elif previous != "active":
            self._read_temperature()
        kept_awake = self._units.state(KEEP_AWAKE_UNIT) == "active"
        self._show(state, kept_awake, self._units.state(OLLAMA_UNIT) == "active")
        return GLib.SOURCE_REMOVE

    def _show(self, state: str, kept_awake: bool, ollama_running: bool) -> None:
        label, text = {
            "active": (f"AI {self._temperature or 'on'}", "Awake"),
            "activating": ("AI …", "Waking up"),
            "deactivating": ("AI …", "Going to sleep"),
            "failed": ("AI !", "Could not wake or sleep; see journalctl -u hailo10h-power"),
        }.get(state, ("AI", "Asleep"))
        if state == "active":
            text += ": " + ("kept awake" if kept_awake else "hailo-ollama" if ollama_running else "used by a command")
        self._indicator.set_label(label, "AI 100°")
        self._status_row.set_label(text)
        self._wake_item.set_sensitive(not kept_awake)
        self._sleep_item.set_sensitive(state == "active" and (kept_awake or ollama_running))

    def _read_temperature(self) -> None:
        if self._power_state != "active" or self._reading:
            return
        try:
            process = Gio.Subprocess.new(
                TEMPERATURE_COMMAND, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE
            )
        except GLib.Error as error:
            print(error.message, file=sys.stderr, flush=True)
            return
        self._reading = True
        timeout = GLib.timeout_add_seconds(10, process.force_exit)
        process.communicate_utf8_async(None, None, self._on_temperature, timeout)

    def _on_temperature(self, process: Gio.Subprocess, result: Gio.AsyncResult, timeout: int) -> None:
        self._reading = False
        if GLib.MainContext.default().find_source_by_id(timeout):
            GLib.source_remove(timeout)
        _ok, output, _errors = process.communicate_utf8_finish(result)
        self._temperature = f"{float(output):.0f}°" if process.get_successful() and output.strip() else ""
        self._refresh()

    def _wake(self) -> None:
        self._units.start(KEEP_AWAKE_UNIT)

    # Stopping the proxy stops the server behind it; then nothing needs the chip.
    def _sleep(self) -> None:
        self._units.stop(KEEP_AWAKE_UNIT)
        self._units.stop(OLLAMA_UNIT)

    def _run(self, action) -> None:
        try:
            action()
        except GLib.Error as error:
            self._status_row.set_label(error.message)
            print(error.message, file=sys.stderr, flush=True)


def main() -> int:
    indicator = HailoIndicator(SystemdUnits([POWER_UNIT, KEEP_AWAKE_UNIT, OLLAMA_UNIT]))
    indicator.start()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
