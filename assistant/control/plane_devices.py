"""Devices in the mesh: registration, heartbeats, and letting one go.

One of the domain halves of `ControlPlane`; `service.py` mixes these
methods into it. Nothing here runs on its own.
"""

import logging
import platform
import socket
from assistant.control.models import (
    Device,
    DeviceStatus,
    EventType,
    now,
)


class DeviceMethods:
    """Devices: which machines and phones are registered, alive, and named."""

    def _register_local_device(self):
        """Make sure the machine VAVE runs on is always a known device."""
        name = socket.gethostname() or "This computer"
        for device in self.store.list_devices():
            if device.name == name and device.kind == "computer":
                device.status = DeviceStatus.ONLINE
                device.last_seen = now()
                return self.store.save_device(device)

        device = Device(name=name, kind="computer",
                        platform=platform.system().lower(),
                        status=DeviceStatus.ONLINE)
        return self.store.save_device(device)

    def register_device(self, name, kind="computer", platform_name="",
                        capabilities=None):
        device = Device(name=name, kind=kind, platform=platform_name,
                        capabilities=list(capabilities or []))
        self.store.save_device(device)
        self.record(f"{device.name} connected.", EventType.DEVICE_CONNECTED,
                    metadata={"device_id": device.id})
        return device

    def device_heartbeat(self, device_id, capabilities=None):
        """A device says it is still here, and what it can do."""
        device = self.store.get_device(device_id)
        if device is None:
            return None

        was_offline = device.status == DeviceStatus.OFFLINE
        device.last_seen = now()
        device.status = DeviceStatus.ONLINE
        if capabilities is not None:
            device.capabilities = list(capabilities)
        self.store.save_device(device)

        if was_offline:
            self.record(f"{device.name} is back.", EventType.DEVICE_CONNECTED,
                        metadata={"device_id": device.id})
        return device

    def list_devices(self):
        self.sweep()
        return self.store.list_devices()

    def forget_device(self, device_id):
        """Remove a device and its stored token. Returns False if unknown."""
        device = self.store.get_device(device_id)
        if device is None:
            return False
        if device.id == self.local_device.id:
            return False
        self.store.delete_device(device_id)
        self.record(f"{device.name} was forgotten.",
                    EventType.DEVICE_DISCONNECTED,
                    metadata={"device_id": device_id})
        return True

    def forget_offline_devices(self):
        """Remove every offline device except this computer. Returns the count."""
        local_id = self.local_device.id
        removed = 0
        for device in self.store.list_devices():
            if device.id == local_id or device.status != DeviceStatus.OFFLINE:
                continue
            if self.store.delete_device(device.id):
                removed += 1
        if removed:
            self.record(f"Forgot {removed} offline device"
                        + ("s." if removed != 1 else "."))
        return removed

    def rename_device(self, device_id, name):
        """Give a device a name the user recognises. False if unknown/blank."""
        clean = (name or "").strip()[:60]
        if not clean:
            return False
        device = self.store.get_device(device_id)
        if device is None:
            return False
        previous = device.name or "device"
        if previous == clean:
            return True
        device.name = clean
        self.store.save_device(device)
        self.record(f"{previous} was renamed to {clean}.",
                    metadata={"device_id": device_id})
        return True
