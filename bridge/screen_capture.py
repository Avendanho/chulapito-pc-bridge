"""Captura de tela (GDI + PNG stdlib pura) e gravacao rapida (ffmpeg Tier 1 ou Windows Media Foundation H.264 MP4 Tier 2)."""

import ctypes
from ctypes import wintypes
import datetime
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import struct
import subprocess
import threading
import time
import zlib

CAP_ID_RE = re.compile(r"^cap_[0-9a-f]{12}$")
CAPTURE_DESTINATIONS = frozenset({"capturas", "clipboard", "celular", "nota"})
MAX_NOTE_TEXT_CHARS = 200
CF_DIB = 8
GMEM_MOVEABLE = 0x0002
MAX_CAPTURES_STORED = 30
MIN_REC_SECONDS = 5
MAX_REC_SECONDS = 30
DEFAULT_REC_SECONDS = 15
MAX_REC_BYTES = 50 * 1024 * 1024

SENSITIVE_RULES = (
    ("banco", ("nubank", "itaú", "itau", "bradesco", "santander", "banco inter", "caixa", "banco do brasil", "btg", "xp investimentos", "mercadopago", "mercado pago", "paypal", "internet banking", "fatura", "pix")),
    ("mensagens", ("whatsapp", "telegram", "signal", "gmail", "outlook", "thunderbird", "proton mail", "protonmail", "webmail", "correio")),
    ("senhas", ("bitwarden", "1password", "keepass", "lastpass", "dashlane", "authenticator", "gerenciador de senhas", "gerenciador de credenciais", "credential manager")),
    ("privado", ("anônima", "anonima", "incognito", "inprivate", "private browsing", "configurações", "settings", "regedit")),
    ("segredo", (".env", "token.txt", "id_rsa", "credentials.json", "secrets.", "apikey", "api_key", ".pem", ".key")),
)

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
DIB_RGB_COLORS = 0
BI_RGB = 0


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


user32.GetDC.argtypes = (wintypes.HWND,)
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = (wintypes.HWND, wintypes.HDC)
user32.ReleaseDC.restype = ctypes.c_int
user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetForegroundWindow.argtypes = ()
user32.GetForegroundWindow.restype = wintypes.HWND
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = (wintypes.HWND,)
user32.IsIconic.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(_RECT))
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD

gdi32.CreateCompatibleDC.argtypes = (wintypes.HDC,)
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.DeleteDC.argtypes = (wintypes.HDC,)
gdi32.DeleteDC.restype = wintypes.BOOL
gdi32.CreateCompatibleBitmap.argtypes = (wintypes.HDC, ctypes.c_int, ctypes.c_int)
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = (wintypes.HDC, wintypes.HGDIOBJ)
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.BitBlt.argtypes = (
    wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
)
gdi32.BitBlt.restype = wintypes.BOOL
gdi32.GetDIBits.argtypes = (
    wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
    ctypes.c_void_p, ctypes.POINTER(_BITMAPINFO), wintypes.UINT,
)
gdi32.GetDIBits.restype = ctypes.c_int


def _capture_rect_dib(left, top, width, height, bit_count=24):
    """Captura regiao fisica da tela via GDI e retorna bytes top-down (BGR 24-bit ou BGRA 32-bit)."""
    if width <= 0 or height <= 0:
        raise ValueError("dimensoes invalidas para captura")
    hdc_screen = user32.GetDC(0)
    if not hdc_screen:
        raise OSError("nao foi possivel obter o contexto da tela")
    hdc_mem = None
    hbmp = None
    old_obj = None
    try:
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        if not hdc_mem:
            raise OSError("CreateCompatibleDC falhou")
        hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, width, height)
        if not hbmp:
            raise OSError("CreateCompatibleBitmap falhou")
        old_obj = gdi32.SelectObject(hdc_mem, hbmp)
        ok = gdi32.BitBlt(hdc_mem, 0, 0, width, height, hdc_screen, left, top, SRCCOPY | CAPTUREBLT)
        if not ok:
            raise OSError("tela bloqueada ou desktop seguro ativo (BitBlt falhou)")

        bytes_pp = bit_count // 8
        stride = (width * bytes_pp + 3) & ~3
        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height  # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = bit_count
        bmi.bmiHeader.biCompression = BI_RGB
        buf = (ctypes.c_ubyte * (stride * height))()
        lines = gdi32.GetDIBits(hdc_mem, hbmp, 0, height, buf, ctypes.byref(bmi), DIB_RGB_COLORS)
        if lines <= 0:
            raise OSError("GetDIBits falhou ao ler os pixels da tela")
        return bytes(buf), stride
    finally:
        if old_obj and hdc_mem:
            gdi32.SelectObject(hdc_mem, old_obj)
        if hbmp:
            gdi32.DeleteObject(hbmp)
        if hdc_mem:
            gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(0, hdc_screen)


