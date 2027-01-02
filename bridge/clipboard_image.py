"""Clipboard de imagem bidirecional (PNG stdlib <-> Win32 CF_DIB/CF_DIBV5/PNG).

100% Python stdlib. Sem gravar arquivo em disco, sem execucao automatica,
com protecao contra zip-bomb e confirmacao para imagens maiores que 2 MB.
"""

from __future__ import annotations

import ctypes
import struct
import zlib
from ctypes import wintypes

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_CLIPBOARD_PNG_BYTES = 10 * 1024 * 1024
LARGE_IMAGE_CONFIRM_BYTES = 2 * 1024 * 1024
MAX_IMAGE_DIM = 4096
MAX_UNCOMPRESSED_BYTES = MAX_IMAGE_DIM * MAX_IMAGE_DIM * 4 + MAX_IMAGE_DIM

CF_DIB = 8
CF_DIBV5 = 17
GMEM_MOVEABLE = 0x0002
BI_RGB = 0
BI_BITFIELDS = 3


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _chunk(ctype: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
    return struct.pack("!I", len(data)) + ctype + data + struct.pack("!I", crc)


def encode_png_stdlib(width: int, height: int, raw: bytes, has_alpha: bool = False) -> bytes:
    """Codifica buffer RGB/RGBA (linha top-down) em PNG valido usando zlib+struct."""
    if not (1 <= width <= MAX_IMAGE_DIM and 1 <= height <= MAX_IMAGE_DIM):
        raise ValueError("Dimensoes da imagem fora do limite permitido.")
    bpp = 4 if has_alpha else 3
    stride = width * bpp
    expected = stride * height
    if len(raw) != expected:
        raise ValueError("Tamanho do buffer de pixels nao corresponde as dimensoes.")
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # Filter None
        rows.extend(raw[y * stride : (y + 1) * stride])
    ihdr = struct.pack("!IIBBBBB", width, height, 8, 6 if has_alpha else 2, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=6)
    return PNG_SIGNATURE + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def parse_png_dimensions(png_bytes: bytes) -> tuple[int, int]:
    if not isinstance(png_bytes, (bytes, bytearray)) or len(png_bytes) < 24:
        raise ValueError("Arquivo PNG invalido ou incompleto.")
    if png_bytes[:8] != PNG_SIGNATURE:
        raise ValueError("Assinatura PNG invalida.")
    ln, ctype = struct.unpack("!I4s", png_bytes[8:16])
    if ctype != b"IHDR" or ln != 13:
        raise ValueError("Cabecalho IHDR do PNG invalido.")
    w, h = struct.unpack("!II", png_bytes[16:24])
    if not (1 <= w <= MAX_IMAGE_DIM and 1 <= h <= MAX_IMAGE_DIM):
        raise ValueError(f"Imagem fora do limite seguro ({MAX_IMAGE_DIM}x{MAX_IMAGE_DIM}).")
    return w, h


def decode_png_stdlib(png_bytes: bytes) -> tuple[int, int, str, bytes]:
    """Decodifica PNG (8-bit RGB, RGBA, Gray, GrayA, Palette) com protecao anti-zip-bomb."""
    w, h = parse_png_dimensions(png_bytes)
    pos = 8
    bit_depth = color_type = interlace = 0
    plte = b""
    trns = b""
    idat_parts: list[bytes] = []
    n = len(png_bytes)
    while pos + 8 <= n:
        ln, ctype = struct.unpack("!I4s", png_bytes[pos : pos + 8])
        pos += 8
        if pos + ln + 4 > n:
            raise ValueError("Chunk PNG truncado.")
        data = png_bytes[pos : pos + ln]
        pos += ln + 4
        if ctype == b"IHDR":
            _, _, bit_depth, color_type, comp, filt, interlace = struct.unpack("!IIBBBBB", data)
            if comp != 0 or filt != 0 or interlace != 0:
                raise ValueError("PNG entrelacado ou com compressao nao suportada.")
            if bit_depth != 8:
                raise ValueError("Apenas PNG de 8 bits por canal e suportado.")
        elif ctype == b"PLTE":
            plte = data
        elif ctype == b"tRNS":
            trns = data
        elif ctype == b"IDAT":
            idat_parts.append(data)
        elif ctype == b"IEND":
            break

    if color_type == 0:
        bpp = 1
    elif color_type == 2:
        bpp = 3
    elif color_type == 3:
        bpp = 1
    elif color_type == 4:
        bpp = 2
    elif color_type == 6:
        bpp = 4
    else:
        raise ValueError("Formato de cor PNG nao suportado.")

    stride = w * bpp
    expected_raw = (stride + 1) * h
    if expected_raw > MAX_UNCOMPRESSED_BYTES:
        raise ValueError("Imagem descomprimida excede o limite de seguranca.")

    decomp = zlib.decompressobj()
    try:
        raw_filtered = decomp.decompress(b"".join(idat_parts), expected_raw + 1)
    except zlib.error as exc:
        raise ValueError("Dados comprimidos do PNG invalidos.") from exc
    if len(raw_filtered) != expected_raw or decomp.unconsumed_tail:
        raise ValueError("Tamanho descomprimido do PNG divergente (possivel zip-bomb).")

    out = bytearray(stride * h)
    prev = bytearray(stride)
    for y in range(h):
        row_start = y * (stride + 1)
        ftype = raw_filtered[row_start]
        src = raw_filtered[row_start + 1 : row_start + 1 + stride]
        dst = bytearray(stride)
        if ftype == 0:
            dst[:] = src
        elif ftype == 1:
            for i in range(stride):
                a = dst[i - bpp] if i >= bpp else 0
                dst[i] = (src[i] + a) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                dst[i] = (src[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                a = dst[i - bpp] if i >= bpp else 0
                b = prev[i]
                dst[i] = (src[i] + ((a + b) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = dst[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                dst[i] = (src[i] + _paeth(a, b, c)) & 0xFF
        else:
            raise ValueError("Filtro de scanline PNG invalido.")
        out[y * stride : (y + 1) * stride] = dst
        prev = dst

    if color_type == 2:
        return w, h, "RGB", bytes(out)
    if color_type == 6:
        return w, h, "RGBA", bytes(out)
    if color_type == 0:
        rgb = bytearray(w * h * 3)
        for i, v in enumerate(out):
            rgb[i * 3] = v
            rgb[i * 3 + 1] = v
            rgb[i * 3 + 2] = v
        return w, h, "RGB", bytes(rgb)
    if color_type == 4:
        rgba = bytearray(w * h * 4)
        for i in range(w * h):
            v = out[i * 2]
            a = out[i * 2 + 1]
            rgba[i * 4 : i * 4 + 4] = bytes((v, v, v, a))
        return w, h, "RGBA", bytes(rgba)
    # Palette (3)
    if not plte or len(plte) % 3 != 0:
        raise ValueError("Paleta PNG invalida.")
    has_trns = len(trns) > 0
    out_px = bytearray(w * h * (4 if has_trns else 3))
    n_pal = len(plte) // 3
    for i, idx in enumerate(out):
        if idx >= n_pal:
            idx = 0
        r, g, b = plte[idx * 3 : idx * 3 + 3]
        if has_trns:
            a = trns[idx] if idx < len(trns) else 255
            out_px[i * 4 : i * 4 + 4] = bytes((r, g, b, a))
        else:
            out_px[i * 3 : i * 3 + 3] = bytes((r, g, b))
    return w, h, ("RGBA" if has_trns else "RGB"), bytes(out_px)


def rgb_or_rgba_to_dib24(width: int, height: int, mode: str, raw: bytes) -> bytes:
    """Converte RGB/RGBA top-down em CF_DIB 24-bit BGR bottom-up (composto sobre branco)."""
    row_stride = ((width * 3 + 3) // 4) * 4
    img_size = row_stride * height
    hdr = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, BI_RGB, img_size, 0, 0, 0, 0)
    buf = bytearray(img_size)
    src_bpp = 4 if mode == "RGBA" else 3
    for y in range(height):
        dst_y = height - 1 - y
        src_row = y * width * src_bpp
        dst_row = dst_y * row_stride
        for x in range(width):
            sp = src_row + x * src_bpp
            r = raw[sp]
            g = raw[sp + 1]
            b = raw[sp + 2]
            if src_bpp == 4:
                a = raw[sp + 3]
                if a < 255:
                    inv = 255 - a
                    r = (r * a + 255 * inv) // 255
                    g = (g * a + 255 * inv) // 255
                    b = (b * a + 255 * inv) // 255
            dp = dst_row + x * 3
            buf[dp] = b
            buf[dp + 1] = g
            buf[dp + 2] = r
    return hdr + bytes(buf)


def _mask_shift(mask: int) -> tuple[int, int]:
    if mask == 0:
        return 0, 0
    shift = 0
    while (mask & 1) == 0:
        mask >>= 1
        shift += 1
    bits = 0
    while (mask & 1) == 1:
        mask >>= 1
        bits += 1
    return shift, bits


def dib_to_png_stdlib(dib_bytes: bytes) -> tuple[int, int, bytes]:
    """Converte CF_DIB / CF_DIBV5 (24/32-bit BI_RGB ou BI_BITFIELDS) em PNG valido."""
    if len(dib_bytes) < 40:
        raise ValueError("DIB do clipboard invalido.")
    bi_size, w, h_raw, planes, bit_count, compression, _img_size, _xp, _yp, clr_used, _ci = struct.unpack(
        "<IiiHHIIiiII", dib_bytes[:40]
    )
    if bi_size < 40 or planes != 1 or bit_count not in (24, 32):
        raise ValueError("Formato de imagem no clipboard nao suportado.")
    top_down = h_raw < 0
    h = abs(h_raw)
    if not (1 <= w <= MAX_IMAGE_DIM and 1 <= h <= MAX_IMAGE_DIM):
        raise ValueError("Dimensoes da imagem no clipboard fora do limite seguro.")

    palette_bytes = clr_used * 4 if clr_used > 0 else 0
    pix_off = bi_size + palette_bytes
    rm = gm = bm = am = 0
    if compression == BI_BITFIELDS:
        if bi_size == 40:
            rm, gm, bm = struct.unpack("<III", dib_bytes[40:52])
            pix_off = 52
        elif len(dib_bytes) >= 56:
            rm, gm, bm, am = struct.unpack("<IIII", dib_bytes[40:56])
    elif compression != BI_RGB:
        raise ValueError("Compressao de bitmap no clipboard nao suportada.")

    src_bpp = bit_count // 8
    src_stride = ((w * src_bpp + 3) // 4) * 4
    if pix_off + src_stride * h > len(dib_bytes):
        raise ValueError("Buffer de bitmap truncado.")

    has_alpha = False
    out = bytearray(w * h * 3)
    if compression == BI_BITFIELDS and bit_count == 32 and rm and gm and bm:
        rs, rb = _mask_shift(rm)
        gs, gb = _mask_shift(gm)
        bs, bb = _mask_shift(bm)
        rmax = max(1, (1 << rb) - 1)
        gmax = max(1, (1 << gb) - 1)
        bmax = max(1, (1 << bb) - 1)
        for y in range(h):
            sy = y if top_down else (h - 1 - y)
            srow = pix_off + sy * src_stride
            drow = y * w * 3
            for x in range(w):
                px = struct.unpack_from("<I", dib_bytes, srow + x * 4)[0]
                out[drow + x * 3] = ((px & rm) >> rs) * 255 // rmax
                out[drow + x * 3 + 1] = ((px & gm) >> gs) * 255 // gmax
                out[drow + x * 3 + 2] = ((px & bm) >> bs) * 255 // bmax
    else:
        for y in range(h):
            sy = y if top_down else (h - 1 - y)
            srow = pix_off + sy * src_stride
            drow = y * w * 3
            for x in range(w):
                sp = srow + x * src_bpp
                out[drow + x * 3] = dib_bytes[sp + 2]
                out[drow + x * 3 + 1] = dib_bytes[sp + 1]
                out[drow + x * 3 + 2] = dib_bytes[sp]
    return w, h, encode_png_stdlib(w, h, bytes(out), has_alpha=has_alpha)


# --- Win32 Clipboard Access (somente quando executado no Windows) ---

def _win32_apis():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = (wintypes.HWND,)
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = ()
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = ()
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.IsClipboardFormatAvailable.argtypes = (wintypes.UINT,)
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = (wintypes.UINT,)
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.RegisterClipboardFormatW.argtypes = (wintypes.LPCWSTR,)
    user32.RegisterClipboardFormatW.restype = wintypes.UINT
    kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalSize.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalSize.restype = ctypes.c_size_t
    kernel32.GlobalFree.argtypes = (wintypes.HGLOBAL,)
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    return user32, kernel32


def _read_handle_bytes(kernel32, handle) -> bytes | None:
    if not handle:
        return None
    size = int(kernel32.GlobalSize(handle))
    if size <= 0 or size > MAX_CLIPBOARD_PNG_BYTES * 6:
        return None
    ptr = kernel32.GlobalLock(handle)
    if not ptr:
        return None
    try:
        return ctypes.string_at(ptr, size)
    finally:
        kernel32.GlobalUnlock(handle)


def _alloc_global_bytes(kernel32, data: bytes):
    hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not hmem:
        return None
    ptr = kernel32.GlobalLock(hmem)
    if not ptr:
        kernel32.GlobalFree(hmem)
        return None
    try:
        ctypes.memmove(ptr, data, len(data))
    finally:
        kernel32.GlobalUnlock(hmem)
    return hmem


def read_clipboard_image(confirm_large: bool = False, meta_only: bool = False) -> tuple[int, dict | bytes, dict]:
    """Le imagem do clipboard do Windows e retorna (status, payload_json_ou_png, headers_extras)."""
    import os
    if os.name != "nt":
        return 501, {"ok": False, "error": "Clipboard de imagem disponivel apenas no Windows."}, {}
    user32, kernel32 = _win32_apis()
    png_fmt = user32.RegisterClipboardFormatW("PNG")
    if not user32.OpenClipboard(None):
        return 503, {"ok": False, "error": "O clipboard do Windows esta ocupado agora. Tente de novo."}, {}
    png_bytes = None
    w = h = 0
    try:
        if png_fmt and user32.IsClipboardFormatAvailable(png_fmt):
            raw = _read_handle_bytes(kernel32, user32.GetClipboardData(png_fmt))
            if raw and raw[:8] == PNG_SIGNATURE:
                try:
                    w, h = parse_png_dimensions(raw)
                    png_bytes = raw
                except ValueError:
                    png_bytes = None
        if png_bytes is None:
            for fmt in (CF_DIBV5, CF_DIB):
                if user32.IsClipboardFormatAvailable(fmt):
                    raw_dib = _read_handle_bytes(kernel32, user32.GetClipboardData(fmt))
                    if raw_dib:
                        w, h, png_bytes = dib_to_png_stdlib(raw_dib)
                        break
    except ValueError as exc:
        return 422, {"ok": False, "error": str(exc)}, {}
    except Exception:
        return 500, {"ok": False, "error": "Nao consegui ler a imagem do clipboard agora."}, {}
    finally:
        user32.CloseClipboard()

    if not png_bytes:
        return 404, {"ok": False, "error": "Nenhuma imagem encontrada no clipboard do notebook."}, {}

    size = len(png_bytes)
    if size > MAX_CLIPBOARD_PNG_BYTES:
        return 413, {
            "ok": False,
            "error": "A imagem no clipboard ultrapassa o limite de 10 MB.",
            "size_bytes": size,
            "width": w,
            "height": h,
        }, {}

    if meta_only:
        return 200, {
            "ok": True,
            "width": w,
            "height": h,
            "size_bytes": size,
            "needs_confirmation": size > LARGE_IMAGE_CONFIRM_BYTES,
            "threshold_bytes": LARGE_IMAGE_CONFIRM_BYTES,
        }, {}

    if size > LARGE_IMAGE_CONFIRM_BYTES and not confirm_large:
        return 409, {
            "ok": False,
            "needs_confirmation": True,
            "width": w,
            "height": h,
            "size_bytes": size,
            "threshold_bytes": LARGE_IMAGE_CONFIRM_BYTES,
            "message": f"Esta imagem tem {w}x{h} ({size / (1024 * 1024):.1f} MB). Confirme para trazer ao celular.",
        }, {}

    return 200, png_bytes, {
        "Content-Type": "image/png",
        "X-Image-Width": str(w),
        "X-Image-Height": str(h),
    }


def write_clipboard_image(png_bytes: bytes, confirm_large: bool = False) -> tuple[int, dict]:
    """Valida PNG (sem zip-bomb) e escreve CF_DIB + PNG no clipboard do Windows."""
    import os
    if not isinstance(png_bytes, (bytes, bytearray)) or len(png_bytes) == 0:
        return 400, {"ok": False, "error": "Nenhuma imagem recebida."}
    size = len(png_bytes)
    if size > MAX_CLIPBOARD_PNG_BYTES:
        return 413, {"ok": False, "error": "A imagem ultrapassa o limite de 10 MB."}
    try:
        w, h, mode, raw = decode_png_stdlib(bytes(png_bytes))
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}

    if size > LARGE_IMAGE_CONFIRM_BYTES and not confirm_large:
        return 409, {
            "ok": False,
            "needs_confirmation": True,
            "width": w,
            "height": h,
            "size_bytes": size,
            "threshold_bytes": LARGE_IMAGE_CONFIRM_BYTES,
            "message": f"Esta imagem tem {w}x{h} ({size / (1024 * 1024):.1f} MB). Confirme para copiar no notebook.",
        }

    if os.name != "nt":
        return 501, {"ok": False, "error": "Clipboard de imagem disponivel apenas no Windows."}

    dib_bytes = rgb_or_rgba_to_dib24(w, h, mode, raw)
    user32, kernel32 = _win32_apis()
    png_fmt = user32.RegisterClipboardFormatW("PNG")
    if not user32.OpenClipboard(None):
        return 503, {"ok": False, "error": "O clipboard do Windows esta ocupado agora. Tente de novo."}
    try:
        user32.EmptyClipboard()
        h_dib = _alloc_global_bytes(kernel32, dib_bytes)
        if not h_dib:
            return 500, {"ok": False, "error": "Falha ao alocar memoria para imagem."}
        if not user32.SetClipboardData(CF_DIB, h_dib):
            kernel32.GlobalFree(h_dib)
            return 500, {"ok": False, "error": "Falha ao gravar imagem no clipboard."}
        if png_fmt:
            h_png = _alloc_global_bytes(kernel32, bytes(png_bytes))
            if h_png and not user32.SetClipboardData(png_fmt, h_png):
                kernel32.GlobalFree(h_png)
    finally:
        user32.CloseClipboard()

    return 200, {
        "ok": True,
        "width": w,
        "height": h,
        "size_bytes": size,
        "message": f"Imagem ({w}x{h}) copiada para a área de transferência do notebook.",
    }


def clear_clipboard() -> tuple[int, dict]:
    import os
    if os.name != "nt":
        return 200, {"ok": True, "message": "Clipboard limpo (simulado)."}
    user32, _ = _win32_apis()
    if not user32.OpenClipboard(None):
        return 503, {"ok": False, "error": "O clipboard do Windows esta ocupado agora."}
    try:
        user32.EmptyClipboard()
    finally:
        user32.CloseClipboard()
    return 200, {"ok": True, "message": "Área de transferência limpa."}
