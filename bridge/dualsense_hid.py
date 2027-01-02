"""Leitura nativa da bateria do DualSense / DualSense Edge conectado ao PC (USB ou Bluetooth).

100% Python stdlib + ctypes (hid.dll / setupapi.dll / kernel32.dll + zlib.crc32).
Quando o controle esta pareado diretamente no PS5 (nao no PC), informa honestamente
que nao e possivel ler a bateria pelo notebook. Nunca expoe MAC, serial ou path HID.
"""

from __future__ import annotations

import os
import zlib

SONY_VID = 0x054C
DUALSENSE_PIDS = {
    0x0CE6: "DualSense",
    0x0DF2: "DualSense Edge",
}


def decode_dualsense_battery_report(buf: bytes) -> dict | None:
    """Decodifica relatorio HID USB (0x01, len>=64) ou Bluetooth (0x31, len>=78 + CRC-32)."""
    if not buf or len(buf) < 64:
        return None
    rid = buf[0]
    if rid == 0x01 and len(buf) >= 64:
        conexao = "USB"
        status0 = buf[53]
    elif rid == 0x31 and len(buf) >= 78:
        expected = int.from_bytes(buf[74:78], "little")
        calc = zlib.crc32(b"\xA1" + bytes(buf[:74])) & 0xFFFFFFFF
        if calc != expected:
            return None
        conexao = "Bluetooth"
        status0 = buf[54]
    else:
        return None

    raw_level = status0 & 0x0F
    charging_nibble = (status0 >> 4) & 0x0F
    if charging_nibble == 0x0:
        return {"disponivel": True, "percent": min(raw_level * 10 + 5, 100), "carregando": False, "cheia": False, "conexao": conexao, "status": "ok"}
    if charging_nibble == 0x1:
        return {"disponivel": True, "percent": min(raw_level * 10 + 5, 100), "carregando": True, "cheia": False, "conexao": conexao, "status": "carregando"}
    if charging_nibble == 0x2:
        return {"disponivel": True, "percent": 100, "carregando": False, "cheia": True, "conexao": conexao, "status": "cheia"}
    return {"disponivel": True, "percent": None, "carregando": False, "cheia": False, "conexao": conexao, "status": "erro_carregamento"}


