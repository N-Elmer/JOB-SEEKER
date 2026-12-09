"""The tray icon and its menu (verified in S6): the StatusNotifierItem and dbusmenu protocols published
over D-Bus with GLib's own D-Bus support (the system's `gi`), registered with the desktop's
StatusNotifierWatcher (GNOME: the AppIndicator extension; KDE: built in). No tray library.

The menu is rebuilt from `menu()` whenever the desktop asks, so labels follow the app's state;
`refresh()` tells the desktop to ask again. Its GLib main loop runs in the main thread (`run()`)."""

from __future__ import annotations

import logging
import os
import signal
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from src.service.notify import Note, Notifier  # noqa: E402

ITEM_PATH, MENU_PATH = "/StatusNotifierItem", "/MenuBar"
WATCHER = "org.kde.StatusNotifierWatcher"
MENU_IFACE = "com.canonical.dbusmenu"
XML = """<node>
 <interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
  <property name="WindowId" type="i" access="read"/><property name="IconName" type="s" access="read"/>
  <property name="IconThemePath" type="s" access="read"/><property name="ItemIsMenu" type="b" access="read"/>
  <property name="Menu" type="o" access="read"/><property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
  <signal name="NewTitle"/><signal name="NewIcon"/><signal name="NewToolTip"/>
  <signal name="NewStatus"><arg type="s"/></signal>
 </interface>
 <interface name="com.canonical.dbusmenu">
  <property name="Version" type="u" access="read"/><property name="TextDirection" type="s" access="read"/>
  <property name="Status" type="s" access="read"/><property name="IconThemePath" type="as" access="read"/>
  <method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
   <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
  <method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/>
   <arg type="a(ia{sv})" direction="out"/></method>
  <method name="GetProperty"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
  <method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/>
   <arg type="u" direction="in"/></method>
  <method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
  <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
  <method name="AboutToShowGroup"><arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/></method>
  <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
  <signal name="ItemsPropertiesUpdated"><arg type="a(ia{sv})"/><arg type="a(ias)"/></signal>
 </interface>
</node>"""
log = logging.getLogger("tray")

# a menu entry: (label, action); (None, None) is a separator
Menu = Callable[[], list[tuple[str | None, Callable[[], None] | None]]]


def session_bus() -> Gio.DBusConnection | None:
    try:
        return Gio.bus_get_sync(Gio.BusType.SESSION)
    except GLib.Error as e:
        log.warning("no session bus, so no tray icon: %s", e.message)
        return None


def claim_name(bus: Gio.DBusConnection, name: str) -> bool:
    """Own a well-known name for as long as this process lives; False if another process owns it
    (the app is already running)."""
    reply = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                          GLib.Variant("(su)", (name, 4)), GLib.VariantType("(u)"),  # 4: do not queue
                          Gio.DBusCallFlags.NONE, 5000, None)
    return reply.unpack()[0] in (1, 4)  # primary owner, or already ours


