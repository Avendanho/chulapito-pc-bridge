"""Muxer MP4 ISO BMFF Fast-Start (ftyp -> moov -> mdat) 100% Python stdlib.

Converte quadros H.264 Annex-B (sem B-frames) em arquivo .mp4 reproduzivel
diretamente em Chrome, Safari, Android e VLC, sem ffmpeg nem bibliotecas externas.
"""

from __future__ import annotations

import struct


def _box(btype: bytes, payload: bytes) -> bytes:
    return struct.pack("!I4s", 8 + len(payload), btype) + payload


def _fullbox(btype: bytes, version: int, flags: int, payload: bytes) -> bytes:
    vf = struct.pack("!I", ((version & 0xFF) << 24) | (flags & 0xFFFFFF))
    return _box(btype, vf + payload)


def split_annex_b_nalus(data: bytes) -> list[bytes]:
    """Separa NALUs de um stream H.264 Annex-B (start codes 00 00 01 / 00 00 00 01)."""
    n = len(data)
    starts: list[tuple[int, int]] = []
    i = 0
    while i < n - 3:
        if data[i] == 0 and data[i + 1] == 0:
            if data[i + 2] == 1:
                starts.append((i, i + 3))
                i += 3
                continue
            if i + 3 < n and data[i + 2] == 0 and data[i + 3] == 1:
                starts.append((i, i + 4))
                i += 4
                continue
        i += 1
    if not starts:
        return [data] if data else []
    nalus: list[bytes] = []
    for idx, (_, p_start) in enumerate(starts):
        p_end = starts[idx + 1][0] if idx + 1 < len(starts) else n
        chunk = data[p_start:p_end]
        if chunk:
            nalus.append(chunk)
    return nalus