def _encode_png_from_bgr24(bgr_bytes, stride, width, height, compress_level=2):
    """Codifica buffer BGR24 top-down em PNG RGB 8-bit valido usando apenas zlib + struct."""
    row_bytes = width * 3
    out = bytearray((row_bytes + 1) * height)
    dst_stride = row_bytes + 1
    for y in range(height):
        src_off = y * stride
        dst_off = y * dst_stride
        row = bytearray(bgr_bytes[src_off : src_off + row_bytes])
        # Troca B <-> R
        row[0::3], row[2::3] = row[2::3], row[0::3]
        out[dst_off] = 0  # filter type 0 (None)
        out[dst_off + 1 : dst_off + dst_stride] = row

    def _chunk(ctype, data):
        crc = zlib.crc32(ctype)
        crc = zlib.crc32(data, crc) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(out), level=compress_level)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


# =============================================================================
# Windows Media Foundation (H.264 MP4) via ctypes — zero instalacao extra!
# =============================================================================

class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(s):
    import uuid
    u = uuid.UUID(s)
    b = u.bytes_le
    g = _GUID()
    ctypes.memmove(ctypes.byref(g), b, 16)
    return g


MF_VERSION = 0x00020070
MF_MT_MAJOR_TYPE = _guid("48eba18e-f8c9-4687-bf11-0a74c9f96a8f")
MF_MT_SUBTYPE = _guid("f7e34c9a-42e8-4714-b74b-cb29d72c35e5")
MF_MT_AVG_BITRATE = _guid("20332624-fb0d-4d9e-bd0d-cbf6786c102e")
MF_MT_INTERLACE_MODE = _guid("e2724bb8-e676-4806-b4b2-a8d6efb44ccd")
MF_MT_FRAME_SIZE = _guid("1652c33d-d6b2-4012-b834-72030849a37d")
MF_MT_FRAME_RATE = _guid("c459a2e8-3d2c-4e44-b132-fee5156c7bb0")
MF_MT_PIXEL_ASPECT_RATIO = _guid("c6376a1e-8d0a-4027-be45-6d9a0ad39bb6")
MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS = _guid("a634a91c-822b-41b9-a494-4de4643612b0")
MFMediaType_Video = _guid("73646976-0000-0010-8000-00aa00389b71")
MFVideoFormat_H264 = _guid("34363248-0000-0010-8000-00aa00389b71")
MFVideoFormat_RGB32 = _guid("00000016-0000-0010-8000-00aa00389b71")


