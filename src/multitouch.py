"""
macOS MultitouchSupport.framework bridge for Apple Magic Mouse (familyID=112/113).
Strictly ignores the built-in MacBook Trackpad (built_in=True) so only the connected
Magic Mouse triggers gestures.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
from typing import Any

from aqt.qt import QObject, QTimer, pyqtSignal

MT_PATH = "/System/Library/PrivateFrameworks/MultitouchSupport.framework/MultitouchSupport"
CF_PATH = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"

FAMILY_ID_MAGIC_MOUSE = 112
FAMILY_ID_MAGIC_MOUSE_ALT = 113


class MTPoint(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_float),
        ("y", ctypes.c_float),
    ]


class MTVector(ctypes.Structure):
    _fields_ = [
        ("position", MTPoint),
        ("velocity", MTPoint),
    ]


class MTTouch(ctypes.Structure):
    _fields_ = [
        ("frame", ctypes.c_int32),
        ("timestamp", ctypes.c_double),
        ("pathIndex", ctypes.c_int32),
        ("state", ctypes.c_int32),
        ("fingerID", ctypes.c_int32),
        ("handID", ctypes.c_int32),
        ("normalizedVector", MTVector),
        ("zTotal", ctypes.c_float),
        ("field9", ctypes.c_int32),
        ("angle", ctypes.c_float),
        ("majorAxis", ctypes.c_float),
        ("minorAxis", ctypes.c_float),
        ("absoluteVector", MTVector),
        ("field14", ctypes.c_int32),
        ("field15", ctypes.c_int32),
        ("zDensity", ctypes.c_float),
    ]


MTContactCallbackFunction = ctypes.CFUNCTYPE(
    ctypes.c_int,
    ctypes.c_void_p,
    ctypes.POINTER(MTTouch),
    ctypes.c_int,
    ctypes.c_double,
    ctypes.c_int,
)


@dataclass
class TouchPoint:
    finger_id: int
    state: int
    x: float
    y: float
    vx: float
    vy: float
    z_total: float
    major_axis: float
    minor_axis: float
    angle: float


@dataclass
class TouchFrame:
    timestamp: float
    frame_id: int
    device_family: int
    touches: list[TouchPoint]


class MagicMouseListener(QObject):
    """
    Listens exclusively to external Apple Magic Mouse hardware via MultitouchSupport.framework
    and emits TouchFrame objects onto the Qt main thread.
    Automatically reconnects if the Magic Mouse wakes from Bluetooth sleep.
    """

    frame_received = pyqtSignal(object)          # TouchFrame
    connection_changed = pyqtSignal(bool, str)   # (is_connected, status_text)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._mt_lib: Any = None
        self._cf_lib: Any = None
        self._active_devices: list[tuple[int, int]] = []
        self._callback_ref: Any = None
        self._running = False
        self.is_connected = False
        self.status_text = "Non inizializzato"

        try:
            self._mt_lib = ctypes.CDLL(MT_PATH)
            self._cf_lib = ctypes.CDLL(CF_PATH)
            self._setup_bindings()
        except Exception as err:
            self.status_text = f"Framework MultitouchSupport non disponibile: {err}"

        # Periodic Bluetooth wake/reconnect check every 5 seconds
        self._watchdog = QTimer(self)
        self._watchdog.timeout.connect(self._check_devices)

    def _setup_bindings(self) -> None:
        self._mt_lib.MTDeviceCreateList.restype = ctypes.c_void_p
        self._cf_lib.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        self._cf_lib.CFArrayGetCount.restype = ctypes.c_long
        self._cf_lib.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
        self._cf_lib.CFArrayGetValueAtIndex.restype = ctypes.c_void_p

        self._mt_lib.MTDeviceIsBuiltIn.argtypes = [ctypes.c_void_p]
        self._mt_lib.MTDeviceIsBuiltIn.restype = ctypes.c_bool

        self._mt_lib.MTDeviceGetFamilyID.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_int),
        ]
        self._mt_lib.MTDeviceGetFamilyID.restype = ctypes.c_int

        self._mt_lib.MTRegisterContactFrameCallback.argtypes = [
            ctypes.c_void_p,
            MTContactCallbackFunction,
        ]
        self._mt_lib.MTRegisterContactFrameCallback.restype = None

        self._mt_lib.MTUnregisterContactFrameCallback.argtypes = [
            ctypes.c_void_p,
            MTContactCallbackFunction,
        ]
        self._mt_lib.MTUnregisterContactFrameCallback.restype = None

        self._mt_lib.MTDeviceStart.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self._mt_lib.MTDeviceStart.restype = ctypes.c_int

        self._mt_lib.MTDeviceStop.argtypes = [ctypes.c_void_p]
        self._mt_lib.MTDeviceStop.restype = ctypes.c_int

    def discover_magic_mice(self) -> list[dict]:
        """Returns ONLY external Magic Mouse devices (never the built-in MacBook trackpad)."""
        if not self._mt_lib or not self._cf_lib:
            return []
        dev_list = self._mt_lib.MTDeviceCreateList()
        if not dev_list:
            return []
        count = self._cf_lib.CFArrayGetCount(dev_list)
        mice = []
        for i in range(count):
            dev = self._cf_lib.CFArrayGetValueAtIndex(dev_list, i)
            built_in = bool(self._mt_lib.MTDeviceIsBuiltIn(dev))
            if built_in:
                continue  # Strictly ignore internal MacBook Trackpad
            fam = ctypes.c_int(0)
            self._mt_lib.MTDeviceGetFamilyID(dev, ctypes.byref(fam))
            if fam.value in (FAMILY_ID_MAGIC_MOUSE, FAMILY_ID_MAGIC_MOUSE_ALT):
                mice.append({"ptr": dev, "family_id": fam.value})
        return mice

    def start(self) -> bool:
        if not self._mt_lib:
            return False
        self._bind_devices()
        if not self._watchdog.isActive():
            self._watchdog.start(5000)
        return self.is_connected

    def _check_devices(self) -> None:
        mice = self.discover_magic_mice()
        current_ptrs = {ptr for ptr, _ in self._active_devices}
        new_ptrs = {m["ptr"] for m in mice}
        if current_ptrs != new_ptrs:
            self._bind_devices()

    def _bind_devices(self) -> None:
        self._unbind_devices()
        mice = self.discover_magic_mice()
        if not mice:
            self.is_connected = False
            self.status_text = "Magic Mouse non rilevato (in standby o disconnesso)"
            self.connection_changed.emit(False, self.status_text)
            return

        @MTContactCallbackFunction
        def _c_callback(_device_ptr, touches_ptr, num_fingers, timestamp, frame):
            try:
                pts: list[TouchPoint] = []
                for i in range(num_fingers):
                    t = touches_ptr[i]
                    pts.append(
                        TouchPoint(
                            finger_id=int(t.fingerID),
                            state=int(t.state),
                            x=float(t.normalizedVector.position.x),
                            y=float(t.normalizedVector.position.y),
                            vx=float(t.normalizedVector.velocity.x),
                            vy=float(t.normalizedVector.velocity.y),
                            z_total=float(t.zTotal),
                            major_axis=float(t.majorAxis),
                            minor_axis=float(t.minorAxis),
                            angle=float(t.angle),
                        )
                    )
                tf = TouchFrame(
                    timestamp=float(timestamp),
                    frame_id=int(frame),
                    device_family=FAMILY_ID_MAGIC_MOUSE,
                    touches=pts,
                )
                self.frame_received.emit(tf)
            except Exception:
                pass
            return 0

        self._callback_ref = _c_callback
        for m in mice:
            dev_ptr = m["ptr"]
            try:
                self._mt_lib.MTRegisterContactFrameCallback(dev_ptr, self._callback_ref)
                self._mt_lib.MTDeviceStart(dev_ptr, 0)
                self._active_devices.append((dev_ptr, m["family_id"]))
            except Exception:
                pass

        self._running = bool(self._active_devices)
        self.is_connected = self._running
        if self.is_connected:
            self.status_text = f"Magic Mouse Connesso (familyID={mice[0]['family_id']})"
        else:
            self.status_text = "Errore aggancio Magic Mouse"
        self.connection_changed.emit(self.is_connected, self.status_text)

    def _unbind_devices(self) -> None:
        for dev_ptr, _ in self._active_devices:
            try:
                if self._callback_ref is not None:
                    self._mt_lib.MTUnregisterContactFrameCallback(dev_ptr, self._callback_ref)
                self._mt_lib.MTDeviceStop(dev_ptr)
            except Exception:
                pass
        self._active_devices.clear()
        self._running = False

    def stop(self) -> None:
        self._watchdog.stop()
        self._unbind_devices()
        self.is_connected = False
        self.status_text = "Disattivato"
        self.connection_changed.emit(False, self.status_text)