def mux_h264_to_mp4(
    frames: list[tuple[int, bool, bytes]],
    width: int,
    height: int,
    timescale: int = 90000,
) -> bytes:
    """Empacota lista de (timestamp_us, is_keyframe, annex_b_bytes) em MP4 Fast-Start."""
    if not frames:
        raise ValueError("Nenhum quadro disponivel para gerar o clipe.")

    sps: bytes | None = None
    pps: bytes | None = None
    avcc_samples: list[bytes] = []
    sample_ts_us: list[int] = []
    key_indices: list[int] = []

    for ts_us, is_key, raw in frames:
        nalus = split_annex_b_nalus(raw)
        buf = bytearray()
        has_idr = bool(is_key)
        for nalu in nalus:
            ntype = nalu[0] & 0x1F
            if ntype == 7:
                if sps is None:
                    sps = nalu
                continue
            if ntype == 8:
                if pps is None:
                    pps = nalu
                continue
            if ntype == 9:  # AUD
                continue
            if ntype == 5:
                has_idr = True
            buf.extend(struct.pack("!I", len(nalu)))
            buf.extend(nalu)
        if not buf:
            continue
        idx = len(avcc_samples) + 1  # 1-based for stss
        avcc_samples.append(bytes(buf))
        sample_ts_us.append(int(ts_us))
        if has_idr:
            key_indices.append(idx)

    if not avcc_samples:
        raise ValueError("Nenhum quadro de video valido encontrado no buffer.")
    if sps is None or pps is None:
        raise ValueError("Parametros SPS/PPS H.264 ausentes no buffer de replay.")

    if not key_indices:
        key_indices = [1]

    # Calcula duracoes em unidades de timescale
    deltas: list[int] = []
    for i in range(len(sample_ts_us)):
        if i + 1 < len(sample_ts_us):
            dt_us = max(1000, sample_ts_us[i + 1] - sample_ts_us[i])
        else:
            dt_us = deltas[-1] * 1_000_000 // timescale if deltas else 33333
        deltas.append(max(1, int(round(dt_us * timescale / 1_000_000))))

    total_dur = sum(deltas)
    mdat_body = b"".join(avcc_samples)
    sizes = [len(s) for s in avcc_samples]

    # Compacta stts (run-length encoding)
    stts_entries: list[tuple[int, int]] = []
    for d in deltas:
        if stts_entries and stts_entries[-1][1] == d:
            c, val = stts_entries[-1]
            stts_entries[-1] = (c + 1, val)
        else:
            stts_entries.append((1, d))

    # Build boxes (stco patched after computing moov size)
    ftyp = _box(b"ftyp", b"isom" + struct.pack("!I", 512) + b"isomiso2avc1mp41")

    def build_moov(chunk_offset: int) -> bytes:
        matrix = struct.pack("!9I", 0x00010000, 0, 0, 0, 0x00010000, 0, 0, 0, 0x40000000)
        mvhd_payload = struct.pack("!IIII", 0, 0, timescale, total_dur)
        mvhd_payload += struct.pack("!IH2x8s", 0x00010000, 0x0100, b"\x00" * 8)
        mvhd_payload += matrix + (b"\x00" * 24) + struct.pack("!I", 2)
        mvhd = _fullbox(b"mvhd", 0, 0, mvhd_payload)

        tkhd_payload = struct.pack("!IIIII4x", 0, 0, 1, 0, total_dur)
        tkhd_payload += b"\x00" * 8 + struct.pack("!HHHH", 0, 0, 0, 0)
        tkhd_payload += matrix + struct.pack("!II", int(width) << 16, int(height) << 16)
        tkhd = _fullbox(b"tkhd", 0, 3, tkhd_payload)

        mdhd_payload = struct.pack("!IIIIHH", 0, 0, timescale, total_dur, 0x55C4, 0)
        mdhd = _fullbox(b"mdhd", 0, 0, mdhd_payload)
        hdlr = _fullbox(b"hdlr", 0, 0, struct.pack("!I4s12x", 0, b"vide") + b"VideoHandler\x00")
        vmhd = _fullbox(b"vmhd", 0, 1, struct.pack("!HHHH", 0, 0, 0, 0))
        url_box = _fullbox(b"url ", 0, 1, b"")
        dref = _fullbox(b"dref", 0, 0, struct.pack("!I", 1) + url_box)
        dinf = _box(b"dinf", dref)

        prof = sps[1] if len(sps) > 1 else 0x42
        compat = sps[2] if len(sps) > 2 else 0xE0
        level = sps[3] if len(sps) > 3 else 0x1F
        avcc_cfg = (
            struct.pack("!BBBBBB", 1, prof, compat, level, 0xFF, 0xE1)
            + struct.pack("!H", len(sps)) + sps
            + struct.pack("!B", 1)
            + struct.pack("!H", len(pps)) + pps
        )
        avcc = _box(b"avcC", avcc_cfg)
        avc1_payload = (
            b"\x00" * 6 + struct.pack("!H", 1)
            + b"\x00" * 16
            + struct.pack("!HH", int(width), int(height))
            + struct.pack("!II", 0x00480000, 0x00480000)
            + b"\x00" * 4 + struct.pack("!H", 1)
            + (b"\x00" * 32)
            + struct.pack("!Hh", 0x0018, -1)
            + avcc
        )
        stsd = _fullbox(b"stsd", 0, 0, struct.pack("!I", 1) + _box(b"avc1", avc1_payload))
        stts = _fullbox(b"stts", 0, 0, struct.pack("!I", len(stts_entries)) + b"".join(struct.pack("!II", c, d) for c, d in stts_entries))
        stss = _fullbox(b"stss", 0, 0, struct.pack("!I", len(key_indices)) + b"".join(struct.pack("!I", k) for k in key_indices))
        stsc = _fullbox(b"stsc", 0, 0, struct.pack("!IIII", 1, 1, len(avcc_samples), 1))
        stsz = _fullbox(b"stsz", 0, 0, struct.pack("!II", 0, len(sizes)) + b"".join(struct.pack("!I", s) for s in sizes))
        stco = _fullbox(b"stco", 0, 0, struct.pack("!II", 1, chunk_offset))

        stbl = _box(b"stbl", stsd + stts + stss + stsc + stsz + stco)
        minf = _box(b"minf", vmhd + dinf + stbl)
        mdia = _box(b"mdia", mdhd + hdlr + minf)
        trak = _box(b"trak", tkhd + mdia)
        return _box(b"moov", mvhd + trak)

    dummy_moov = build_moov(0)
    data_offset = len(ftyp) + len(dummy_moov) + 8
    real_moov = build_moov(data_offset)
    mdat = _box(b"mdat", mdat_body)
    return ftyp + real_moov + mdat