def _vtbl_fn(obj_ptr, index, restype, *argtypes):
    vtbl = ctypes.cast(obj_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn_type = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return fn_type(vtbl[index])


def _com_release(obj_ptr):
    if obj_ptr:
        try:
            _vtbl_fn(obj_ptr, 2, wintypes.ULONG)(obj_ptr)
        except Exception:
            pass


def _pack_u32_pair(hi, lo):
    return ((int(hi) & 0xFFFFFFFF) << 32) | (int(lo) & 0xFFFFFFFF)


class _MFH264Writer:
    """Wrapper enxuto ctypes sobre Windows Media Foundation IMFSinkWriter para gravar H.264 .mp4."""

    def __init__(self, out_path, width, height, fps=10, bitrate=4_000_000):
        self.ole32 = ctypes.WinDLL("ole32")
        self.mfplat = ctypes.WinDLL("mfplat")
        self.mfreadwrite = ctypes.WinDLL("mfreadwrite")
        self.width = width & ~1
        self.height = height & ~1
        self.fps = fps
        self.frame_dur = 10_000_000 // fps
        self.writer = ctypes.c_void_p(None)
        self.stream_idx = wintypes.DWORD(0)
        self._mf_started = False
        self._com_inited = False

        hr = self.ole32.CoInitializeEx(None, 0)
        if hr >= 0:
            self._com_inited = True
        hr = self.mfplat.MFStartup(MF_VERSION, 0)
        if hr < 0:
            raise OSError(f"MFStartup falhou (0x{hr & 0xFFFFFFFF:08x})")
        self._mf_started = True

        attrs = ctypes.c_void_p(None)
        mt_out = ctypes.c_void_p(None)
        mt_in = ctypes.c_void_p(None)
        try:
            hr = self.mfplat.MFCreateAttributes(ctypes.byref(attrs), 1)
            if hr >= 0 and attrs:
                # SetUINT32 = IMFAttributes vtbl[21]
                _vtbl_fn(attrs, 21, ctypes.c_long, ctypes.POINTER(_GUID), wintypes.UINT)(
                    attrs, ctypes.byref(MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS), 1
                )

            self.mfreadwrite.MFCreateSinkWriterFromURL.argtypes = (
                wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
            )
            self.mfreadwrite.MFCreateSinkWriterFromURL.restype = ctypes.c_long
            hr = self.mfreadwrite.MFCreateSinkWriterFromURL(str(out_path), None, attrs, ctypes.byref(self.writer))
            if hr < 0 or not self.writer:
                raise OSError(f"MFCreateSinkWriterFromURL falhou (0x{hr & 0xFFFFFFFF:08x})")

            self.mfplat.MFCreateMediaType(ctypes.byref(mt_out))
            set_guid = _vtbl_fn(mt_out, 24, ctypes.c_long, ctypes.POINTER(_GUID), ctypes.POINTER(_GUID))
            set_u32 = _vtbl_fn(mt_out, 21, ctypes.c_long, ctypes.POINTER(_GUID), wintypes.UINT)
            set_u64 = _vtbl_fn(mt_out, 22, ctypes.c_long, ctypes.POINTER(_GUID), ctypes.c_uint64)
            set_guid(mt_out, ctypes.byref(MF_MT_MAJOR_TYPE), ctypes.byref(MFMediaType_Video))
            set_guid(mt_out, ctypes.byref(MF_MT_SUBTYPE), ctypes.byref(MFVideoFormat_H264))
            set_u32(mt_out, ctypes.byref(MF_MT_AVG_BITRATE), bitrate)
            set_u32(mt_out, ctypes.byref(MF_MT_INTERLACE_MODE), 2)  # Progressive
            set_u64(mt_out, ctypes.byref(MF_MT_FRAME_SIZE), _pack_u32_pair(self.width, self.height))
            set_u64(mt_out, ctypes.byref(MF_MT_FRAME_RATE), _pack_u32_pair(self.fps, 1))
            set_u64(mt_out, ctypes.byref(MF_MT_PIXEL_ASPECT_RATIO), _pack_u32_pair(1, 1))

            # IMFSinkWriter::AddStream = vtbl[3]
            hr = _vtbl_fn(self.writer, 3, ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD))(
                self.writer, mt_out, ctypes.byref(self.stream_idx)
            )
            if hr < 0:
                raise OSError(f"AddStream H264 falhou (0x{hr & 0xFFFFFFFF:08x})")

            self.mfplat.MFCreateMediaType(ctypes.byref(mt_in))
            set_guid_in = _vtbl_fn(mt_in, 24, ctypes.c_long, ctypes.POINTER(_GUID), ctypes.POINTER(_GUID))
            set_u32_in = _vtbl_fn(mt_in, 21, ctypes.c_long, ctypes.POINTER(_GUID), wintypes.UINT)
            set_u64_in = _vtbl_fn(mt_in, 22, ctypes.c_long, ctypes.POINTER(_GUID), ctypes.c_uint64)
            set_guid_in(mt_in, ctypes.byref(MF_MT_MAJOR_TYPE), ctypes.byref(MFMediaType_Video))
            set_guid_in(mt_in, ctypes.byref(MF_MT_SUBTYPE), ctypes.byref(MFVideoFormat_RGB32))
            set_u32_in(mt_in, ctypes.byref(MF_MT_INTERLACE_MODE), 2)
            set_u64_in(mt_in, ctypes.byref(MF_MT_FRAME_SIZE), _pack_u32_pair(self.width, self.height))
            set_u64_in(mt_in, ctypes.byref(MF_MT_FRAME_RATE), _pack_u32_pair(self.fps, 1))
            set_u64_in(mt_in, ctypes.byref(MF_MT_PIXEL_ASPECT_RATIO), _pack_u32_pair(1, 1))

            # IMFSinkWriter::SetInputMediaType = vtbl[4]
            hr = _vtbl_fn(self.writer, 4, ctypes.c_long, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p)(
                self.writer, self.stream_idx, mt_in, None
            )
            if hr < 0:
                raise OSError(f"SetInputMediaType RGB32 falhou (0x{hr & 0xFFFFFFFF:08x})")

            # IMFSinkWriter::BeginWriting = vtbl[5]
            hr = _vtbl_fn(self.writer, 5, ctypes.c_long)(self.writer)
            if hr < 0:
                raise OSError(f"BeginWriting falhou (0x{hr & 0xFFFFFFFF:08x})")
        except Exception:
            self.abort()
            raise
        finally:
            _com_release(mt_in)
            _com_release(mt_out)
            _com_release(attrs)

    def write_bgra_frame(self, bgra_bytes, stride, timestamp_100ns):
        """Grava um quadro BGRA 32-bit top-down (invertido para RGB32 bottom-up esperado pelo H.264 MFT)."""
        row_bytes = self.width * 4
        cb_len = row_bytes * self.height
        buf = ctypes.c_void_p(None)
        sample = ctypes.c_void_p(None)
        try:
            hr = self.mfplat.MFCreateMemoryBuffer(cb_len, ctypes.byref(buf))
            if hr < 0 or not buf:
                raise OSError(f"MFCreateMemoryBuffer falhou (0x{hr & 0xFFFFFFFF:08x})")
            p_data = ctypes.c_void_p(None)
            # IMFMediaBuffer::Lock = vtbl[3]
            hr = _vtbl_fn(buf, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_void_p)(
                buf, ctypes.byref(p_data), None, None
            )
            if hr < 0:
                raise OSError("Buffer Lock falhou")
            try:
                # Copia linha a linha de baixo para cima (RGB32 bottom-up)
                dst_arr = (ctypes.c_char * cb_len).from_address(p_data.value)
                mv_src = memoryview(bgra_bytes)
                for y in range(self.height):
                    src_row = (self.height - 1 - y) * stride
                    dst_row = y * row_bytes
                    dst_arr[dst_row : dst_row + row_bytes] = mv_src[src_row : src_row + row_bytes]
            finally:
                # IMFMediaBuffer::Unlock = vtbl[4]
                _vtbl_fn(buf, 4, ctypes.c_long)(buf)
            # IMFMediaBuffer::SetCurrentLength = vtbl[6]
            _vtbl_fn(buf, 6, ctypes.c_long, wintypes.DWORD)(buf, cb_len)

            hr = self.mfplat.MFCreateSample(ctypes.byref(sample))
            if hr < 0 or not sample:
                raise OSError("MFCreateSample falhou")
            # IMFSample::AddBuffer = vtbl[42]
            _vtbl_fn(sample, 42, ctypes.c_long, ctypes.c_void_p)(sample, buf)
            # IMFSample::SetSampleTime = vtbl[36]
            _vtbl_fn(sample, 36, ctypes.c_long, ctypes.c_int64)(sample, int(timestamp_100ns))
            # IMFSample::SetSampleDuration = vtbl[38]
            _vtbl_fn(sample, 38, ctypes.c_long, ctypes.c_int64)(sample, int(self.frame_dur))

            # IMFSinkWriter::WriteSample = vtbl[6]
            hr = _vtbl_fn(self.writer, 6, ctypes.c_long, wintypes.DWORD, ctypes.c_void_p)(
                self.writer, self.stream_idx, sample
            )
            if hr < 0:
                raise OSError(f"WriteSample falhou (0x{hr & 0xFFFFFFFF:08x})")
        finally:
            _com_release(sample)
            _com_release(buf)

    def finalize(self):
        try:
            if self.writer:
                # IMFSinkWriter::Finalize = vtbl[11]
                hr = _vtbl_fn(self.writer, 11, ctypes.c_long)(self.writer)
                if hr < 0:
                    raise OSError(f"Finalize falhou (0x{hr & 0xFFFFFFFF:08x})")
        finally:
            self.abort()

    def abort(self):
        if self.writer:
            _com_release(self.writer)
            self.writer = ctypes.c_void_p(None)
        if self._mf_started:
            try:
                self.mfplat.MFShutdown()
            except Exception:
                pass
            self._mf_started = False
        if self._com_inited:
            try:
                self.ole32.CoUninitialize()
            except Exception:
                pass
            self._com_inited = False