class Tray:
    def __init__(self, bus: Gio.DBusConnection, menu: Menu, icon: Path, title: str = "Job Seeker"):
        self.bus, self.menu, self.icon, self.title = bus, menu, icon, title
        self.name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self.loop = GLib.MainLoop()
        self.revision = 1

    def run(self) -> None:
        """Publish the item, register it whenever a tray host is there (also after the desktop
        restarts), and serve the menu until quit() or SIGINT or SIGTERM."""
        node = Gio.DBusNodeInfo.new_for_xml(XML)
        ids = [self.bus.register_object(path, iface, self._method, self._prop, None)
               for iface, path in zip(node.interfaces, (ITEM_PATH, MENU_PATH))]
        own = Gio.bus_own_name_on_connection(self.bus, self.name, Gio.BusNameOwnerFlags.NONE, None, None)
        watch = Gio.bus_watch_name_on_connection(self.bus, WATCHER, Gio.BusNameWatcherFlags.NONE,
                                                 self._register, lambda *a: log.info("tray host gone"))
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self.quit)
        try:
            self.loop.run()
        finally:
            Gio.bus_unwatch_name(watch)
            Gio.bus_unown_name(own)
            for i in ids:
                self.bus.unregister_object(i)

    def quit(self) -> bool:
        self.loop.quit()
        return GLib.SOURCE_REMOVE

    def refresh(self) -> None:
        """The menu's labels changed (any thread): the desktop reads the layout again."""
        def emit():
            self.revision += 1
            self.bus.emit_signal(None, MENU_PATH, MENU_IFACE, "LayoutUpdated", GLib.Variant("(ui)", (self.revision, 0)))
            return GLib.SOURCE_REMOVE
        GLib.idle_add(emit)

    def _register(self, conn, name, owner) -> None:
        try:
            self.bus.call_sync(WATCHER, "/StatusNotifierWatcher", WATCHER, "RegisterStatusNotifierItem",
                               GLib.Variant("(s)", (self.name,)), None, Gio.DBusCallFlags.NONE, 5000, None)
            log.info("tray icon registered")
        except GLib.Error as e:
            log.warning("the tray host refused the icon: %s", e.message)

    def entries(self) -> list[tuple[int, str | None, Callable[[], None] | None]]:
        return [(i, label, action) for i, (label, action) in enumerate(self.menu(), start=1)]

    def layout(self):
        def child(i, label):
            props = {"type": GLib.Variant("s", "separator")} if label is None else \
                {"label": GLib.Variant("s", label), "enabled": GLib.Variant("b", True)}
            return GLib.Variant("(ia{sv}av)", (i, props, []))
        return (0, {"children-display": GLib.Variant("s", "submenu")}, [child(i, l) for i, l, _ in self.entries()])

    def click(self, item_id: int) -> None:
        for i, label, action in self.entries():
            if i == item_id and action:
                log.info("tray: %s", label)
                try:
                    action()
                except Exception:  # noqa: BLE001  one failing action must not take the tray down
                    log.exception("tray action %s failed", label)
                return

    def _method(self, conn, sender, path, iface, name, params, invocation):
        if name == "GetLayout":
            invocation.return_value(GLib.Variant("(u(ia{sv}av))", (self.revision, self.layout())))
        elif name == "GetGroupProperties":
            wanted = params.unpack()[0]
            rows = [(i, {"label": GLib.Variant("s", l)} if l else {"type": GLib.Variant("s", "separator")})
                    for i, l, _ in self.entries() if not wanted or i in wanted]
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (rows,)))
        elif name == "Event":
            item_id, event = params.unpack()[:2]
            if event == "clicked":
                self.click(item_id)
            invocation.return_value(None)
        elif name == "EventGroup":
            for item_id, event, _, _ in params.unpack()[0]:
                if event == "clicked":
                    self.click(item_id)
            invocation.return_value(GLib.Variant("(ai)", ([],)))
        elif name == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif name == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        elif name == "GetProperty":
            item_id, _ = params.unpack()
            label = next((l for i, l, _ in self.entries() if i == item_id), None)
            invocation.return_value(GLib.Variant("(v)", (GLib.Variant("s", label or ""),)))
        else:  # Activate, SecondaryActivate, ContextMenu, Scroll: the menu is the whole interaction
            invocation.return_value(None)

    def _prop(self, conn, sender, path, iface, name):
        if iface == MENU_IFACE:
            return {"Version": GLib.Variant("u", 3), "TextDirection": GLib.Variant("s", "ltr"),
                    "Status": GLib.Variant("s", "normal"), "IconThemePath": GLib.Variant("as", [])}.get(name)
        return {
            "Category": GLib.Variant("s", "ApplicationStatus"), "Id": GLib.Variant("s", "job-seeker"),
            "Title": GLib.Variant("s", self.title), "Status": GLib.Variant("s", "Active"),
            "WindowId": GLib.Variant("i", 0), "IconName": GLib.Variant("s", self.icon.stem),
            "IconThemePath": GLib.Variant("s", str(self.icon.parent)), "ItemIsMenu": GLib.Variant("b", True),
            "Menu": GLib.Variant("o", MENU_PATH),
            "ToolTip": GLib.Variant("(sa(iiay)ss)", (self.icon.stem, [], self.title, "")),
        }.get(name)


NOTIFY = "org.freedesktop.Notifications"
NOTIFY_PATH = "/org/freedesktop/Notifications"


class DesktopNotifier(Notifier):
    """Desktop notifications (D6) over the same D-Bus: the freedesktop Notifications service, which
    GNOME and KDE provide. A click on one runs `on_click` (the Inbox). Built in the main thread, so
    the click is heard in the tray's loop; `send` may be called from any thread."""

    def __init__(self, bus: Gio.DBusConnection, icon: Path, on_click: Callable[[], None]):
        self.bus, self.icon, self.on_click = bus, str(icon), on_click
        self.sent: set[int] = set()
        bus.signal_subscribe(NOTIFY, NOTIFY, "ActionInvoked", NOTIFY_PATH, None, Gio.DBusSignalFlags.NONE, self._action)

    def send(self, note: Note) -> None:
        title, body = note.title, note.body
        try:
            reply = self.bus.call_sync(NOTIFY, NOTIFY_PATH, NOTIFY, "Notify",
                                       GLib.Variant("(susssasa{sv}i)", ("Job Seeker", 0, self.icon, title, body,
                                                                        ["default", "Open"], {}, -1)),
                                       GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 5000, None)
            self.sent.add(reply.unpack()[0])
        except GLib.Error as e:  # no notification service: the Inbox still shows everything
            log.warning("no desktop notification: %s", e.message)

    def _action(self, conn, sender, path, iface, signal_name, params) -> None:
        note, _key = params.unpack()
        if note in self.sent:
            self.on_click()