def read_dualsense_batteries() -> list[dict]:
    """Enumera DualSense via HID nativo do Windows; nunca expoe MAC/path/serial."""
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes

    hid = ctypes.WinDLL("hid", use_last_error=True)
    setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _GUID(ctypes.Structure):
        _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort), ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]

    class _SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("InterfaceClassGuid", _GUID), ("Flags", wintypes.DWORD), ("Reserved", ctypes.c_void_p)]

    class _HIDD_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Size", wintypes.ULONG), ("VendorID", wintypes.USHORT), ("ProductID", wintypes.USHORT), ("VersionNumber", wintypes.USHORT)]

    class _HIDP_CAPS(ctypes.Structure):
        _fields_ = [
            ("Usage", wintypes.USHORT), ("UsagePage", wintypes.USHORT),
            ("InputReportByteLength", wintypes.USHORT), ("OutputReportByteLength", wintypes.USHORT),
            ("FeatureReportByteLength", wintypes.USHORT), ("Reserved", wintypes.USHORT * 17),
            ("NumberLinkCollectionNodes", wintypes.USHORT), ("NumberInputButtonCaps", wintypes.USHORT),
            ("NumberInputValueCaps", wintypes.USHORT), ("NumberInputDataIndices", wintypes.USHORT),
            ("NumberOutputButtonCaps", wintypes.USHORT), ("NumberOutputValueCaps", wintypes.USHORT),
            ("NumberOutputDataIndices", wintypes.USHORT), ("NumberFeatureButtonCaps", wintypes.USHORT),
            ("NumberFeatureValueCaps", wintypes.USHORT), ("NumberFeatureDataIndices", wintypes.USHORT),
        ]

    class _OVERLAPPED(ctypes.Structure):
        _fields_ = [("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p), ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD), ("hEvent", wintypes.HANDLE)]

    DIGCF_PRESENT = 0x02
    DIGCF_DEVICEINTERFACE = 0x10
    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    FILE_SHARE_READ = 0x01
    FILE_SHARE_WRITE = 0x02
    OPEN_EXISTING = 3
    FILE_FLAG_OVERLAPPED = 0x40000000
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    guid = _GUID()
    hid.HidD_GetHidGuid(ctypes.byref(guid))
    hdev = setupapi.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
    if not hdev or hdev == INVALID_HANDLE_VALUE:
        return []

    found: list[dict] = []
    try:
        idx = 0
        ifd = _SP_DEVICE_INTERFACE_DATA()
        ifd.cbSize = ctypes.sizeof(_SP_DEVICE_INTERFACE_DATA)
        while setupapi.SetupDiEnumDeviceInterfaces(hdev, None, ctypes.byref(guid), idx, ctypes.byref(ifd)):
            idx += 1
            req = wintypes.DWORD(0)
            setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(ifd), None, 0, ctypes.byref(req), None)
            if req.value <= 4 or req.value > 2048:
                continue
            detail_buf = ctypes.create_string_buffer(req.value)
            # cbSize = 8 on x64, 6 on x86
            ctypes.cast(detail_buf, ctypes.POINTER(wintypes.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            if not setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(ifd), detail_buf, req.value, None, None):
                continue
            dev_path = ctypes.wstring_at(ctypes.addressof(detail_buf) + 4)
            handle = kernel32.CreateFileW(dev_path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, FILE_FLAG_OVERLAPPED, None)
            if not handle or handle == INVALID_HANDLE_VALUE:
                handle = kernel32.CreateFileW(dev_path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, FILE_FLAG_OVERLAPPED, None)
            if not handle or handle == INVALID_HANDLE_VALUE:
                continue
            try:
                attrs = _HIDD_ATTRIBUTES()
                attrs.Size = ctypes.sizeof(_HIDD_ATTRIBUTES)
                if not hid.HidD_GetAttributes(handle, ctypes.byref(attrs)):
                    continue
                if attrs.VendorID != SONY_VID or attrs.ProductID not in DUALSENSE_PIDS:
                    continue
                model = DUALSENSE_PIDS[attrs.ProductID]
                preparsed = ctypes.c_void_p()
                in_len = 78
                if hid.HidD_GetPreparsedData(handle, ctypes.byref(preparsed)):
                    try:
                        caps = _HIDP_CAPS()
                        if hid.HidP_GetCaps(preparsed, ctypes.byref(caps)) == 0x00110000:
                            if caps.UsagePage != 0x01 or caps.Usage != 0x05:
                                continue
                            in_len = max(64, int(caps.InputReportByteLength))
                    finally:
                        hid.HidD_FreePreparsedData(preparsed)

                # Leitura somente-leitura Feature Report 0x05 ativa modo completo 0x31 no Bluetooth
                if in_len >= 78:
                    fbuf = ctypes.create_string_buffer(41)
                    fbuf[0] = b"\x05"
                    try:
                        hid.HidD_GetFeature(handle, fbuf, 41)
                    except Exception:
                        pass

                rbuf = ctypes.create_string_buffer(max(78, in_len))
                ev = kernel32.CreateEventW(None, True, False, None)
                if not ev:
                    continue
                try:
                    ov = _OVERLAPPED()
                    ov.hEvent = ev
                    nread = wintypes.DWORD(0)
                    ok = kernel32.ReadFile(handle, rbuf, len(rbuf), ctypes.byref(nread), ctypes.byref(ov))
                    if not ok and ctypes.get_last_error() == 997:  # ERROR_IO_PENDING
                        wr = kernel32.WaitForSingleObject(ev, 250)
                        if wr == 0:
                            kernel32.GetOverlappedResult(handle, ctypes.byref(ov), ctypes.byref(nread), False)
                        else:
                            kernel32.CancelIoEx(handle, ctypes.byref(ov))
                    raw = rbuf.raw[: nread.value] if nread.value else b""
                    decoded = decode_dualsense_battery_report(raw)
                    if decoded:
                        decoded["modelo"] = model
                        found.append(decoded)
                    else:
                        found.append({
                            "disponivel": False,
                            "modelo": model,
                            "percent": None,
                            "carregando": False,
                            "motivo": f"{model} detectado no PC, mas nao retornou o nivel de bateria agora.",
                        })
                finally:
                    kernel32.CloseHandle(ev)
            except Exception:
                pass
            finally:
                kernel32.CloseHandle(handle)
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(hdev)
    return found