def _build_cf_dib_from_bgr24(bgr_bytes, stride, width, height):
    """Converte buffer BGR24 top-down para CF_DIB bottom-up universal (biHeight > 0, BI_RGB 24-bit)."""
    if width <= 0 or height <= 0:
        raise ValueError("dimensoes invalidas para CF_DIB")
    expected_stride = (width * 3 + 3) & ~3
    if stride < expected_stride or len(bgr_bytes) < stride * height:
        raise ValueError("buffer BGR24 inconsistente")
    header = struct.pack(
        "<IiiHHIIiiII",
        40,
        width,
        height,
        1,
        24,
        BI_RGB,
        expected_stride * height,
        0,
        0,
        0,
        0,
    )
    mv = memoryview(bgr_bytes)
    body = bytearray(expected_stride * height)
    for y in range(height):
        src_off = (height - 1 - y) * stride
        dst_off = y * expected_stride
        body[dst_off : dst_off + expected_stride] = mv[src_off : src_off + expected_stride]
    return header + bytes(body)


def _copy_dib_to_clipboard(dib_bytes):
    """Copia CF_DIB para a area de transferencia do Windows sem vazar HGLOBAL nem travar clipboard."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    u32 = ctypes.WinDLL("user32", use_last_error=True)

    k32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
    k32.GlobalUnlock.restype = wintypes.BOOL
    k32.GlobalFree.argtypes = (wintypes.HGLOBAL,)
    k32.GlobalFree.restype = wintypes.HGLOBAL

    u32.OpenClipboard.argtypes = (wintypes.HWND,)
    u32.OpenClipboard.restype = wintypes.BOOL
    u32.EmptyClipboard.argtypes = ()
    u32.EmptyClipboard.restype = wintypes.BOOL
    u32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
    u32.SetClipboardData.restype = wintypes.HANDLE
    u32.CloseClipboard.argtypes = ()
    u32.CloseClipboard.restype = wintypes.BOOL

    size = len(dib_bytes)
    hmem = k32.GlobalAlloc(GMEM_MOVEABLE, size)
    if not hmem:
        raise OSError("GlobalAlloc falhou ao copiar print para o clipboard")
    clipboard_open = False
    try:
        ptr = k32.GlobalLock(hmem)
        if not ptr:
            raise OSError("GlobalLock falhou ao copiar print para o clipboard")
        try:
            ctypes.memmove(ptr, dib_bytes, size)
        finally:
            k32.GlobalUnlock(hmem)

        for _ in range(5):
            if u32.OpenClipboard(0):
                clipboard_open = True
                break
            time.sleep(0.05)
        if not clipboard_open:
            raise OSError("area de transferencia ocupada; tente novamente")
        if not u32.EmptyClipboard():
            raise OSError("nao foi possivel limpar a area de transferencia")
        if not u32.SetClipboardData(CF_DIB, hmem):
            raise OSError("nao foi possivel gravar imagem na area de transferencia")
        hmem = None  # Windows assume posse do HGLOBAL apos SetClipboardData
    finally:
        if clipboard_open:
            u32.CloseClipboard()
        if hmem:
            k32.GlobalFree(hmem)


class ScreenCaptureManager:
    def __init__(self, captures_dir, bridge_base_dir=None, ffmpeg_path=None, state_path=None, notes_dir=None):
        self.captures_dir = Path(captures_dir)
        self.notes_dir = Path(notes_dir) if notes_dir else (self.captures_dir.parent / "Notas")
        self.bridge_base_dir = Path(bridge_base_dir).resolve() if bridge_base_dir else None
        self.ffmpeg_path = ffmpeg_path or shutil.which("ffmpeg")
        self.state_path = Path(state_path) if state_path else (Path(__file__).resolve().parent / "capturas_index.json")
        self._lock = threading.RLock()
        self._index = {}  # id -> metadata
        self._rec_state = {
            "active": False,
            "id": None,
            "monitor": "",
            "monitor_label": "",
            "started_mono": 0.0,
            "duration_sec": 0,
            "stop_event": None,
            "proc": None,
            "thread": None,
            "last_error": "",
        }
        self._load_index()

    def _ensure_safe_dir(self):
        self.captures_dir.mkdir(parents=True, exist_ok=True)
        resolved = self.captures_dir.resolve()
        if self.bridge_base_dir and (resolved == self.bridge_base_dir or self.bridge_base_dir in resolved.parents):
            raise ValueError("pasta de capturas nao pode ficar dentro da pasta da ponte/repositorio")
        return resolved

    def _ensure_safe_notes_dir(self):
        if self.notes_dir.is_symlink():
            raise ValueError("pasta de notas nao pode ser symlink")
        self.notes_dir.mkdir(parents=True, exist_ok=True)
        resolved = self.notes_dir.resolve()
        if self.bridge_base_dir and (resolved == self.bridge_base_dir or self.bridge_base_dir in resolved.parents):
            raise ValueError("pasta de notas nao pode ficar dentro da pasta da ponte/repositorio")
        return resolved

    def _append_capture_note(self, fname, monitor_label, width, height, clean_note):
        notes_dir = self._ensure_safe_notes_dir()
        now = datetime.datetime.now()
        note_fname = f"capturas-{now.strftime('%Y-%m')}.md"
        note_path = notes_dir / note_fname
        if note_path.is_symlink() or note_path.resolve().parent != notes_dir:
            raise ValueError("caminho de nota invalido")
        header_needed = not note_path.exists()
        entry = (
            f"- **{now.strftime('%Y-%m-%d %H:%M:%S')}** · {monitor_label} "
            f"(`{width}x{height}`) · Arquivo: `Capturas/{fname}`\n"
        )
        safe_note = re.sub(r"[\r\n\t]+", " ", str(clean_note or "")).strip()
        if safe_note:
            entry += f"  > Nota: {safe_note}\n"
        with open(note_path, "a", encoding="utf-8") as fh:
            if header_needed:
                fh.write(f"# Capturas com Nota — {now.strftime('%Y-%m')}\n\n")
            fh.write(entry)
        return {"arquivo": note_fname, "pasta": "Downloads\\Chulapito\\Notas"}

    def _load_index(self):
        if not self.state_path.exists():
            return
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                cap_dir = self.captures_dir.resolve() if self.captures_dir.exists() else None
                for item in raw[-MAX_CAPTURES_STORED:]:
                    cid = str(item.get("id", ""))
                    if not CAP_ID_RE.match(cid):
                        continue
                    fname = Path(str(item.get("filename", ""))).name
                    if cap_dir and fname and (cap_dir / fname).is_file():
                        self._index[cid] = item
        except Exception:
            pass

    def _save_index_locked(self):
        try:
            ordered = sorted(self._index.values(), key=lambda x: x.get("created_ts", 0))[-MAX_CAPTURES_STORED:]
            self.state_path.write_text(json.dumps(ordered, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _prune_locked(self):
        if len(self._index) <= MAX_CAPTURES_STORED:
            return
        ordered = sorted(self._index.values(), key=lambda x: x.get("created_ts", 0))
        to_remove = ordered[: len(self._index) - MAX_CAPTURES_STORED]
        cap_dir = self.captures_dir.resolve()
        for old in to_remove:
            self._index.pop(old["id"], None)
            try:
                p = cap_dir / Path(old["filename"]).name
                if p.resolve().parent == cap_dir and p.is_file():
                    p.unlink(missing_ok=True)
            except Exception:
                pass

    def _resolve_target_rect(self, monitors, target):
        t = str(target or "principal").strip().lower()
        if t not in ("principal", "secundario", "todos"):
            return None, None, "monitor deve ser 'principal', 'secundario' ou 'todos'"
        if t == "todos":
            left = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
            top = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
            width = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
            height = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
            return {"left": left, "top": top, "width": width, "height": height}, "Ambos os monitores", None
        if t == "secundario":
            sec = next((m for m in monitors if not m.get("primary")), None)
            if not sec:
                return None, None, "apenas 1 monitor ativo detectado agora"
            return dict(sec["rect"]), "2º monitor", None
        prim = next((m for m in monitors if m.get("primary")), monitors[0] if monitors else None)
        if not prim:
            return None, None, "nenhum monitor ativo encontrado"
        return dict(prim["rect"]), "Monitor principal", None

    @staticmethod
    def _match_sensitive_text(text):
        low = str(text or "").lower()
        for cat, needles in SENSITIVE_RULES:
            for n in needles:
                if n in low:
                    return cat
        return None

    def detect_sensitive_window(self, target_rect=None, friendly_name_fn=None):
        """Inspeciona janelas em memoria e retorna somente nome amigavel + categoria (nunca titulo bruto)."""
        fg = user32.GetForegroundWindow()
        candidates = []
        if fg and user32.IsWindowVisible(fg) and not user32.IsIconic(fg):
            candidates.append(fg)

        if target_rect:
            tr_l = target_rect["left"]
            tr_t = target_rect["top"]
            tr_r = tr_l + target_rect["width"]
            tr_b = tr_t + target_rect["height"]

            def _cb(hwnd, _lp):
                if hwnd == fg or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                    return True
                rc = _RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                    if rc.right > tr_l and rc.left < tr_r and rc.bottom > tr_t and rc.top < tr_b:
                        candidates.append(hwnd)
                return True

            cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            user32.EnumWindows(cb_type(_cb), 0)

        for hwnd in candidates[:25]:
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0 or length > 512:
                continue
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            cat = self._match_sensitive_text(buf.value)
            if cat:
                app_label = "Aplicativo pessoal"
                if friendly_name_fn:
                    try:
                        app_label = friendly_name_fn(hwnd) or app_label
                    except Exception:
                        pass
                return {"sensitive": True, "app_label": app_label, "category": cat}
        return {"sensitive": False}

    def capture_screenshot(
        self,
        monitors,
        target="principal",
        confirmado=False,
        destino="capturas",
        nota_texto=None,
        friendly_name_fn=None,
    ):
        if not isinstance(confirmado, bool):
            return 400, {"ok": False, "error": "confirmado deve ser booleano"}
        if destino is None:
            dest = "capturas"
        elif isinstance(destino, str) and destino.strip().lower() in CAPTURE_DESTINATIONS:
            dest = destino.strip().lower()
        else:
            return 400, {"ok": False, "error": "destino deve ser 'capturas', 'clipboard', 'celular' ou 'nota'"}

        clean_note = ""
        if nota_texto not in (None, ""):
            if dest != "nota":
                return 400, {"ok": False, "error": "nota_texto so e permitido quando destino='nota'"}
            if not isinstance(nota_texto, str):
                return 400, {"ok": False, "error": "nota_texto deve ser texto"}
            if len(nota_texto) > MAX_NOTE_TEXT_CHARS:
                return 400, {"ok": False, "error": f"nota_texto deve ter no maximo {MAX_NOTE_TEXT_CHARS} caracteres"}
            if any((ord(c) < 32 and c not in ("\r", "\n", "\t")) or ord(c) == 127 for c in nota_texto):
                return 400, {"ok": False, "error": "nota_texto contem caracteres de controle nao permitidos"}
            clean_note = re.sub(r"[\r\n\t]+", " ", nota_texto).strip()

        rect, label, err = self._resolve_target_rect(monitors, target)
        if err:
            return 400, {"ok": False, "error": err}

        if not confirmado:
            sens = self.detect_sensitive_window(rect, friendly_name_fn=friendly_name_fn)
            if sens.get("sensitive"):
                return 409, {
                    "ok": False,
                    "needs_confirmation": True,
                    "destino": dest,
                    "sensitive_app": sens["app_label"],
                    "category": sens["category"],
                    "message": f"Janela pessoal detectada ({sens['app_label']}). Confirme para tirar o print.",
                }

        slug = str(target or "principal").strip().lower()
        bgr, stride = _capture_rect_dib(rect["left"], rect["top"], rect["width"], rect["height"], bit_count=24)

        if dest == "clipboard":
            dib_bytes = _build_cf_dib_from_bgr24(bgr, stride, rect["width"], rect["height"])
            try:
                _copy_dib_to_clipboard(dib_bytes)
            except OSError as exc:
                return 500, {"ok": False, "destino": dest, "error": str(exc)}
            meta_cb = {
                "id": None,
                "tipo": "clipboard",
                "destino": "clipboard",
                "monitor": slug,
                "monitor_label": label,
                "resolution": f"{rect['width']}x{rect['height']}",
                "size_bytes": len(dib_bytes),
                "duration_sec": None,
                "created_ts": time.time(),
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            return 200, {
                "ok": True,
                "destino": "clipboard",
                "clipboard_copied": True,
                "captura": meta_cb,
                "message": f"Print copiado para a área de transferência do notebook ({label}, {meta_cb['resolution']}).",
            }

        cap_dir = self._ensure_safe_dir()
        png_bytes = _encode_png_from_bgr24(bgr, stride, rect["width"], rect["height"], compress_level=2)

        cid = "cap_" + secrets.token_hex(6)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        fname = f"print_{stamp}_{slug}_{cid[-4:]}.png"
        fpath = cap_dir / fname
        if fpath.resolve().parent != cap_dir:
            return 500, {"ok": False, "error": "caminho de captura invalido"}
        fpath.write_bytes(png_bytes)

        meta = {
            "id": cid,
            "tipo": "png",
            "destino": dest,
            "filename": fname,
            "monitor": slug,
            "monitor_label": label,
            "resolution": f"{rect['width']}x{rect['height']}",
            "size_bytes": len(png_bytes),
            "duration_sec": None,
            "created_ts": time.time(),
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        with self._lock:
            self._index[cid] = meta
            self._prune_locked()
            self._save_index_locked()

        resp = {
            "ok": True,
            "destino": dest,
            "captura": meta,
        }
        if dest == "celular":
            dl_url = f"/captura/{cid}"
            meta["download_url"] = dl_url
            resp["download_url"] = dl_url
            resp["message"] = f"Print pronto para enviar ao celular ({label}, {meta['resolution']})."
        elif dest == "nota":
            try:
                nota_info = self._append_capture_note(fname, label, rect["width"], rect["height"], clean_note)
            except Exception as exc:
                return 500, {"ok": False, "destino": dest, "captura": meta, "error": f"falha ao registrar nota: {exc}"}
            resp["nota"] = nota_info
            resp["message"] = f"Print salvo e registrado na nota {nota_info['arquivo']} ({label})."
        else:
            resp["message"] = f"Print salvo na pasta Capturas ({label}, {meta['resolution']})."
        return 200, resp

    def get_recording_status(self):
        with self._lock:
            active = bool(self._rec_state["active"])
            elapsed = int(time.monotonic() - self._rec_state["started_mono"]) if active else 0
            return {
                "active": active,
                "id": self._rec_state["id"] if active else None,
                "monitor": self._rec_state["monitor"] if active else "",
                "monitor_label": self._rec_state["monitor_label"] if active else "",
                "elapsed_sec": min(elapsed, self._rec_state["duration_sec"]) if active else 0,
                "duration_sec": self._rec_state["duration_sec"] if active else 0,
                "last_error": self._rec_state["last_error"],
            }

    def start_recording(self, monitors, target="principal", duracao=DEFAULT_REC_SECONDS, confirmado=False, friendly_name_fn=None):
        if not isinstance(confirmado, bool):
            return 400, {"ok": False, "error": "confirmado deve ser booleano"}
        if not isinstance(duracao, int) or isinstance(duracao, bool) or not (MIN_REC_SECONDS <= duracao <= MAX_REC_SECONDS):
            return 400, {"ok": False, "error": f"duracao deve ser inteiro entre {MIN_REC_SECONDS} e {MAX_REC_SECONDS} segundos"}
        rect, label, err = self._resolve_target_rect(monitors, target)
        if err:
            return 400, {"ok": False, "error": err}
        if not confirmado:
            sens = self.detect_sensitive_window(rect, friendly_name_fn=friendly_name_fn)
            if sens.get("sensitive"):
                return 409, {
                    "ok": False,
                    "needs_confirmation": True,
                    "sensitive_app": sens["app_label"],
                    "category": sens["category"],
                    "message": f"Janela pessoal detectada ({sens['app_label']}). Confirme para gravar a tela.",
                }

        cap_dir = self._ensure_safe_dir()
        cid = "cap_" + secrets.token_hex(6)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        slug = str(target or "principal").strip().lower()
        fname = f"gravacao_{stamp}_{slug}_{cid[-4:]}.mp4"
        fpath = cap_dir / fname

        with self._lock:
            if self._rec_state["active"]:
                return 409, {"ok": False, "error": "ja existe uma gravacao em andamento"}
            stop_ev = threading.Event()
            self._rec_state.update({
                "active": True,
                "id": cid,
                "monitor": slug,
                "monitor_label": label,
                "started_mono": time.monotonic(),
                "duration_sec": duracao,
                "stop_event": stop_ev,
                "proc": None,
                "last_error": "",
            })

        t = threading.Thread(
            target=self._record_worker,
            args=(cid, fpath, fname, slug, label, rect, duracao, stop_ev),
            name=f"rec-{cid}",
            daemon=True,
        )
        with self._lock:
            self._rec_state["thread"] = t
        t.start()
        return 200, {
            "ok": True,
            "gravacao": self.get_recording_status(),
            "message": f"Gravacao iniciada ({label}, ate {duracao}s).",
        }

    def stop_recording(self):
        with self._lock:
            if not self._rec_state["active"]:
                return 200, {"ok": True, "stopped": False, "message": "Nenhuma gravacao ativa agora."}
            stop_ev = self._rec_state["stop_event"]
            proc = self._rec_state["proc"]
            t = self._rec_state["thread"]
        if stop_ev:
            stop_ev.set()
        if proc and proc.poll() is None:
            try:
                proc.stdin.write(b"q\n")
                proc.stdin.flush()
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
        if t and t.is_alive():
            t.join(timeout=6.0)
        return 200, {
            "ok": True,
            "stopped": True,
            "gravacao": self.get_recording_status(),
            "message": "Gravacao finalizada e salva em Capturas.",
        }

    def _record_worker(self, cid, fpath, fname, slug, label, rect, duracao, stop_ev):
        fps = 10
        w = int(rect["width"]) & ~1
        h = int(rect["height"]) & ~1
        # Reduz resolucao acima de 1920? Mantemos dimensao real em 1080p; para 4K+ captura nativa ou aviso se falhar.
        started = time.monotonic()
        hard_deadline = started + duracao
        err_msg = ""
        saved = False
        try:
            if self.ffmpeg_path and Path(self.ffmpeg_path).exists():
                cmd = [
                    self.ffmpeg_path, "-y",
                    "-f", "gdigrab",
                    "-framerate", str(fps),
                    "-offset_x", str(rect["left"]),
                    "-offset_y", str(rect["top"]),
                    "-video_size", f"{w}x{h}",
                    "-i", "desktop",
                    "-t", str(duracao),
                    "-c:v", "libx264",
                    "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart",
                    str(fpath),
                ]
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                )
                with self._lock:
                    self._rec_state["proc"] = proc
                while proc.poll() is None:
                    if stop_ev.is_set() or time.monotonic() >= (hard_deadline + 3.0):
                        try:
                            proc.stdin.write(b"q\n")
                            proc.stdin.flush()
                            proc.wait(timeout=3.0)
                        except Exception:
                            proc.terminate()
                            try:
                                proc.wait(timeout=2.0)
                            except Exception:
                                proc.kill()
                        break
                    if fpath.exists() and fpath.stat().st_size > MAX_REC_BYTES:
                        proc.terminate()
                        break
                    stop_ev.wait(0.25)
                saved = fpath.exists() and fpath.stat().st_size > 1024
            else:
                writer = _MFH264Writer(fpath, w, h, fps=fps, bitrate=4_000_000)
                frame_interval = 1.0 / fps
                frame_idx = 0
                try:
                    while not stop_ev.is_set() and time.monotonic() < hard_deadline:
                        t0 = time.monotonic()
                        bgra, stride = _capture_rect_dib(rect["left"], rect["top"], w, h, bit_count=32)
                        writer.write_bgra_frame(bgra, stride, frame_idx * writer.frame_dur)
                        frame_idx += 1
                        if fpath.exists() and fpath.stat().st_size > MAX_REC_BYTES:
                            break
                        rem = frame_interval - (time.monotonic() - t0)
                        if rem > 0.005:
                            stop_ev.wait(rem)
                    if frame_idx > 0:
                        writer.finalize()
                        saved = fpath.exists() and fpath.stat().st_size > 1024
                    else:
                        writer.abort()
                        err_msg = "nenhum quadro foi capturado"
                except Exception:
                    writer.abort()
                    raise
        except Exception as exc:
            err_msg = str(exc)[:180]
            try:
                fpath.unlink(missing_ok=True)
            except Exception:
                pass
            saved = False

        elapsed = max(1, int(round(time.monotonic() - started)))
        if saved:
            meta = {
                "id": cid,
                "tipo": "mp4",
                "filename": fname,
                "monitor": slug,
                "monitor_label": label,
                "resolution": f"{w}x{h}",
                "size_bytes": fpath.stat().st_size,
                "duration_sec": min(elapsed, duracao),
                "created_ts": time.time(),
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            with self._lock:
                self._index[cid] = meta
                self._prune_locked()
                self._save_index_locked()

        with self._lock:
            self._rec_state.update({
                "active": False,
                "id": None,
                "monitor": "",
                "monitor_label": "",
                "started_mono": 0.0,
                "duration_sec": 0,
                "stop_event": None,
                "proc": None,
                "thread": None,
                "last_error": err_msg,
            })

    def register_external_clip(self, file_path, monitor_label="interno", duration_sec=30):
        """Registra um clipe .mp4 gerado pelo buffer de replay no indice existente."""
        p = Path(file_path)
        if not p.is_file():
            return None
        cap_id = "cap_" + secrets.token_hex(6)
        now_ts = time.time()
        entry = {
            "id": cap_id,
            "filename": p.name,
            "kind": "video",
            "mime": "video/mp4",
            "monitor_label": str(monitor_label)[:32],
            "duration_sec": int(duration_sec),
            "size_bytes": p.stat().st_size,
            "created_ts": now_ts,
            "created_at": datetime.datetime.fromtimestamp(now_ts).strftime("%d/%m %H:%M"),
            "origem": "replay",
        }
        with self._lock:
            self._index[cap_id] = entry
            self._prune_locked()
            self._save_index_locked()
        return dict(entry)

    def list_captures(self):
        with self._lock:
            items = sorted(self._index.values(), key=lambda x: x.get("created_ts", 0), reverse=True)
            return {
                "ok": True,
                "gravacao": self.get_recording_status(),
                "capturas": list(items),
            }

    def resolve_capture_file(self, cap_id):
        if not isinstance(cap_id, str) or not CAP_ID_RE.match(cap_id):
            return None, None, None
        with self._lock:
            meta = self._index.get(cap_id)
        if not meta:
            return None, None, None
        cap_dir = self.captures_dir.resolve()
        fpath = cap_dir / Path(meta["filename"]).name
        try:
            if fpath.is_symlink() or fpath.resolve().parent != cap_dir or not fpath.is_file():
                return None, None, None
        except Exception:
            return None, None, None
        ctype = "video/mp4" if meta.get("tipo") == "mp4" else "image/png"
        return fpath, ctype, meta["filename"]

    def delete_capture(self, cap_id):
        if not isinstance(cap_id, str) or not CAP_ID_RE.match(cap_id.strip()):
            return 400, {"ok": False, "error": "id de captura invalido"}
        key = cap_id.strip()
        with self._lock:
            meta = self._index.pop(key, None)
            if not meta:
                return 404, {"ok": False, "error": "captura nao encontrada"}
            self._save_index_locked()
        try:
            cap_dir = self.captures_dir.resolve()
            fpath = cap_dir / Path(meta["filename"]).name
            if not fpath.is_symlink() and fpath.resolve().parent == cap_dir:
                fpath.unlink(missing_ok=True)
        except Exception:
            pass
        return 200, {"ok": True, "message": "Captura removida."}
