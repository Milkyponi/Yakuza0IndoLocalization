#!/usr/bin/env python3
"""
Yakuza 0 (PC Steam / RGG Old Engine) Localization CLI Tool.

Supports:
  - SLLZ v1 LZSS decompressor (exact ParManager / Gibbed spec)
  - PARC v2.1 Big-Endian reader & surgical packer (0x800 aligned, copies untouched
    files verbatim, supports nested PAR archives like auth_w64_e/*.par -> cmn.par)
  - CmnBin reader & fixed-buffer in-place writer (256B long / 128B short, parallel JA)
  - MSG (wdr.par/msg/*.msg) reader & exact rebuilder (MsgProperties: Color/Sign/Pause/
    Parenthesis + non-text properties + IsEndProperty + pointer1/talkers/remainder)
  - 20070319 Table (*.bin_c + parallel *.bin_j) reader & surgical rebuilder (modifies
    ONLY targeted string columns, preserves all other columns verbatim)
  - Dual-Key Cache & Translation Memory exporter (ready for Yakuza 0 Director's Cut reuse)
  - Forensic container verifier (decodes active .par vs .orig.bak directly from disk)

Zero external dependencies (Python 3 stdlib only).
"""

import argparse
import glob
import gzip
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import tempfile
from collections import Counter, defaultdict

TAG_RE = re.compile(
    r"<Color:(?:Default|\d+|\d+,\d+,\d+,\d+)>"
    r"|<Sign:\d+>"
    r"|(?<!\d)%(?:\d+\$)?[-+0#]*(?:\d+)?(?:\.\d+)?[hlL]?[diuoxXfFeEgGaAcspn%]"
)

# ---------------------------------------------------------------------------
# SLLZ v1 Decompression
# ---------------------------------------------------------------------------

def decompress_sllz_v1(data: bytes) -> bytes:
    if len(data) < 16 or data[:4] != b"SLLZ":
        return data
    endian = data[4]
    ver = data[5]
    fmt = "<HII" if endian == 0 else ">HII"
    hdr_size, uncomp_size, comp_size = struct.unpack(fmt, data[6:16])
    if ver != 1:
        raise ValueError(f"Unsupported SLLZ version: {ver}")
    out = bytearray(uncomp_size)
    in_pos = hdr_size
    out_pos = 0
    flag = data[in_pos]
    in_pos += 1
    flag_count = 8
    while out_pos < uncomp_size:
        is_match = (flag & 0x80) == 0x80
        flag = (flag << 1) & 0xFF
        flag_count -= 1
        if flag_count == 0:
            flag = data[in_pos]
            in_pos += 1
            flag_count = 8
        if is_match:
            cf = data[in_pos] | (data[in_pos + 1] << 8)
            in_pos += 2
            dist = 1 + (cf >> 4)
            cnt = 3 + (cf & 0x0F)
            for _ in range(cnt):
                out[out_pos] = out[out_pos - dist]
                out_pos += 1
        else:
            out[out_pos] = data[in_pos]
            in_pos += 1
            out_pos += 1
    return bytes(out)


# ---------------------------------------------------------------------------
# PARC v2.1 Big-Endian Reader & Surgical Packer
# ---------------------------------------------------------------------------

def parse_parc(data: bytes) -> dict:
    if len(data) < 32 or data[:4] != b"PARC":
        raise ValueError("Not a valid PARC archive")
    hdr_prefix = data[:16]
    be = data[5] == 1
    e = ">" if be else "<"
    folder_cnt, folder_off, file_cnt, file_off = struct.unpack(f"{e}IIII", data[16:32])

    pos = 32
    folder_names_raw = [data[pos + i * 64 : pos + (i + 1) * 64] for i in range(folder_cnt)]
    pos += folder_cnt * 64
    file_names_raw = [data[pos + i * 64 : pos + (i + 1) * 64] for i in range(file_cnt)]

    folders = []
    for i in range(folder_cnt):
        raw_entry = data[folder_off + i * 32 : folder_off + (i + 1) * 32]
        vals = struct.unpack(f"{e}8I", raw_entry)
        folders.append({
            "name_raw": folder_names_raw[i],
            "name": folder_names_raw[i].split(b"\x00", 1)[0].decode("utf-8", "replace"),
            "sub_cnt": vals[0],
            "sub_idx": vals[1],
            "fi_cnt": vals[2],
            "fi_idx": vals[3],
            "raw_entry": raw_entry,
        })

    files = []
    for i in range(file_cnt):
        raw_entry = data[file_off + i * 32 : file_off + (i + 1) * 32]
        cf, osz, csz, off_lo, attr, off_hi, ts1, ts2 = struct.unpack(f"{e}8I", raw_entry)
        off = off_lo | ((off_hi & 0xFFFF) << 32) if off_hi < 64 else off_lo
        files.append({
            "idx": i,
            "name_raw": file_names_raw[i],
            "name": file_names_raw[i].split(b"\x00", 1)[0].decode("utf-8", "replace"),
            "comp_flags": cf,
            "orig_size": osz,
            "comp_size": csz,
            "data_off": off,
            "attr": attr,
            "ts1": ts1,
            "ts2": ts2,
        })

    visited = set()

    def walk(fidx, prefix):
        if fidx in visited or fidx >= len(folders):
            return
        visited.add(fidx)
        fo = folders[fidx]
        cur = prefix if fo["name"] in (".", "") else (f"{prefix}/{fo['name']}" if prefix else fo["name"])
        for j in range(fo["fi_idx"], min(fo["fi_idx"] + fo["fi_cnt"], len(files))):
            fi = files[j]
            fi["path"] = f"{cur}/{fi['name']}" if cur else fi["name"]
        for j in range(fo["sub_idx"], min(fo["sub_idx"] + fo["sub_cnt"], len(folders))):
            walk(j, cur)

    if folders:
        walk(0, "")
    for fi in files:
        if "path" not in fi:
            fi["path"] = fi["name"]

    return {
        "hdr_prefix": hdr_prefix,
        "be": be,
        "e": e,
        "folders": folders,
        "files": files,
        "data": data,
    }


def parc_get_file(parc: dict, path: str) -> bytes:
    for fi in parc["files"]:
        if fi["path"] == path:
            raw = parc["data"][fi["data_off"] : fi["data_off"] + fi["comp_size"]]
            return decompress_sllz_v1(raw) if fi["comp_flags"] != 0 else raw
    raise KeyError(f"Path not found in PARC: {path}")


def parc_get_raw_slice(parc: dict, fi: dict) -> bytes:
    return parc["data"][fi["data_off"] : fi["data_off"] + fi["comp_size"]]


def repack_parc(orig_data: bytes, overrides: dict, align: int = 0x800) -> bytes:
    """
    Repack a PARC v2.1 archive replacing ONLY paths present in `overrides` (path -> uncompressed bytes).
    All untouched entries are copied raw (compressed or uncompressed) verbatim.
    Replaced entries are written uncompressed (comp_flags = 0), 0x800 sector-aligned.
    """
    parc = parse_parc(orig_data)
    e = parc["e"]
    folders = parc["folders"]
    files = parc["files"]

    folder_cnt = len(folders)
    file_cnt = len(files)

    folder_off = 32 + folder_cnt * 64 + file_cnt * 64
    file_off = folder_off + folder_cnt * 32
    header_end = file_off + file_cnt * 32

    def align_up(val, a):
        return (val + a - 1) & ~(a - 1)

    data_start = align_up(header_end, align)

    # Build payload stream & updated file table
    payload = bytearray()
    cur_off = data_start
    new_file_entries = []
    replaced = set()

    for fi in files:
        pad = align_up(cur_off, align) - cur_off
        if pad:
            payload.extend(b"\x00" * pad)
            cur_off += pad

        path = fi["path"]
        if path in overrides:
            new_raw = overrides[path]
            cf = 0
            osz = len(new_raw)
            csz = len(new_raw)
            blob = new_raw
            replaced.add(path)
        else:
            cf = fi["comp_flags"]
            osz = fi["orig_size"]
            csz = fi["comp_size"]
            blob = parc_get_raw_slice(parc, fi)

        off_lo = cur_off & 0xFFFFFFFF
        off_hi = (cur_off >> 32) & 0xFFFF
        new_file_entries.append(
            struct.pack(f"{e}8I", cf, osz, csz, off_lo, fi["attr"], off_hi, fi["ts1"], fi["ts2"])
        )
        payload.extend(blob)
        cur_off += len(blob)

    missing = set(overrides.keys()) - replaced
    if missing:
        raise KeyError(f"Override paths not found in PARC: {sorted(missing)}")

    # Assemble header + payload
    out = bytearray()
    out.extend(parc["hdr_prefix"])
    out.extend(struct.pack(f"{e}IIII", folder_cnt, folder_off, file_cnt, file_off))
    for fo in folders:
        out.extend(fo["name_raw"])
    for fi in files:
        out.extend(fi["name_raw"])
    for fo in folders:
        out.extend(fo["raw_entry"])
    for ent in new_file_entries:
        out.extend(ent)
    if len(out) < data_start:
        out.extend(b"\x00" * (data_start - len(out)))
    out.extend(payload)
    # RGG Old Engine reads PARC entries using sector-aligned 0x800 (2048-byte) I/O.
    # 5,386/5,386 vanilla Yakuza 0 .par archives (including nested cmn.par) are exact multiples of 0x800.
    # Missing EOF padding causes a short read & infinite loader spin-loop when reading the final entry!
    eof_pad = align_up(len(out), align) - len(out)
    if eof_pad:
        out.extend(b"\x00" * eof_pad)
    return bytes(out)


# ---------------------------------------------------------------------------
# CmnBin Reader & Fixed-Buffer In-Place Writer (auth_w64_e & hact.par)
# ---------------------------------------------------------------------------

CMN_PAT = bytes([0x8E, 0x9A, 0x96, 0x8B])


def parse_cmn_bin(raw: bytes) -> list:
    """
    Parse all English subtitle slots (with optional paired Japanese reference) in a cmn.bin.
    Returns list of dicts: {idx, offset, max_len, en, ja, block_type}.
    """
    entries = []
    idx = raw.find(CMN_PAT, 0)
    seq = 0
    while idx != -1:
        pos = idx + 16
        if pos + 8 > len(raw):
            break
        typ = struct.unpack(">Q", raw[pos : pos + 8])[0]
        pos += 8
        if typ == 0:
            pos += 40
            if pos + 8 > len(raw):
                break
            n_ja, n_en = struct.unpack(">II", raw[pos : pos + 8])
            pos += 24
            if n_ja <= 0x1000 and n_en <= 0x1000:
                ja_list = []
                for _ in range(n_ja):
                    pos += 16
                    s = raw[pos : pos + 256].split(b"\x00", 1)[0].decode("shift_jis", "replace")
                    ja_list.append(s)
                    pos += 256
                for i in range(n_en):
                    pos += 16
                    s = raw[pos : pos + 256].split(b"\x00", 1)[0].decode("utf-8", "replace")
                    if s.strip():
                        ja_ref = ja_list[i] if i < len(ja_list) else ""
                        entries.append({
                            "seq": seq,
                            "offset": pos,
                            "max_len": 256,
                            "en": s,
                            "ja": ja_ref,
                            "block_type": "long",
                        })
                        seq += 1
                    pos += 256
        else:
            pos += 266
            if pos + 4 > len(raw):
                break
            n_ja = struct.unpack(">I", raw[pos : pos + 4])[0]
            pos += 32
            if n_ja <= 0x1000:
                ja_list = []
                for _ in range(n_ja):
                    pos += 16
                    s = raw[pos : pos + 128].split(b"\x00", 1)[0].decode("shift_jis", "replace")
                    ja_list.append(s)
                    pos += 128
                if pos + 4 <= len(raw):
                    n_en = struct.unpack(">I", raw[pos : pos + 4])[0]
                    pos += 32
                    if n_en <= 0x1000:
                        for i in range(n_en):
                            pos += 16
                            s = raw[pos : pos + 128].split(b"\x00", 1)[0].decode("utf-8", "replace")
                            if s.strip():
                                ja_ref = ja_list[i] if i < len(ja_list) else ""
                                entries.append({
                                    "seq": seq,
                                    "offset": pos,
                                    "max_len": 128,
                                    "en": s,
                                    "ja": ja_ref,
                                    "block_type": "short",
                                })
                                seq += 1
                            pos += 128
        idx = raw.find(CMN_PAT, idx + 4)
    return entries


def patch_cmn_bin(raw: bytes, trans_by_seq: dict) -> bytes:
    """In-place patch of fixed-width subtitle buffers in cmn.bin. Strictly checks byte limits."""
    entries = parse_cmn_bin(raw)
    buf = bytearray(raw)
    for ent in entries:
        seq = ent["seq"]
        if seq not in trans_by_seq:
            continue
        new_text = trans_by_seq[seq]
        encoded = new_text.encode("utf-8")
        max_bytes = ent["max_len"] - 1
        if len(encoded) > max_bytes:
            raise ValueError(
                f"CmnBin seq={seq} offset=0x{ent['offset']:x} exceeds buffer limit: "
                f"{len(encoded)} > {max_bytes} bytes: {new_text!r}"
            )
        off = ent["offset"]
        buf[off : off + ent["max_len"]] = encoded + b"\x00" * (ent["max_len"] - len(encoded))
    return bytes(buf)


# ---------------------------------------------------------------------------
# MSG (wdr.par/msg/*.msg) Reader & Exact Rebuilder
# ---------------------------------------------------------------------------

def _read_cstr(buf: bytes, off: int) -> str:
    if off <= 0 or off >= len(buf):
        return ""
    end = buf.find(b"\x00", off)
    if end == -1:
        end = len(buf)
    return buf[off:end].decode("utf-8", "replace")


def _clean_msg_text(text: str, remove_linebreaks: bool = True, remove_tags: bool = True) -> str:
    temp = text
    if remove_linebreaks:
        temp = temp.replace("\r\n", "#").replace("\n", "#")
    if remove_tags:
        temp = re.sub(r"<Color[^>]*>", "", temp)
        temp = re.sub(r"<[^>]*>", "#", temp)
    return temp


def _is_text_generated_prop(prop16: bytes) -> bool:
    h0, h1 = prop16[0], prop16[1]
    if h0 == 0x02 and h1 in (0x07, 0x08, 0x09, 0x0F):
        return True
    if h0 == 0x02 and h1 == 0x0E and prop16[3] in (0x00, 0x01):
        return True
    return False


def _make_prop16(h0: int, h1: int, u1: bytes, pos: int, u2: bytes) -> bytes:
    return bytes([h0, h1]) + u1 + struct.pack(">h", pos) + u2


def _extract_text_properties(text: str) -> list:
    """
    Rebuild Pause, Parenthesis, Color, and Sign 16-byte MsgProperties from translated text.
    Matches TFGame.Yakuza0 Msg/Subtitle.cs exactly.
    Returns list of (order, pos, bytes16).
    """
    props = []
    clean_text = _clean_msg_text(text, True, True)
    text_with_tags = _clean_msg_text(text, True, False)

    for m in re.finditer(r"(,\s)|(、)", clean_text):
        pos = m.start() + 1
        u1 = struct.pack(">H", 10) + b"\x00\x00"
        props.append((-1, pos, _make_prop16(0x02, 0x09, u1, pos, b"\x00" * 8)))

    for m in re.finditer(r"([\?|？][\s|#])|([\!|！][\s|#])|(\.\s)|(。[\s]*)|(…[^…）？！])", clean_text):
        pos = m.start() + 1
        u1 = struct.pack(">H", 20) + b"\x00\x00"
        props.append((-1, pos, _make_prop16(0x02, 0x09, u1, pos, b"\x00" * 8)))

    for m in re.finditer(r"[\(|（]", clean_text):
        pos = m.start()
        props.append((-1, pos, _make_prop16(0x02, 0x0E, b"\x00\x00\x00\x00", pos, b"\x00" * 8)))

    for m in re.finditer(r"[\)|）]", clean_text):
        pos = m.start() + 1
        props.append((-1, pos, _make_prop16(0x02, 0x0E, b"\x00\x01\x00\x00", pos, b"\x00" * 8)))

    tag_pat = re.compile(r"(<Sign:(?P<SCode>\d+)>)|(<Color:(?P<CCode>(?:Default|\d+|\d+,\d+,\d+,\d+))>)")
    while True:
        m = tag_pat.search(text_with_tags)
        if not m:
            break
        idx = m.start()
        val = m.group(0)
        if val.startswith("<Sign:"):
            code = int(m.group("SCode"))
            tlen = len(val)
            u2 = struct.pack(">HH", code, tlen) + b"\x00\x00\x00\x00"
            props.append((-1, idx, _make_prop16(0x02, 0x0F, b"\x00\x00\x00\x00", idx, u2)))
            text_with_tags = text_with_tags[:idx] + "#" + text_with_tags[m.end() :]
        else:
            ccode = m.group("CCode")
            if ccode == "Default":
                u2 = b"\x00\x00\x00\x0F\x00\x00\x00\x00"
                props.append((-1, idx, _make_prop16(0x02, 0x08, b"\x00\x00\x00\x00", idx, u2)))
            else:
                tlen = len(val)
                if "," in ccode:
                    r, g, b, a = [int(x) for x in ccode.split(",")]
                    u1 = struct.pack(">H", a) + b"\x00\x00"
                    u2 = b"\x00\x00" + struct.pack(">HBBBB", tlen, a, r, g, b)
                else:
                    col = int(ccode)
                    u1 = struct.pack(">H", col) + b"\x00\x00"
                    u2 = b"\x00\x00" + struct.pack(">H", tlen) + b"\x00\x00\x00\x00"
                props.append((-1, idx, _make_prop16(0x02, 0x07, u1, idx, u2)))
            text_with_tags = text_with_tags[:idx] + text_with_tags[m.end() :]
    return props


def _sort_msg_props(props: list) -> bytes:
    """Sort MsgProperties identically to TFGame.Yakuza0 MsgProperty.CompareTo."""
    from functools import cmp_to_key

    def cmp(a, b):
        oa, pa, _ = a
        ob, pb, _ = b
        if oa >= 0 and ob >= 0:
            return (oa > ob) - (oa < ob)
        if oa < 0 and ob < 0:
            return (pa > pb) - (pa < pb)
        if oa >= 0 and ob < 0:
            if pa != pb:
                return (pa > pb) - (pa < pb)
            return -1 if pa == 0 else 1
        # oa < 0 and ob >= 0
        if pa != pb:
            return (pa > pb) - (pa < pb)
        return 1 if pa == 0 else -1

    ordered = sorted(props, key=cmp_to_key(cmp))
    return b"".join(x[2] for x in ordered)


def parse_msg(raw: bytes) -> dict:
    """Parse a Yakuza 0 .msg file, including groups, entries, talkers, and speaker hints."""
    if len(raw) < 24:
        return {"entries": [], "talkers": []}
    count = raw[3]
    ptr1 = struct.unpack(">I", raw[8:12])[0]
    cnt1 = struct.unpack(">H", raw[12:14])[0]
    num_talkers = struct.unpack(">H", raw[14:16])[0]
    ptr_talkers = struct.unpack(">I", raw[16:20])[0]
    ptr_rem = struct.unpack(">I", raw[20:24])[0]

    talkers = []
    if ptr_talkers > 0:
        for i in range(num_talkers):
            off = struct.unpack(">I", raw[ptr_talkers + i * 4 : ptr_talkers + (i + 1) * 4])[0]
            talkers.append(_read_cstr(raw, off))

    entries = []
    seq = 0
    for g in range(count):
        base = 0x18 + g * 0x10
        if base + 16 > len(raw):
            break
        group_off = struct.unpack(">I", raw[base + 4 : base + 8])[0]
        str_cnt = raw[base + 9]
        for j in range(str_cnt):
            eb = group_off + j * 12
            if eb + 12 > len(raw):
                break
            str_len = struct.unpack(">H", raw[eb : eb + 2])[0]
            prop_cnt = raw[eb + 2]
            str_off = struct.unpack(">I", raw[eb + 4 : eb + 8])[0]
            prop_off = struct.unpack(">I", raw[eb + 8 : eb + 12])[0]
            if str_len == 0 or str_off == 0:
                continue
            text = _read_cstr(raw, str_off)
            if not text.strip():
                continue
            # Try to resolve speaker index from properties (often header 01 00 or 04 xx -> talker idx)
            speaker = ""
            pbytes = raw[prop_off : prop_off + prop_cnt * 16]
            for pi in range(prop_cnt):
                p16 = pbytes[pi * 16 : (pi + 1) * 16]
                # Type 0x02 0x05 or 0x01 0x00 sometimes carries talker index in byte 2..3 or 8..9
                if p16[0] == 0x01 and p16[1] == 0x00:
                    tidx = struct.unpack(">H", p16[2:4])[0]
                    if 0 <= tidx < len(talkers) and not talkers[tidx].startswith("Talk_"):
                        speaker = talkers[tidx]
                        break
            entries.append({
                "seq": seq,
                "group": g,
                "item": j,
                "str_off": str_off,
                "speaker": speaker,
                "en": text,
            })
            seq += 1

    return {
        "count": count,
        "ptr1": ptr1,
        "cnt1": cnt1,
        "num_talkers": num_talkers,
        "ptr_talkers": ptr_talkers,
        "ptr_rem": ptr_rem,
        "talkers": talkers,
        "entries": entries,
    }


def rebuild_msg(raw: bytes, trans_by_str_off: dict) -> bytes:
    """
    Exact rebuilder for Yakuza 0 .msg matching TFGame.Yakuza0 Msg/File.cs.
    `trans_by_str_off`: dict mapping original `str_off` -> translated string (with \r\n).
    Talkers are kept untouched (Keep-EN policy).
    """
    hdr_prefix = raw[:3]
    count = raw[3]
    hdr_mid = raw[4:8]
    in_ptr1 = struct.unpack(">I", raw[8:12])[0]
    in_cnt1 = struct.unpack(">H", raw[12:14])[0]
    num_talkers = struct.unpack(">H", raw[14:16])[0]
    in_ptr_talkers = struct.unpack(">I", raw[16:20])[0]
    in_ptr_rem = struct.unpack(">I", raw[20:24])[0]

    data_ptr1 = raw[in_ptr1 : in_ptr1 + in_cnt1 * 16] if in_cnt1 > 0 and in_ptr1 > 0 else b""

    out = bytearray()
    out.extend(hdr_prefix)
    out.append(count)
    out.extend(hdr_mid)
    out.extend(struct.pack(">IHHII", 0, in_cnt1, num_talkers, 0, 0))

    unk_buf = bytearray()
    prop_buf = bytearray()
    str_buf = bytearray()

    unk_offsets = []
    str_lengths = []
    prop_counts = []
    str_offsets = []
    prop_offsets = []
    total_str_count = 0

    for i in range(count):
        base = 0x18 + i * 0x10
        unk_off = struct.unpack(">I", raw[base : base + 4])[0]
        grp_off = struct.unpack(">I", raw[base + 4 : base + 8])[0]
        unk_cnt = raw[base + 8]
        str_cnt = raw[base + 9]
        tail6 = raw[base + 10 : base + 16]
        total_str_count += str_cnt

        out.extend(struct.pack(">IIBB", 0, grp_off, unk_cnt, str_cnt))
        out.extend(tail6)

        if unk_off != 0:
            unk_offsets.append(len(unk_buf))
            unk_buf.extend(raw[unk_off : unk_off + unk_cnt * 12])
        else:
            unk_offsets.append(-1)

        for j in range(str_cnt):
            eb = grp_off + j * 12
            in_slen = struct.unpack(">H", raw[eb : eb + 2])[0]
            in_pcnt = raw[eb + 2]
            in_soff = struct.unpack(">I", raw[eb + 4 : eb + 8])[0]
            in_poff = struct.unpack(">I", raw[eb + 8 : eb + 12])[0]
            orig_pbytes = raw[in_poff : in_poff + in_pcnt * 16]

            if in_slen == 0 or in_soff == 0:
                str_lengths.append(0)
                prop_counts.append(in_pcnt)
                str_offsets.append(len(str_buf))
                prop_offsets.append(len(prop_buf))
                str_buf.append(0)
                prop_buf.extend(orig_pbytes)
            else:
                orig_text = _read_cstr(raw, in_soff)
                if in_soff in trans_by_str_off and trans_by_str_off[in_soff] != orig_text:
                    tr_text = trans_by_str_off[in_soff]
                    # Rebuild properties carefully
                    clean_orig_len = len(_clean_msg_text(orig_text, True, True))
                    clean_tr_len = len(_clean_msg_text(tr_text, True, True))
                    new_props = _extract_text_properties(tr_text)
                    for pi in range(in_pcnt):
                        p16 = orig_pbytes[pi * 16 : (pi + 1) * 16]
                        if not _is_text_generated_prop(p16):
                            ppos = struct.unpack(">h", p16[6:8])[0]
                            is_end = (ppos == clean_orig_len)
                            if is_end or ppos > clean_tr_len:
                                ppos = clean_tr_len
                            p16_upd = p16[:6] + struct.pack(">h", ppos) + p16[8:]
                            new_props.append((pi, ppos, p16_upd))
                    rebuilt_pbytes = _sort_msg_props(new_props)
                    enc = tr_text.encode("utf-8")
                    str_lengths.append(len(enc))
                    prop_counts.append(len(rebuilt_pbytes) // 16)
                    str_offsets.append(len(str_buf))
                    prop_offsets.append(len(prop_buf))
                    str_buf.extend(enc + b"\x00")
                    prop_buf.extend(rebuilt_pbytes)
                else:
                    # Untranslated entry: keep original string & properties 100% verbatim!
                    enc = orig_text.encode("utf-8")
                    str_lengths.append(in_slen)
                    prop_counts.append(in_pcnt)
                    str_offsets.append(len(str_buf))
                    prop_offsets.append(len(prop_buf))
                    str_buf.extend(enc + b"\x00")
                    prop_buf.extend(orig_pbytes)

    prop_base = len(out) + total_str_count * 12
    unk_base = prop_base + len(prop_buf)
    str_base = unk_base + len(unk_buf)

    for i in range(count):
        if unk_offsets[i] >= 0:
            struct.pack_into(">I", out, 0x18 + i * 0x10, unk_offsets[i] + unk_base)

    for i in range(total_str_count):
        out.extend(
            struct.pack(
                ">HBBII",
                str_lengths[i],
                prop_counts[i],
                0,
                str_offsets[i] + str_base,
                prop_offsets[i] + prop_base,
            )
        )

    out.extend(prop_buf)
    if unk_buf:
        out.extend(unk_buf)
    out.extend(str_buf)

    # Pad to 4-byte boundary
    rem4 = len(out) % 4
    if rem4:
        out.extend(b"\x00" * (4 - rem4))

    if in_ptr1 > 0:
        out_ptr1 = len(out)
        struct.pack_into(">I", out, 8, out_ptr1)
        out.extend(data_ptr1)

    if in_ptr_talkers > 0:
        out_ptr_talkers = len(out)
        struct.pack_into(">I", out, 16, out_ptr_talkers)
        t_str_buf = bytearray()
        base_t_off = out_ptr_talkers + num_talkers * 4
        t_offs = []
        for i in range(num_talkers):
            orig_t_off = struct.unpack(">I", raw[in_ptr_talkers + i * 4 : in_ptr_talkers + (i + 1) * 4])[0]
            t_str = _read_cstr(raw, orig_t_off) if orig_t_off > 0 else ""
            t_offs.append(base_t_off + len(t_str_buf))
            t_str_buf.extend(t_str.encode("utf-8") + b"\x00")
        for off in t_offs:
            out.extend(struct.pack(">I", off))
        out.extend(t_str_buf)

    if in_ptr_rem > 0:
        out_ptr_rem = len(out)
        struct.pack_into(">I", out, 20, out_ptr_rem)
        out.extend(raw[in_ptr_rem:])

    return bytes(out)


# ---------------------------------------------------------------------------
# 20070319 Table Reader & Surgical Rebuilder (*.bin_c / *.bin_j)
# ---------------------------------------------------------------------------

def parse_table_20070319(raw: bytes) -> dict:
    if len(raw) < 16 or raw[:4] != b"\x20\x07\x03\x19":
        raise ValueError("Not a valid 20070319 table")
    p_cnt, e_cnt = struct.unpack(">II", raw[4:12])
    hdr_end = 16 + 64 * p_cnt
    cur = 0
    params = []
    for p in range(p_cnt):
        base = 16 + 64 * p
        name_raw = raw[base : base + 48]
        pname = name_raw.split(b"\x00", 1)[0].decode("utf-8", "replace")
        ptype, pcnt, psize, punk = struct.unpack(">IIII", raw[base + 48 : base + 64])
        pbuf = raw[hdr_end + cur : hdr_end + cur + psize] if psize > 0 else b""
        cur += psize

        values = None
        if psize > 0:
            if ptype == 0:  # string
                parts = pbuf.split(b"\x00")
                values = [parts[i].decode("utf-8", "replace") if i < len(parts) else "" for i in range(e_cnt)]
            elif ptype == 1:  # string_tbl (unique pool + index table)
                # Find end of `pcnt` null-terminated strings
                pos = 0
                uniq = []
                for _ in range(pcnt):
                    end = pbuf.find(b"\x00", pos)
                    if end == -1:
                        break
                    uniq.append(pbuf[pos:end].decode("utf-8", "replace"))
                    pos = end + 1
                # Remaining bytes are index table (1 byte if pcnt <= 256, else 2 bytes BE)
                idx_bytes = pbuf[pos:]
                if pcnt <= 256 and len(idx_bytes) >= e_cnt:
                    idxs = list(idx_bytes[:e_cnt])
                else:
                    idxs = [struct.unpack(">H", idx_bytes[i * 2 : i * 2 + 2])[0] for i in range(e_cnt)]
                values = [uniq[idx] if idx < len(uniq) else "" for idx in idxs]
            elif ptype == 2:  # string_idx (2-byte BE row_id + cstr)
                values = [""] * e_cnt
                q = 0
                for _ in range(pcnt):
                    if q + 2 > len(pbuf):
                        break
                    rid = struct.unpack(">H", pbuf[q : q + 2])[0]
                    end = pbuf.find(b"\x00", q + 2)
                    if end == -1:
                        break
                    s = pbuf[q + 2 : end].decode("utf-8", "replace")
                    if rid < e_cnt:
                        values[rid] = s
                    q = end + 1

        params.append({
            "name": pname,
            "name_raw": name_raw,
            "ptype": ptype,
            "pcnt": pcnt,
            "psize": psize,
            "punk": punk,
            "raw_buf": pbuf,
            "values": values,
        })
    return {
        "entry_count": e_cnt,
        "header_tail": raw[12:16],
        "params": params,
        "trailing": raw[hdr_end + cur :],
    }


def rebuild_table_20070319(raw: bytes, cell_updates: dict) -> bytes:
    """
    Surgically rebuild a 20070319 table.
    `cell_updates`: dict of `(col_name, row_idx) -> new_text`.
    Untouched columns copy their original binary buffer 100% verbatim.
    """
    tbl = parse_table_20070319(raw)
    e_cnt = tbl["entry_count"]
    params = tbl["params"]

    updates_by_col = defaultdict(dict)
    for (col_name, row_idx), val in cell_updates.items():
        updates_by_col[col_name][row_idx] = val

    out_hdr = bytearray()
    out_hdr.extend(b"\x20\x07\x03\x19")
    out_hdr.extend(struct.pack(">II", len(params), e_cnt))
    out_hdr.extend(tbl["header_tail"])

    out_body = bytearray()
    for p in params:
        cname = p["name"]
        ptype = p["ptype"]
        if cname not in updates_by_col or p["values"] is None:
            out_hdr.extend(p["name_raw"])
            out_hdr.extend(struct.pack(">IIII", ptype, p["pcnt"], p["psize"], p["punk"]))
            out_body.extend(p["raw_buf"])
            continue

        vals = list(p["values"])
        for ridx, new_val in updates_by_col[cname].items():
            vals[ridx] = new_val

        buf = bytearray()
        if ptype == 0:
            for v in vals:
                buf.extend(v.encode("utf-8") + b"\x00")
            new_pcnt = len(vals)
        elif ptype == 1:
            uniq = []
            u_map = {}
            for v in vals:
                if v not in u_map:
                    u_map[v] = len(uniq)
                    uniq.append(v)
            for u in uniq:
                buf.extend(u.encode("utf-8") + b"\x00")
            if len(uniq) <= 256:
                for v in vals:
                    buf.append(u_map[v])
            else:
                for v in vals:
                    buf.extend(struct.pack(">H", u_map[v]))
            new_pcnt = len(uniq)
        elif ptype == 2:
            cnt = 0
            for ridx, v in enumerate(vals):
                if v != "":
                    buf.extend(struct.pack(">H", ridx))
                    buf.extend(v.encode("utf-8") + b"\x00")
                    cnt += 1
            new_pcnt = cnt
        else:
            raise ValueError(f"Unsupported editable column type {ptype} for column {cname}")

        # RGG 20070319 tables require every column buffer size to be 4-byte aligned!
        while len(buf) % 4 != 0:
            buf.append(0)

        out_hdr.extend(p["name_raw"])
        out_hdr.extend(struct.pack(">IIII", ptype, new_pcnt, len(buf), p["punk"]))
        out_body.extend(buf)

    out_hdr.extend(out_body)
    out_hdr.extend(tbl["trailing"])
    return bytes(out_hdr)


# ---------------------------------------------------------------------------
# MFPB (soundpar/sound.par/*.mfp) Reader & Fixed-Buffer In-Place Writer
# ---------------------------------------------------------------------------

MFPB_MAX_SIZE = 0xC0  # 192 bytes fixed slot (191 bytes max UTF-8 + NUL)


def parse_mfpb(raw: bytes) -> dict | None:
    """Parse a Yakuza 0 .mfp file (MFPB). Returns dict {offset, max_len, en, ja} or None."""
    if len(raw) < 0x28 or raw[:4] != b"mfpb":
        return None
    p1, p2 = struct.unpack(">ii", raw[0x20:0x28])
    if p2 <= 0 or p2 > len(raw) - 4:
        return None
    off2 = struct.unpack(">I", raw[p2 : p2 + 4])[0]
    if off2 <= 0 or off2 >= len(raw):
        return None
    en_s = _read_cstr(raw, off2)
    if not en_s.strip():
        return None
    ja_s = ""
    if 0 < p1 <= len(raw) - 4:
        off1 = struct.unpack(">I", raw[p1 : p1 + 4])[0]
        if 0 < off1 < len(raw):
            ja_s = _read_cstr(raw, off1)
    return {
        "offset": off2,
        "max_len": MFPB_MAX_SIZE,
        "en": en_s,
        "ja": ja_s,
    }


def patch_mfpb(raw: bytes, new_text: str) -> bytes:
    """In-place patch of the English subtitle slot in an MFPB .mfp file."""
    info = parse_mfpb(raw)
    if info is None:
        raise ValueError("Invalid MFPB file without English subtitle")
    enc = new_text.encode("utf-8")
    max_bytes = info["max_len"] - 1
    if len(enc) > max_bytes:
        raise ValueError(f"MFPB text exceeds {max_bytes} bytes ({len(enc)}): {new_text!r}")
    buf = bytearray(raw)
    off = info["offset"]
    buf[off : off + info["max_len"]] = enc + b"\x00" * (info["max_len"] - len(enc))
    return bytes(buf)


# ---------------------------------------------------------------------------
# Generic Big-Endian Pointer-Pool Helper (Shop, Common/Shop, AI Popup)
# ---------------------------------------------------------------------------

def _rebuild_ptr_pool(raw: bytes, ptr_locs: list[int], pool_start: int, updates_by_ptr_off: dict) -> bytes:
    """
    Surgically rebuild a Big-Endian pointer-table + UTF-8 cstring pool binary.
    `raw[:pool_start]` is kept 100% verbatim except for updating uint32 BE offsets
    at every `ptr_off` in `ptr_locs`.
    `updates_by_ptr_off`: dict of `ptr_off -> new_text`.
    Preserves original string ordering and shared-offset aliasing for untouched slots.
    """
    hdr = bytearray(raw[:pool_start])
    # Collect original strings in pool order for untouched preservation, plus updated slots
    pool = bytearray()
    # Map (orig_off, final_text) -> new_off so identical untouched aliases stay shared,
    # while individually modified slots get exact offsets.
    placed = {}
    # Order pointer writes deterministically by (orig_off, ptr_off)
    slots = []
    for p_off in ptr_locs:
        orig_v = struct.unpack_from(">I", raw, p_off)[0]
        if orig_v == 0:
            continue
        orig_s = _read_cstr(raw, orig_v)
        new_s = updates_by_ptr_off.get(p_off, orig_s)
        slots.append((orig_v, p_off, orig_s, new_s))

    # Preserve original pool layout order by sorting by orig_v
    slots.sort(key=lambda x: (x[0], x[1]))
    for orig_v, p_off, orig_s, new_s in slots:
        key = (orig_v, new_s)
        if key not in placed:
            new_off = pool_start + len(pool)
            pool.extend(new_s.encode("utf-8") + b"\x00")
            placed[key] = new_off
        struct.pack_into(">I", hdr, p_off, placed[key])

    return bytes(hdr) + bytes(pool)


# ---------------------------------------------------------------------------
# WDR Shop (wdr.par/shop/{bar,ex_shop,restaurant,shop}*.bin)
# ---------------------------------------------------------------------------

def _shop_ptr_specs(raw: bytes, inner_path: str) -> tuple[int, list[tuple[int, str]]]:
    """Return (pool_start, [(ptr_off, slot_role), ...]) for any wdr.par/shop/*.bin."""
    u0, h4, h6, u8, hdr_end = struct.unpack_from(">IHHII", raw, 0)
    kind = os.path.basename(inner_path).rstrip("0123456789.bin")
    pool_start = struct.unpack_from(">I", raw, 0x10)[0]
    specs = []
    for o in range(0x10, 0xBC, 4):
        v = struct.unpack_from(">I", raw, o)[0]
        if v != 0:
            role = "bone" if o == 0xB8 else ("hdr_kiryu" if ((o - 0x10) // 4) % 2 == 0 else "hdr_majima")
            specs.append((o, role))
    if kind == "bar":
        v108 = struct.unpack_from(">I", raw, 0x108)[0]
        if v108 != 0:
            specs.append((0x108, "speaker"))
    stride = 0x58 if kind == "bar" else 0x30
    item_offs = [0x20, 0x38, 0x3C, 0x40, 0x44, 0x48] if kind == "bar" else [0x20]
    for idx in range(h6):
        base = hdr_end + idx * stride
        for rel in item_offs:
            v = struct.unpack_from(">I", raw, base + rel)[0]
            if v != 0:
                role = f"item{idx}_desc" if rel == 0x20 else f"item{idx}_trivia_{hex(rel)}"
                specs.append((base + rel, role))
    return pool_start, specs


def parse_shop_file(raw: bytes, inner_path: str) -> list[dict]:
    pool_start, specs = _shop_ptr_specs(raw, inner_path)
    out = []
    for p_off, role in specs:
        v = struct.unpack_from(">I", raw, p_off)[0]
        out.append({"ptr_off": p_off, "role": role, "en": _read_cstr(raw, v)})
    return out


def rebuild_shop_file(raw: bytes, inner_path: str, updates_by_ptr_off: dict) -> bytes:
    pool_start, specs = _shop_ptr_specs(raw, inner_path)
    return _rebuild_ptr_pool(raw, [o for o, _ in specs], pool_start, updates_by_ptr_off)


# ---------------------------------------------------------------------------
# WDR Common/Shop (arms_repair, sale0000..0002, present, send, throw, blacksmith)
# ---------------------------------------------------------------------------

def _common_shop_ptr_specs(raw: bytes, inner_path: str) -> tuple[int, list[tuple[int, str]]]:
    bn = os.path.basename(inner_path)
    if bn == "arms_repair.bin":
        first = struct.unpack_from(">I", raw, 0)[0]
        ptrs = list(range(0, first, 4))
        pool_start = first
    elif bn.startswith("sale"):
        first = struct.unpack_from(">I", raw, 4)[0]
        ptrs = list(range(4, first, 4))
        pool_start = first
    elif bn in ("present.bin", "send.bin", "throw.bin"):
        tbl_off = struct.unpack_from(">I", raw, 4)[0]
        ptrs = [o for o in range(12, tbl_off, 4) if struct.unpack_from(">I", raw, o)[0] != 0]
        pool_start = min(struct.unpack_from(">I", raw, o)[0] for o in ptrs)
    elif bn == "blacksmith.bin":
        hdr_end = struct.unpack_from(">I", raw, 0)[0]
        ptrs = [o for o in range(8, hdr_end, 4) if struct.unpack_from(">I", raw, o)[0] != 0]
        pool_start = min(struct.unpack_from(">I", raw, o)[0] for o in ptrs)
    else:
        raise ValueError(f"Unsupported common/shop file: {inner_path}")
    specs = [(o, "Kiryu" if idx % 2 == 0 else "Majima") for idx, o in enumerate(ptrs)]
    return pool_start, specs


def parse_common_shop_file(raw: bytes, inner_path: str) -> list[dict]:
    pool_start, specs = _common_shop_ptr_specs(raw, inner_path)
    out = []
    for p_off, role in specs:
        v = struct.unpack_from(">I", raw, p_off)[0]
        out.append({"ptr_off": p_off, "role": role, "en": _read_cstr(raw, v)})
    return out


def rebuild_common_shop_file(raw: bytes, inner_path: str, updates_by_ptr_off: dict) -> bytes:
    pool_start, specs = _common_shop_ptr_specs(raw, inner_path)
    return _rebuild_ptr_pool(raw, [o for o, _ in specs], pool_start, updates_by_ptr_off)


# ---------------------------------------------------------------------------
# WDR AI Popup (common/ai_popup.bin & common.par/ai_popup.bin)
# ---------------------------------------------------------------------------

def _ai_popup_ptr_specs(raw: bytes) -> tuple[int, list[tuple[int, str]]]:
    u0, u4 = struct.unpack_from(">II", raw, 0)
    top_ptrs = [struct.unpack_from(">I", raw, o)[0] for o in range(u4, 0x5C, 4)]
    specs = []
    min_v = len(raw)
    for slot_idx, tp in enumerate(top_ptrs):
        if tp == 0:
            continue
        n, p0, p1, p2 = struct.unpack_from(">IIII", raw, tp)
        for col_idx, cp in enumerate((p0, p1, p2)):
            for j in range(n):
                p_off = cp + j * 4
                v = struct.unpack_from(">I", raw, p_off)[0]
                if v != 0:
                    specs.append((p_off, f"slot{slot_idx}_c{col_idx}_{j}"))
                    if v < min_v:
                        min_v = v
    return min_v, specs


def parse_ai_popup(raw: bytes) -> list[dict]:
    pool_start, specs = _ai_popup_ptr_specs(raw)
    out = []
    for p_off, role in specs:
        v = struct.unpack_from(">I", raw, p_off)[0]
        out.append({"ptr_off": p_off, "role": role, "en": _read_cstr(raw, v)})
    return out


def rebuild_ai_popup(raw: bytes, updates_by_ptr_off: dict) -> bytes:
    pool_start, specs = _ai_popup_ptr_specs(raw)
    return _rebuild_ptr_pool(raw, [o for o, _ in specs], pool_start, updates_by_ptr_off)


# ---------------------------------------------------------------------------
# WDR Snitch (wdr.par/snitch.bin: 30 summary strings + 30 embedded .msg blobs)
# ---------------------------------------------------------------------------

def parse_snitch(raw: bytes) -> list[dict]:
    gcnt, goff = struct.unpack_from(">II", raw, 0)
    recs = []
    for g in range(gcnt):
        rcnt, roff = struct.unpack_from(">II", raw, goff + g * 8)
        for r in range(rcnt):
            eo = roff + r * 16
            uid, flags, p1, p2 = struct.unpack_from(">IIII", raw, eo)
            recs.append((g, r, eo, uid, flags, p1, p2))
    recs_sorted = sorted(recs, key=lambda x: x[5])
    out = []
    for idx, (g, r, eo, uid, flags, p1, p2) in enumerate(recs_sorted):
        nxt = recs_sorted[idx + 1][5] if idx + 1 < len(recs_sorted) else len(raw)
        s1 = _read_cstr(raw, p1)
        out.append({"sub_kind": "summary", "rec_idx": idx, "group": g, "row": r, "en": s1})
        m = parse_msg(raw[p2:nxt])
        for e in m["entries"]:
            out.append({
                "sub_kind": "msg",
                "rec_idx": idx,
                "group": g,
                "row": r,
                "seq": e["seq"],
                "str_off": e["str_off"],
                "speaker": e["speaker"] or "Snitch",
                "en": e["en"],
            })
    return out


def rebuild_snitch(raw: bytes, summary_updates: dict, msg_updates_by_rec: dict) -> bytes:
    """
    `summary_updates`: dict of `rec_idx -> new_summary_text`
    `msg_updates_by_rec`: dict of `rec_idx -> {str_off: new_text}`
    """
    gcnt, goff = struct.unpack_from(">II", raw, 0)
    recs = []
    for g in range(gcnt):
        rcnt, roff = struct.unpack_from(">II", raw, goff + g * 8)
        for r in range(rcnt):
            eo = roff + r * 16
            uid, flags, p1, p2 = struct.unpack_from(">IIII", raw, eo)
            recs.append((g, r, eo, uid, flags, p1, p2))
    recs_sorted = sorted(recs, key=lambda x: x[5])
    first_p1 = recs_sorted[0][5]
    hdr = bytearray(raw[:first_p1])
    body = bytearray()

    for idx, (g, r, eo, uid, flags, p1, p2) in enumerate(recs_sorted):
        nxt = recs_sorted[idx + 1][5] if idx + 1 < len(recs_sorted) else len(raw)
        orig_s1 = _read_cstr(raw, p1)
        new_s1 = summary_updates.get(idx, orig_s1)
        orig_msg = raw[p2:nxt]
        if idx in msg_updates_by_rec:
            new_msg = rebuild_msg(orig_msg, msg_updates_by_rec[idx])
        else:
            new_msg = orig_msg

        new_p1 = first_p1 + len(body)
        body.extend(new_s1.encode("utf-8") + b"\x00")
        new_p2 = first_p1 + len(body)
        body.extend(new_msg)
        struct.pack_into(">II", hdr, eo + 8, new_p1, new_p2)

    return bytes(hdr) + bytes(body)


# ---------------------------------------------------------------------------
# WDR PacFile (wdr.par/pac/*.bin embedded .msg blocks)
# ---------------------------------------------------------------------------

def parse_pac_msgs(raw: bytes) -> list[dict]:
    cnt, pad, off = struct.unpack_from(">HHI", raw, 0)
    out = []
    for i in range(cnt):
        ro = off + i * 16
        rid, o1, o2, s1, s2 = struct.unpack_from(">IIIHH", raw, ro)
        if s1 >= 16 and o1 + s1 <= len(raw):
            try:
                m = parse_msg(raw[o1 : o1 + s1])
            except Exception:
                continue
            for e in m["entries"]:
                out.append({
                    "rec_idx": i,
                    "rid": rid,
                    "seq": e["seq"],
                    "str_off": e["str_off"],
                    "speaker": e["speaker"] or "NPC",
                    "en": e["en"],
                })
    return out


def rebuild_pac_file(raw: bytes, msg_updates_by_rec: dict) -> bytes:
    """
    Rebuild a wdr.par/pac/*.bin file after patching selected embedded .msg blocks.
    `msg_updates_by_rec`: dict of `rec_idx -> {str_off: new_text}`.
    Maintains 4-byte alignment of every block and updates (o1, o2, s1, s2).
    """
    cnt, pad, off = struct.unpack_from(">HHI", raw, 0)
    recs = [list(struct.unpack_from(">IIIHH", raw, off + i * 16)) for i in range(cnt)]
    blocks = []
    for i, (rid, o1, o2, s1, s2) in enumerate(recs):
        if s1 > 0:
            blocks.append((o1, s1, i, 1))
        if s2 > 0:
            blocks.append((o2, s2, i, 2))
    blocks.sort()
    if not blocks:
        return raw

    first_off = blocks[0][0]
    hdr = bytearray(raw[:first_off])
    body = bytearray()

    for orig_o, orig_s, rec_i, which in blocks:
        # Pad body to 4-byte boundary (matching original alignment)
        rem = (first_off + len(body)) % 4
        if rem:
            body.extend(b"\x00" * (4 - rem))
        chunk = raw[orig_o : orig_o + orig_s]
        if which == 1 and rec_i in msg_updates_by_rec:
            chunk = rebuild_msg(chunk, msg_updates_by_rec[rec_i])
        if len(chunk) > 0xFFFF:
            raise ValueError(f"PAC block rec={rec_i} exceeds uint16 max size ({len(chunk)})")
        new_o = first_off + len(body)
        body.extend(chunk)
        if which == 1:
            recs[rec_i][1] = new_o
            recs[rec_i][3] = len(chunk)
        else:
            recs[rec_i][2] = new_o
            recs[rec_i][4] = len(chunk)

    # Preserve 4-byte aligned file tail if original was 4-byte aligned
    if len(raw) % 4 == 0:
        rem = (first_off + len(body)) % 4
        if rem:
            body.extend(b"\x00" * (4 - rem))

    for i, (rid, o1, o2, s1, s2) in enumerate(recs):
        struct.pack_into(">IIIHH", hdr, off + i * 16, rid, o1, o2, s1, s2)
    return bytes(hdr) + bytes(body)


# ---------------------------------------------------------------------------
# Boot Non-Table Formats: ePMB, Mail, StringTbl (bootpar/boot.par)
# ---------------------------------------------------------------------------

EPMB_STR_SLOT = 64  # 63 bytes max UTF-8 + NUL


def parse_epmb(raw: bytes) -> list[dict]:
    if len(raw) < 0x14 or raw[:4] != b"ePMB":
        raise ValueError("Invalid ePMB header")
    cnt = struct.unpack_from(">I", raw, 0x10)[0]
    out = []
    for i in range(cnt):
        base = 0x14 + i * 68
        s = raw[base + 4 : base + 68].split(b"\x00", 1)[0].decode("utf-8", "replace")
        out.append({"idx": i, "en": s, "max_bytes": EPMB_STR_SLOT - 1})
    return out


def patch_epmb(raw: bytes, updates_by_idx: dict) -> bytes:
    cnt = struct.unpack_from(">I", raw, 0x10)[0]
    buf = bytearray(raw)
    for idx, text in updates_by_idx.items():
        if idx < 0 or idx >= cnt:
            raise IndexError(f"ePMB index {idx} out of range ({cnt})")
        enc = text.encode("utf-8")
        if len(enc) > EPMB_STR_SLOT - 1:
            raise ValueError(f"ePMB[{idx}] exceeds {EPMB_STR_SLOT - 1} bytes ({len(enc)}): {text!r}")
        base = 0x14 + idx * 68 + 4
        buf[base : base + EPMB_STR_SLOT] = enc + b"\x00" * (EPMB_STR_SLOT - len(enc))
    return bytes(buf)


def _mail_ptr_specs(raw: bytes) -> tuple[int, list[int], list[dict]]:
    off0, rcnt, unk, pad = struct.unpack_from(">IIII", raw, 0)
    # Collect all record header pointers + sub-table message pointers
    all_ptr_locs = []
    msg_entries = []
    sub_start = off0 + rcnt * 0x44
    # First find pool_start = min valid pointer from sub-tables & record string fields
    cand_ptrs = []
    for i in range(rcnt):
        eo = off0 + i * 0x44
        vals = struct.unpack_from(">17I", raw, eo)
        sub_off, sub_cnt = vals[2], vals[3]
        for f_idx in (0, 1, 5, 7, 8, 9):
            if vals[f_idx] >= sub_start and vals[f_idx] < len(raw):
                all_ptr_locs.append(eo + f_idx * 4)
                cand_ptrs.append(vals[f_idx])
        if sub_off >= sub_start and sub_cnt > 0:
            for j in range(sub_cnt):
                po = sub_off + j * 4
                v = struct.unpack_from(">I", raw, po)[0]
                if v != 0:
                    all_ptr_locs.append(po)
                    cand_ptrs.append(v)
                    msg_entries.append({"rec_idx": i, "line_idx": j, "ptr_off": po, "en": _read_cstr(raw, v)})
    pool_start = min(cand_ptrs)
    # Also scan any remaining u32 in [off0 : pool_start] that points to a valid cstr start in pool
    pool_offs = set()
    cur = pool_start
    while cur < len(raw):
        pool_offs.add(cur)
        end = raw.find(b"\x00", cur)
        if end < 0:
            break
        cur = end + 1
    known = set(all_ptr_locs)
    for o in range(off0, pool_start, 4):
        if o in known:
            continue
        v = struct.unpack_from(">I", raw, o)[0]
        if v in pool_offs:
            all_ptr_locs.append(o)
            known.add(o)
    return pool_start, sorted(known), msg_entries


def parse_mail(raw: bytes) -> list[dict]:
    _, _, msg_entries = _mail_ptr_specs(raw)
    return msg_entries


def rebuild_mail(raw: bytes, updates_by_ptr_off: dict) -> bytes:
    pool_start, ptr_locs, _ = _mail_ptr_specs(raw)
    out = bytearray(_rebuild_ptr_pool(raw, ptr_locs, pool_start, updates_by_ptr_off))
    while len(out) % 4 != 0:
        out.append(0)
    return bytes(out)


def _string_tbl_ptr_specs(raw: bytes) -> tuple[int, list[int], list[dict]]:
    gcnt, goff = struct.unpack_from(">II", raw, 0)
    ptr_locs = []
    entries = []
    min_v = len(raw)
    for g in range(gcnt):
        c, o = struct.unpack_from(">II", raw, goff + g * 8)
        for j in range(c):
            po = o + j * 4
            v = struct.unpack_from(">I", raw, po)[0]
            if v != 0:
                ptr_locs.append(po)
                if v < min_v:
                    min_v = v
                entries.append({"group": g, "idx": j, "ptr_off": po, "en": _read_cstr(raw, v)})
    return min_v, ptr_locs, entries


def parse_string_tbl(raw: bytes) -> list[dict]:
    _, _, entries = _string_tbl_ptr_specs(raw)
    return entries


def rebuild_string_tbl(raw: bytes, updates_by_ptr_off: dict) -> bytes:
    pool_start, ptr_locs, _ = _string_tbl_ptr_specs(raw)
    return _rebuild_ptr_pool(raw, ptr_locs, pool_start, updates_by_ptr_off)


# ---------------------------------------------------------------------------
# Pocket Circuit Fixed-Buffer DBs (minigame/pokecir.par/db/pokecir_*.bin_c)
# ---------------------------------------------------------------------------

POKECIR_LAYOUTS = {
    "db/pokecir_chara_set.bin_c": (0x134, 0x71, 0xC0),
    "db/pokecir_competition.bin_c": (0x124, 0x62, 0xC0),
    "db/pokecir_course.bin_c": (0x144, 0x83, 0xC0),
    "db/pokecir_parts.bin_c": (0x1B0, 0xEC, 0xC0),
}


def parse_pokecir_fixed(raw: bytes, inner_path: str) -> list[dict]:
    rec_sz, desc_off, slot_sz = POKECIR_LAYOUTS[inner_path]
    cnt = struct.unpack_from(">I", raw, 0x10)[0]
    if 0x14 + cnt * rec_sz != len(raw):
        raise ValueError(f"Unexpected pokecir length for {inner_path}: {len(raw)}")
    out = []
    for i in range(cnt):
        base = 0x14 + i * rec_sz + desc_off
        s = raw[base : base + slot_sz].split(b"\x00", 1)[0].decode("utf-8", "replace")
        out.append({"idx": i, "en": s, "max_bytes": slot_sz - 1})
    return out


def patch_pokecir_fixed(raw: bytes, inner_path: str, updates_by_idx: dict) -> bytes:
    rec_sz, desc_off, slot_sz = POKECIR_LAYOUTS[inner_path]
    cnt = struct.unpack_from(">I", raw, 0x10)[0]
    buf = bytearray(raw)
    for idx, text in updates_by_idx.items():
        if idx < 0 or idx >= cnt:
            raise IndexError(f"Pokecir {inner_path}[{idx}] out of range ({cnt})")
        enc = text.encode("utf-8")
        if len(enc) > slot_sz - 1:
            raise ValueError(f"Pokecir {inner_path}[{idx}] exceeds {slot_sz - 1}B ({len(enc)}): {text!r}")
        base = 0x14 + idx * rec_sz + desc_off
        buf[base : base + slot_sz] = enc + b"\x00" * (slot_sz - len(enc))
    return bytes(buf)


# ---------------------------------------------------------------------------
# Dual-Key Translation Memory (Ready for Yakuza 0 Director's Cut)
# ---------------------------------------------------------------------------

def normalize_en(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("\r\n", "\n")).strip()


def export_translation_memory(cache_dir: str, out_tm_path: str) -> dict:
    """
    Merge all translated Dual-Key cache files in `cache_dir` into a single
    Director's-Cut-ready Translation Memory JSON indexed by:
      - exact_context: "(file_stem, speaker, en_norm)" -> tr
      - exact_en: "en_norm" -> tr
    """
    by_ctx = {}
    by_en = {}
    total_entries = 0
    for fp in sorted(glob.glob(os.path.join(cache_dir, "*.json"))):
        with open(fp, encoding="utf-8") as f:
            data = json.load(f)
        for cid, rec in data.items():
            if not isinstance(rec, dict) or not rec.get("tr"):
                continue
            en_norm = normalize_en(rec.get("en", ""))
            tr = rec["tr"]
            if not en_norm:
                continue
            total_entries += 1
            ctx_key = f"{rec.get('file_stem', '')}|{rec.get('speaker', '')}|{en_norm}"
            by_ctx[ctx_key] = tr
            if en_norm not in by_en:
                by_en[en_norm] = tr

    tm = {
        "schema": "yakuza0_dual_key_tm_v1",
        "total_cached_entries": total_entries,
        "unique_context_keys": len(by_ctx),
        "unique_en_keys": len(by_en),
        "by_context": by_ctx,
        "by_en": by_en,
    }
    os.makedirs(os.path.dirname(out_tm_path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".y0_tm_", dir=os.path.dirname(out_tm_path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(tm, f, ensure_ascii=False, indent=2)
        os.replace(tmp, out_tm_path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return {
        "total_cached_entries": total_entries,
        "unique_context_keys": len(by_ctx),
        "unique_en_keys": len(by_en),
        "path": out_tm_path,
    }


# ---------------------------------------------------------------------------
# Atomic File Write & Backup Helpers
# ---------------------------------------------------------------------------

def ensure_backup(target_path: str) -> str:
    bak_path = target_path + ".orig.bak"
    if not os.path.exists(bak_path):
        shutil.copy2(target_path, bak_path)
    return bak_path


def atomic_write_bytes(target_path: str, data: bytes) -> None:
    d = os.path.dirname(target_path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".y0_par_", dir=d)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        try:
            os.chmod(tmp, 0o644)
        except OSError:
            pass
        os.replace(tmp, target_path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


# ---------------------------------------------------------------------------
# Deploy & Forensic Verification
# ---------------------------------------------------------------------------

def load_all_caches(cache_path: str) -> dict:
    """Load caches from a directory of *.json files, a single .json file, or a .json.gz delta file."""
    merged = {}
    if os.path.isfile(cache_path):
        if cache_path.endswith(".gz"):
            with gzip.open(cache_path, "rt", encoding="utf-8") as f:
                data = json.load(f)
        else:
            with open(cache_path, encoding="utf-8") as f:
                data = json.load(f)
        for cid, rec in data.items():
            if isinstance(rec, dict) and isinstance(rec.get("tr"), str):
                merged[cid] = rec
        return merged

    for fp in sorted(glob.glob(os.path.join(cache_path, "*.json"))):
        with open(fp, encoding="utf-8") as f:
            data = json.load(f)
        for cid, rec in data.items():
            if isinstance(rec, dict) and isinstance(rec.get("tr"), str):
                merged[cid] = rec
    return merged


DELTA_KEEP_KEYS = (
    "kind", "par_rel", "inner_path", "sub_par", "seq", "str_off",
    "ptr_off", "rec_idx", "sub_kind", "col", "row", "idx", "en", "tr",
)


def export_delta_patch(cache_dir: str, out_gz: str) -> dict:
    """Export a compact gzipped delta JSON containing ONLY changed entries (tr != en) for distribution."""
    merged = load_all_caches(cache_dir)
    delta = {}
    for cid, rec in merged.items():
        if rec.get("tr") == rec.get("en"):
            continue
        delta[cid] = {k: rec[k] for k in DELTA_KEEP_KEYS if k in rec}
    os.makedirs(os.path.dirname(os.path.abspath(out_gz)), exist_ok=True)
    with gzip.open(out_gz, "wt", encoding="utf-8", compresslevel=9) as f:
        json.dump(delta, f, ensure_ascii=False, separators=(",", ":"))
    return {
        "total_changed_entries": len(delta),
        "out_path": out_gz,
        "bytes": os.path.getsize(out_gz),
    }


def uninstall_mod(game_data_dir: str, remove_backups: bool = True, progress: bool = False) -> dict:
    """Restore every *.orig.bak vanilla backup under game_data_dir back to its original path."""
    baks = sorted(glob.glob(os.path.join(game_data_dir, "**", "*.orig.bak"), recursive=True))
    restored = 0
    for i, bak in enumerate(baks, 1):
        target = bak[:-len(".orig.bak")]
        shutil.copy2(bak, target)
        if os.path.getsize(bak) != os.path.getsize(target):
            raise IOError(f"Size mismatch after restoring {target}")
        if remove_backups:
            os.unlink(bak)
        restored += 1
        if progress and (i % 25 == 0 or i == len(baks)):
            print(f"  [Uninstall] Restored {i}/{len(baks)} vanilla files...", flush=True)
    return {"restored_files": restored, "backups_removed": remove_backups}


def deploy_from_caches(game_data_dir: str, cache_dir: str, dry_run: bool = False, only_kinds: set | None = None, progress: bool = False) -> dict:
    """
    Group cached Dual-Key entries by target archive & apply surgical PARC updates
    using `.orig.bak` as immutable vanilla source.
    """
    if progress:
        print("[1/6] Memuat data translasi Bahasa Indonesia...", flush=True)
    cache = load_all_caches(cache_dir)
    by_kind = defaultdict(list)
    for cid, rec in cache.items():
        if rec.get("tr") == rec.get("en"):
            continue
        if only_kinds and rec["kind"] not in only_kinds:
            continue
        by_kind[rec["kind"]].append((cid, rec))

    report = {"archives_updated": {}, "dry_run": dry_run}

    # 1. auth_cmn (auth_w64_e/<par> -> cmn.par -> cmn.bin)
    auth_groups = defaultdict(dict)
    for cid, rec in by_kind["auth_cmn"]:
        auth_groups[rec["par_rel"]][rec["seq"]] = rec["tr"]
    if progress and auth_groups:
        print(f"[2/6] Memasang subtitle cutscene ({len(auth_groups)} file auth_w64_e)...", flush=True)
    for par_rel, seq_map in sorted(auth_groups.items()):
        target = os.path.join(game_data_dir, par_rel)
        bak = target + ".orig.bak" if os.path.exists(target + ".orig.bak") else (target if dry_run else ensure_backup(target))
        orig_outer = open(bak, "rb").read()
        outer_parc = parse_parc(orig_outer)
        orig_cmn_par = parc_get_file(outer_parc, "cmn.par")
        inner_parc = parse_parc(orig_cmn_par)
        orig_cmn_bin = parc_get_file(inner_parc, "cmn.bin")
        new_cmn_bin = patch_cmn_bin(orig_cmn_bin, seq_map)
        new_cmn_par = repack_parc(orig_cmn_par, {"cmn.bin": new_cmn_bin})
        new_outer = repack_parc(orig_outer, {"cmn.par": new_cmn_par})
        if not dry_run:
            atomic_write_bytes(target, new_outer)
        report["archives_updated"][par_rel] = {"kind": "auth_cmn", "entries_patched": len(seq_map), "bytes": len(new_outer)}

    # 1b. hact_cmn (hact.par -> <sub_par> -> cmn.par -> cmn.bin)
    hact_groups = defaultdict(dict)
    for cid, rec in by_kind["hact_cmn"]:
        hact_groups[rec["sub_par"]][rec["seq"]] = rec["tr"]
    if hact_groups:
        if progress:
            print(f"[3/6] Memasang Heat Actions (hact.par, {len(hact_groups)} aksi)...", flush=True)
        par_rel = "hact.par"
        target = os.path.join(game_data_dir, par_rel)
        bak = target + ".orig.bak" if os.path.exists(target + ".orig.bak") else (target if dry_run else ensure_backup(target))
        orig_hact = open(bak, "rb").read()
        hact_parc = parse_parc(orig_hact)
        sub_overrides = {}
        total_hact_lines = 0
        for sub_par, seq_map in sorted(hact_groups.items()):
            orig_sub = parc_get_file(hact_parc, sub_par)
            sub_parc = parse_parc(orig_sub)
            orig_cmn_par = parc_get_file(sub_parc, "cmn.par")
            inner_parc = parse_parc(orig_cmn_par)
            orig_cmn_bin = parc_get_file(inner_parc, "cmn.bin")
            new_cmn_bin = patch_cmn_bin(orig_cmn_bin, seq_map)
            new_cmn_par = repack_parc(orig_cmn_par, {"cmn.bin": new_cmn_bin})
            sub_overrides[sub_par] = repack_parc(orig_sub, {"cmn.par": new_cmn_par})
            total_hact_lines += len(seq_map)
        new_hact = repack_parc(orig_hact, sub_overrides)
        if not dry_run:
            atomic_write_bytes(target, new_hact)
        report["archives_updated"][par_rel] = {
            "kind": "hact_cmn",
            "hacts_patched": len(sub_overrides),
            "entries_patched": total_hact_lines,
            "bytes": len(new_hact),
        }

    # 1c. sound_mfp (soundpar/sound.par -> *.mfp)
    mfp_groups = {}
    for cid, rec in by_kind["sound_mfp"]:
        mfp_groups[rec["inner_path"]] = rec["tr"]
    if mfp_groups:
        if progress:
            print(f"[4/6] Memasang subtitle suara & pertarungan (soundpar/sound.par, {len(mfp_groups)} file)...", flush=True)
        par_rel = "soundpar/sound.par"
        target = os.path.join(game_data_dir, par_rel)
        bak = target + ".orig.bak" if os.path.exists(target + ".orig.bak") else (target if dry_run else ensure_backup(target))
        orig_sp = open(bak, "rb").read()
        sp_parc = parse_parc(orig_sp)
        overrides = {}
        for inner_path, new_text in sorted(mfp_groups.items()):
            orig_mfp = parc_get_file(sp_parc, inner_path)
            overrides[inner_path] = patch_mfpb(orig_mfp, new_text)
        new_sp = repack_parc(orig_sp, overrides)
        if not dry_run:
            atomic_write_bytes(target, new_sp)
        report["archives_updated"][par_rel] = {
            "kind": "sound_mfp",
            "files_patched": len(overrides),
            "entries_patched": len(overrides),
            "bytes": len(new_sp),
        }

    # 2. WDR archives (wdr_par_c/wdr.par & wdr_par_c/common.par) — unified multi-kind patcher
    # Group all wdr_* kinds by target par_rel so they never overwrite each other!
    WDR_KINDS = ("wdr_msg", "wdr_pac", "wdr_shop", "wdr_common_shop", "wdr_ai_popup", "wdr_snitch")
    wdr_by_par = defaultdict(lambda: defaultdict(list))
    for k in WDR_KINDS:
        for cid, rec in by_kind[k]:
            wdr_by_par[rec["par_rel"]][k].append((cid, rec))

    if progress and wdr_by_par:
        print(f"[5/6] Memasang dialog cerita, substory, toko & bisnis (wdr.par + common.par)...", flush=True)
    for par_rel, kmap in sorted(wdr_by_par.items()):
        target = os.path.join(game_data_dir, par_rel)
        bak = target + ".orig.bak" if os.path.exists(target + ".orig.bak") else (target if dry_run else ensure_backup(target))
        orig_par = open(bak, "rb").read()
        parc = parse_parc(orig_par)
        overrides = {}
        total_lines = 0

        # 2a. wdr_msg
        msg_groups = defaultdict(dict)
        for cid, rec in kmap["wdr_msg"]:
            msg_groups[rec["inner_path"]][rec["str_off"]] = rec["tr"]
        for inner_path, off_map in sorted(msg_groups.items()):
            orig_msg = parc_get_file(parc, inner_path)
            overrides[inner_path] = rebuild_msg(orig_msg, off_map)
            total_lines += len(off_map)

        # 2b. wdr_pac
        pac_groups = defaultdict(lambda: defaultdict(dict))
        for cid, rec in kmap["wdr_pac"]:
            pac_groups[rec["inner_path"]][rec["rec_idx"]][rec["str_off"]] = rec["tr"]
        for inner_path, rec_map in sorted(pac_groups.items()):
            orig_pac = parc_get_file(parc, inner_path)
            overrides[inner_path] = rebuild_pac_file(orig_pac, rec_map)
            total_lines += sum(len(m) for m in rec_map.values())

        # 2c. wdr_shop
        shop_groups = defaultdict(dict)
        for cid, rec in kmap["wdr_shop"]:
            shop_groups[rec["inner_path"]][rec["ptr_off"]] = rec["tr"]
        for inner_path, ptr_map in sorted(shop_groups.items()):
            orig_shop = parc_get_file(parc, inner_path)
            overrides[inner_path] = rebuild_shop_file(orig_shop, inner_path, ptr_map)
            total_lines += len(ptr_map)

        # 2d. wdr_common_shop
        cshop_groups = defaultdict(dict)
        for cid, rec in kmap["wdr_common_shop"]:
            cshop_groups[rec["inner_path"]][rec["ptr_off"]] = rec["tr"]
        for inner_path, ptr_map in sorted(cshop_groups.items()):
            orig_cs = parc_get_file(parc, inner_path)
            overrides[inner_path] = rebuild_common_shop_file(orig_cs, inner_path, ptr_map)
            total_lines += len(ptr_map)

        # 2e. wdr_ai_popup
        ai_groups = defaultdict(dict)
        for cid, rec in kmap["wdr_ai_popup"]:
            ai_groups[rec["inner_path"]][rec["ptr_off"]] = rec["tr"]
        for inner_path, ptr_map in sorted(ai_groups.items()):
            orig_ai = parc_get_file(parc, inner_path)
            overrides[inner_path] = rebuild_ai_popup(orig_ai, ptr_map)
            total_lines += len(ptr_map)

        # 2f. wdr_snitch
        if kmap["wdr_snitch"]:
            sn_sum = {}
            sn_msg = defaultdict(dict)
            sn_path = kmap["wdr_snitch"][0][1]["inner_path"]
            for cid, rec in kmap["wdr_snitch"]:
                if rec["sub_kind"] == "summary":
                    sn_sum[rec["rec_idx"]] = rec["tr"]
                else:
                    sn_msg[rec["rec_idx"]][rec["str_off"]] = rec["tr"]
            orig_sn = parc_get_file(parc, sn_path)
            overrides[sn_path] = rebuild_snitch(orig_sn, sn_sum, sn_msg)
            total_lines += len(sn_sum) + sum(len(m) for m in sn_msg.values())

        new_par = repack_parc(orig_par, overrides)
        if not dry_run:
            atomic_write_bytes(target, new_par)
        report["archives_updated"][par_rel] = {
            "kind": "+".join(sorted(k for k, v in kmap.items() if v)),
            "files_patched": len(overrides),
            "entries_patched": total_lines,
            "bytes": len(new_par),
        }

    # 3. Boot / Stay / Pause archives (table_20070319 + boot_epmb + boot_mail + boot_string_tbl)
    # Unified per par_rel so boot.par patches all 4 kinds together in one repack!
    TBL_BOOT_KINDS = ("table_20070319", "boot_epmb", "boot_mail", "boot_string_tbl")
    tb_by_par = defaultdict(lambda: defaultdict(list))
    for k in TBL_BOOT_KINDS:
        for cid, rec in by_kind[k]:
            tb_by_par[rec["par_rel"]][k].append((cid, rec))

    if progress and (tb_by_par or by_kind["pokecir_fixed"] or by_kind["loose_table_20070319"]):
        print(f"[6/6] Memasang tabel boot, stay, pause & minigame...", flush=True)
    for par_rel, kmap in sorted(tb_by_par.items()):
        target = os.path.join(game_data_dir, par_rel)
        bak = target + ".orig.bak" if os.path.exists(target + ".orig.bak") else (target if dry_run else ensure_backup(target))
        orig_par = open(bak, "rb").read()
        parc = parse_parc(orig_par)
        overrides = {}
        total_cells = 0

        # 3a. table_20070319
        inner_tbl = defaultdict(dict)
        for cid, rec in kmap["table_20070319"]:
            inner_tbl[rec["inner_path"]][(rec["col"], rec["row"])] = rec["tr"]
        for inner_path, cell_map in sorted(inner_tbl.items()):
            orig_tbl = parc_get_file(parc, inner_path)
            overrides[inner_path] = rebuild_table_20070319(orig_tbl, cell_map)
            total_cells += len(cell_map)

        # 3b. boot_epmb
        if kmap["boot_epmb"]:
            ep_path = kmap["boot_epmb"][0][1]["inner_path"]
            ep_map = {rec["idx"]: rec["tr"] for _, rec in kmap["boot_epmb"]}
            overrides[ep_path] = patch_epmb(parc_get_file(parc, ep_path), ep_map)
            total_cells += len(ep_map)

        # 3c. boot_mail
        if kmap["boot_mail"]:
            ml_path = kmap["boot_mail"][0][1]["inner_path"]
            ml_map = {rec["ptr_off"]: rec["tr"] for _, rec in kmap["boot_mail"]}
            overrides[ml_path] = rebuild_mail(parc_get_file(parc, ml_path), ml_map)
            total_cells += len(ml_map)

        # 3d. boot_string_tbl
        if kmap["boot_string_tbl"]:
            st_path = kmap["boot_string_tbl"][0][1]["inner_path"]
            st_map = {rec["ptr_off"]: rec["tr"] for _, rec in kmap["boot_string_tbl"]}
            overrides[st_path] = rebuild_string_tbl(parc_get_file(parc, st_path), st_map)
            total_cells += len(st_map)

        new_par = repack_parc(orig_par, overrides)
        if not dry_run:
            atomic_write_bytes(target, new_par)
        report["archives_updated"][par_rel] = {
            "kind": "+".join(sorted(k for k, v in kmap.items() if v)),
            "files_patched": len(overrides),
            "entries_patched": total_cells,
            "bytes": len(new_par),
        }

    # 4. pokecir_fixed (minigame/pokecir.par -> db/pokecir_*.bin_c)
    pk_groups = defaultdict(dict)
    for cid, rec in by_kind["pokecir_fixed"]:
        pk_groups[rec["inner_path"]][rec["idx"]] = rec["tr"]
    if pk_groups:
        par_rel = "minigame/pokecir.par"
        target = os.path.join(game_data_dir, par_rel)
        bak = target + ".orig.bak" if os.path.exists(target + ".orig.bak") else (target if dry_run else ensure_backup(target))
        orig_par = open(bak, "rb").read()
        parc = parse_parc(orig_par)
        overrides = {}
        total_pk = 0
        for inner_path, idx_map in sorted(pk_groups.items()):
            overrides[inner_path] = patch_pokecir_fixed(parc_get_file(parc, inner_path), inner_path, idx_map)
            total_pk += len(idx_map)
        new_par = repack_parc(orig_par, overrides)
        if not dry_run:
            atomic_write_bytes(target, new_par)
        report["archives_updated"][par_rel] = {
            "kind": "pokecir_fixed",
            "files_patched": len(overrides),
            "entries_patched": total_pk,
            "bytes": len(new_par),
        }

    # 5. loose_table_20070319 (loose minigame/**/*.bin_c files directly under media/data)
    loose_by_file = defaultdict(dict)
    for cid, rec in by_kind["loose_table_20070319"]:
        loose_by_file[rec["par_rel"]][(rec["col"], rec["row"])] = rec["tr"]
    for file_rel, cell_map in sorted(loose_by_file.items()):
        target = os.path.join(game_data_dir, file_rel)
        bak = target + ".orig.bak" if os.path.exists(target + ".orig.bak") else (target if dry_run else ensure_backup(target))
        orig_raw = open(bak, "rb").read()
        new_raw = rebuild_table_20070319(orig_raw, cell_map)
        if not dry_run:
            atomic_write_bytes(target, new_raw)
        report["archives_updated"][file_rel] = {
            "kind": "loose_table_20070319",
            "entries_patched": len(cell_map),
            "bytes": len(new_raw),
        }

    return report


def verify_forensic(game_data_dir: str, cache_dir: str, only_kinds: set | None = None) -> dict:
    """
    Decode active .par containers on disk vs .orig.bak directly and verify:
      - Every expected patched string matches cache bit-for-bit on disk
      - Zero untouched internal files changed
      - Total changed strings counted directly from disk
    """
    cache = load_all_caches(cache_dir)
    by_par = defaultdict(list)
    for cid, rec in cache.items():
        if only_kinds and rec["kind"] not in only_kinds:
            continue
        by_par[rec["par_rel"]].append((cid, rec))

    summary = {"passed": True, "archives": {}, "total_changed_on_disk": 0, "samples": []}

    for par_rel, items in sorted(by_par.items()):
        active_path = os.path.join(game_data_dir, par_rel)
        bak_path = active_path + ".orig.bak"
        if not os.path.exists(bak_path):
            if all(rec["tr"] == rec["en"] for _, rec in items):
                summary["archives"][par_rel] = {
                    "kind": items[0][1]["kind"],
                    "changed_on_disk": 0,
                    "mismatches": 0,
                    "untouched_file_drift": 0,
                    "untouched_all_identical": True,
                }
                continue
            summary["passed"] = False
            summary["archives"][par_rel] = {"error": "Missing .orig.bak"}
            continue

        # Handle loose_table_20070319 directly (not a PARC archive)
        if items[0][1]["kind"] == "loose_table_20070319":
            act_tbl = parse_table_20070319(open(active_path, "rb").read())
            bak_tbl = parse_table_20070319(open(bak_path, "rb").read())
            act_cols = {p["name"]: p["values"] for p in act_tbl["params"]}
            bak_cols = {p["name"]: p["values"] for p in bak_tbl["params"]}
            changed, mismatches = 0, 0
            for cid, rec in items:
                av = act_cols[rec["col"]][rec["row"]]
                bv = bak_cols[rec["col"]][rec["row"]]
                if av != rec["tr"]:
                    mismatches += 1
                if av != bv:
                    changed += 1
            if mismatches > 0:
                summary["passed"] = False
            summary["total_changed_on_disk"] += changed
            summary["archives"][par_rel] = {
                "kind": "loose_table_20070319",
                "changed_on_disk": changed,
                "mismatches": mismatches,
                "untouched_file_drift": 0,
            }
            continue

        act_parc = parse_parc(open(active_path, "rb").read())
        bak_parc = parse_parc(open(bak_path, "rb").read())
        assert len(act_parc["files"]) == len(bak_parc["files"]), f"File count mismatch in {par_rel}"

        kind = items[0][1]["kind"]
        touched_paths = set()
        changed = 0
        mismatches = 0

        if kind == "auth_cmn":
            touched_paths.add("cmn.par")
            act_inner = parse_parc(parc_get_file(act_parc, "cmn.par"))
            bak_inner = parse_parc(parc_get_file(bak_parc, "cmn.par"))
            act_subs = {e["seq"]: e["en"] for e in parse_cmn_bin(parc_get_file(act_inner, "cmn.bin"))}
            bak_subs = {e["seq"]: e["en"] for e in parse_cmn_bin(parc_get_file(bak_inner, "cmn.bin"))}
            for cid, rec in items:
                s = rec["seq"]
                if act_subs.get(s) != rec["tr"]:
                    mismatches += 1
                if act_subs.get(s) != bak_subs.get(s):
                    changed += 1
                    if len(summary["samples"]) < 8 and changed <= 2:
                        summary["samples"].append({"par": par_rel, "orig": bak_subs.get(s), "active": act_subs.get(s)})
            # Check untouched files inside cmn.par
            inner_drift = 0
            for af, bf in zip(act_inner["files"], bak_inner["files"]):
                if af["path"] != "cmn.bin":
                    if parc_get_raw_slice(act_inner, af) != parc_get_raw_slice(bak_inner, bf):
                        inner_drift += 1
            if inner_drift:
                summary["passed"] = False

        elif kind == "hact_cmn":
            by_sub = defaultdict(list)
            for cid, rec in items:
                by_sub[rec["sub_par"]].append(rec)
                touched_paths.add(rec["sub_par"])
            for sp, recs in by_sub.items():
                act_sub = parse_parc(parc_get_file(act_parc, sp))
                bak_sub = parse_parc(parc_get_file(bak_parc, sp))
                act_inner = parse_parc(parc_get_file(act_sub, "cmn.par"))
                bak_inner = parse_parc(parc_get_file(bak_sub, "cmn.par"))
                act_subs = {e["seq"]: e["en"] for e in parse_cmn_bin(parc_get_file(act_inner, "cmn.bin"))}
                bak_subs = {e["seq"]: e["en"] for e in parse_cmn_bin(parc_get_file(bak_inner, "cmn.bin"))}
                for rec in recs:
                    s = rec["seq"]
                    if act_subs.get(s) != rec["tr"]:
                        mismatches += 1
                    if act_subs.get(s) != bak_subs.get(s):
                        changed += 1
                        if len(summary["samples"]) < 14 and changed <= 2:
                            summary["samples"].append({"par": f"hact.par:{sp}", "orig": bak_subs.get(s), "active": act_subs.get(s)})

        elif kind == "sound_mfp":
            for cid, rec in items:
                ip = rec["inner_path"]
                touched_paths.add(ip)
                act_info = parse_mfpb(parc_get_file(act_parc, ip))
                bak_info = parse_mfpb(parc_get_file(bak_parc, ip))
                av = act_info["en"] if act_info else None
                bv = bak_info["en"] if bak_info else None
                if av != rec["tr"]:
                    mismatches += 1
                if av != bv:
                    changed += 1
                    if len(summary["samples"]) < 16 and changed <= 3:
                        summary["samples"].append({"par": f"soundpar/sound.par:{ip}", "orig": bv, "active": av})

        elif kind in ("wdr_msg", "wdr_pac", "wdr_shop", "wdr_common_shop", "wdr_ai_popup", "wdr_snitch"):
            # Group items in this archive by kind so multi-kind archives (wdr.par / common.par) verify cleanly together
            k_items = defaultdict(list)
            for cid, rec in items:
                k_items[rec["kind"]].append(rec)
            kind = "+".join(sorted(k_items.keys()))

            # wdr_msg
            by_file = defaultdict(list)
            for rec in k_items["wdr_msg"]:
                by_file[rec["inner_path"]].append(rec)
                touched_paths.add(rec["inner_path"])
            for ip, recs in by_file.items():
                act_entries = parse_msg(parc_get_file(act_parc, ip))["entries"]
                bak_entries = parse_msg(parc_get_file(bak_parc, ip))["entries"]
                assert len(act_entries) == len(bak_entries), f"MSG entry count mismatch in {ip}"
                act_by_seq = {e["seq"]: e["en"] for e in act_entries}
                bak_by_seq = {e["seq"]: e["en"] for e in bak_entries}
                for rec in recs:
                    q = rec["seq"]
                    if act_by_seq.get(q) != rec["tr"]:
                        mismatches += 1
                    if act_by_seq.get(q) != bak_by_seq.get(q):
                        changed += 1
                        if len(summary["samples"]) < 10 and changed <= 3:
                            summary["samples"].append({"par": f"{par_rel}:{ip}", "orig": bak_by_seq.get(q), "active": act_by_seq.get(q)})

            # wdr_pac
            by_pac = defaultdict(list)
            for rec in k_items["wdr_pac"]:
                by_pac[rec["inner_path"]].append(rec)
                touched_paths.add(rec["inner_path"])
            for ip, recs in by_pac.items():
                act_p = {(e["rec_idx"], e["seq"]): e["en"] for e in parse_pac_msgs(parc_get_file(act_parc, ip))}
                bak_p = {(e["rec_idx"], e["seq"]): e["en"] for e in parse_pac_msgs(parc_get_file(bak_parc, ip))}
                for rec in recs:
                    key = (rec["rec_idx"], rec["seq"])
                    if act_p.get(key) != rec["tr"]:
                        mismatches += 1
                    if act_p.get(key) != bak_p.get(key):
                        changed += 1

            # wdr_shop
            by_shop = defaultdict(list)
            for rec in k_items["wdr_shop"]:
                by_shop[rec["inner_path"]].append(rec)
                touched_paths.add(rec["inner_path"])
            for ip, recs in by_shop.items():
                act_s = {e["ptr_off"]: e["en"] for e in parse_shop_file(parc_get_file(act_parc, ip), ip)}
                bak_s = {e["ptr_off"]: e["en"] for e in parse_shop_file(parc_get_file(bak_parc, ip), ip)}
                for rec in recs:
                    po = rec["ptr_off"]
                    if act_s.get(po) != rec["tr"]:
                        mismatches += 1
                    if act_s.get(po) != bak_s.get(po):
                        changed += 1

            # wdr_common_shop
            by_cs = defaultdict(list)
            for rec in k_items["wdr_common_shop"]:
                by_cs[rec["inner_path"]].append(rec)
                touched_paths.add(rec["inner_path"])
            for ip, recs in by_cs.items():
                act_s = {e["ptr_off"]: e["en"] for e in parse_common_shop_file(parc_get_file(act_parc, ip), ip)}
                bak_s = {e["ptr_off"]: e["en"] for e in parse_common_shop_file(parc_get_file(bak_parc, ip), ip)}
                for rec in recs:
                    po = rec["ptr_off"]
                    if act_s.get(po) != rec["tr"]:
                        mismatches += 1
                    if act_s.get(po) != bak_s.get(po):
                        changed += 1

            # wdr_ai_popup
            by_ai = defaultdict(list)
            for rec in k_items["wdr_ai_popup"]:
                by_ai[rec["inner_path"]].append(rec)
                touched_paths.add(rec["inner_path"])
            for ip, recs in by_ai.items():
                act_s = {e["ptr_off"]: e["en"] for e in parse_ai_popup(parc_get_file(act_parc, ip))}
                bak_s = {e["ptr_off"]: e["en"] for e in parse_ai_popup(parc_get_file(bak_parc, ip))}
                for rec in recs:
                    po = rec["ptr_off"]
                    if act_s.get(po) != rec["tr"]:
                        mismatches += 1
                    if act_s.get(po) != bak_s.get(po):
                        changed += 1

            # wdr_snitch
            if k_items["wdr_snitch"]:
                ip = k_items["wdr_snitch"][0]["inner_path"]
                touched_paths.add(ip)
                act_sn = parse_snitch(parc_get_file(act_parc, ip))
                bak_sn = parse_snitch(parc_get_file(bak_parc, ip))
                act_map = {(e["sub_kind"], e["rec_idx"], e.get("seq", -1)): e["en"] for e in act_sn}
                bak_map = {(e["sub_kind"], e["rec_idx"], e.get("seq", -1)): e["en"] for e in bak_sn}
                for rec in k_items["wdr_snitch"]:
                    key = (rec["sub_kind"], rec["rec_idx"], rec.get("seq", -1))
                    if act_map.get(key) != rec["tr"]:
                        mismatches += 1
                    if act_map.get(key) != bak_map.get(key):
                        changed += 1

        elif kind in ("table_20070319", "boot_epmb", "boot_mail", "boot_string_tbl"):
            k_items = defaultdict(list)
            for cid, rec in items:
                k_items[rec["kind"]].append(rec)
            kind = "+".join(sorted(k_items.keys()))

            # table_20070319
            by_file = defaultdict(list)
            for rec in k_items["table_20070319"]:
                by_file[rec["inner_path"]].append(rec)
                touched_paths.add(rec["inner_path"])
            for ip, recs in by_file.items():
                act_tbl = parse_table_20070319(parc_get_file(act_parc, ip))
                bak_tbl = parse_table_20070319(parc_get_file(bak_parc, ip))
                act_cols = {p["name"]: p["values"] for p in act_tbl["params"]}
                bak_cols = {p["name"]: p["values"] for p in bak_tbl["params"]}
                for rec in recs:
                    av = act_cols[rec["col"]][rec["row"]]
                    bv = bak_cols[rec["col"]][rec["row"]]
                    if av != rec["tr"]:
                        mismatches += 1
                    if av != bv:
                        changed += 1
                        if len(summary["samples"]) < 12 and changed <= 2:
                            summary["samples"].append({"par": f"{par_rel}:{ip}[{rec['col']}#{rec['row']}]", "orig": bv[:90], "active": av[:90]})

            # boot_epmb
            if k_items["boot_epmb"]:
                ip = k_items["boot_epmb"][0]["inner_path"]
                touched_paths.add(ip)
                act_ep = {e["idx"]: e["en"] for e in parse_epmb(parc_get_file(act_parc, ip))}
                bak_ep = {e["idx"]: e["en"] for e in parse_epmb(parc_get_file(bak_parc, ip))}
                for rec in k_items["boot_epmb"]:
                    i = rec["idx"]
                    if act_ep.get(i) != rec["tr"]:
                        mismatches += 1
                    if act_ep.get(i) != bak_ep.get(i):
                        changed += 1

            # boot_mail
            if k_items["boot_mail"]:
                ip = k_items["boot_mail"][0]["inner_path"]
                touched_paths.add(ip)
                act_ml = {e["ptr_off"]: e["en"] for e in parse_mail(parc_get_file(act_parc, ip))}
                bak_ml = {e["ptr_off"]: e["en"] for e in parse_mail(parc_get_file(bak_parc, ip))}
                for rec in k_items["boot_mail"]:
                    po = rec["ptr_off"]
                    if act_ml.get(po) != rec["tr"]:
                        mismatches += 1
                    if act_ml.get(po) != bak_ml.get(po):
                        changed += 1

            # boot_string_tbl
            if k_items["boot_string_tbl"]:
                ip = k_items["boot_string_tbl"][0]["inner_path"]
                touched_paths.add(ip)
                act_st = {e["ptr_off"]: e["en"] for e in parse_string_tbl(parc_get_file(act_parc, ip))}
                bak_st = {e["ptr_off"]: e["en"] for e in parse_string_tbl(parc_get_file(bak_parc, ip))}
                for rec in k_items["boot_string_tbl"]:
                    po = rec["ptr_off"]
                    if act_st.get(po) != rec["tr"]:
                        mismatches += 1
                    if act_st.get(po) != bak_st.get(po):
                        changed += 1

        elif kind == "pokecir_fixed":
            by_file = defaultdict(list)
            for cid, rec in items:
                by_file[rec["inner_path"]].append(rec)
                touched_paths.add(rec["inner_path"])
            for ip, recs in by_file.items():
                act_pk = {e["idx"]: e["en"] for e in parse_pokecir_fixed(parc_get_file(act_parc, ip), ip)}
                bak_pk = {e["idx"]: e["en"] for e in parse_pokecir_fixed(parc_get_file(bak_parc, ip), ip)}
                for rec in recs:
                    i = rec["idx"]
                    if act_pk.get(i) != rec["tr"]:
                        mismatches += 1
                    if act_pk.get(i) != bak_pk.get(i):
                        changed += 1

        # Verify untouched files in outer PARC are 100% byte-identical
        untouched_drift = 0
        for af, bf in zip(act_parc["files"], bak_parc["files"]):
            if af["path"] not in touched_paths:
                if parc_get_raw_slice(act_parc, af) != parc_get_raw_slice(bak_parc, bf):
                    untouched_drift += 1

        if mismatches > 0 or untouched_drift > 0:
            summary["passed"] = False
        summary["total_changed_on_disk"] += changed
        summary["archives"][par_rel] = {
            "kind": kind,
            "changed_on_disk": changed,
            "mismatches": mismatches,
            "untouched_file_drift": untouched_drift,
        }
    return summary


# ---------------------------------------------------------------------------
# Self-Test (Read-Only Round-Trip Verification in Temp Memory)
# ---------------------------------------------------------------------------

def run_selftest(game_data_dir: str) -> None:
    print("=== Yakuza 0 Binary Round-Trip Self-Test (Read-Only) ===")
    # 1. CmnBin + nested PARC round-trip on a01_010.par
    p_auth = os.path.join(game_data_dir, "auth_w64_e/a01_010.par")
    orig_outer = open(p_auth, "rb").read()
    outer = parse_parc(orig_outer)
    orig_cmn_par = parc_get_file(outer, "cmn.par")
    inner = parse_parc(orig_cmn_par)
    orig_cmn_bin = parc_get_file(inner, "cmn.bin")
    subs = parse_cmn_bin(orig_cmn_bin)
    patched_bin = patch_cmn_bin(orig_cmn_bin, {0: "Hentikan... T-Tolong... Sudah cukup..."})
    repacked_cmn_par = repack_parc(orig_cmn_par, {"cmn.bin": patched_bin})
    repacked_outer = repack_parc(orig_outer, {"cmn.par": repacked_cmn_par})
    # Re-parse repacked outer
    v_outer = parse_parc(repacked_outer)
    v_inner = parse_parc(parc_get_file(v_outer, "cmn.par"))
    v_subs = parse_cmn_bin(parc_get_file(v_inner, "cmn.bin"))
    assert len(v_subs) == len(subs) == 23, f"Expected 23 subs, got {len(v_subs)}"
    assert v_subs[0]["en"] == "Hentikan... T-Tolong... Sudah cukup..."
    assert v_subs[1]["en"] == subs[1]["en"]
    print(f"  [PASS] auth_w64_e/a01_010.par nested PARC + CmnBin ({len(subs)} subs, untouched intact)")

    # 2. MSG rebuild + PARC round-trip on uid01331252.msg (contains <Color:7>Empty Lot<Color:Default>)
    p_wdr = os.path.join(game_data_dir, "wdr_par_c/wdr.par")
    orig_wdr = open(p_wdr, "rb").read()
    wdr = parse_parc(orig_wdr)
    msg_path = "msg/uid01xxxxxx/uid01331252.msg"
    orig_msg = parc_get_file(wdr, msg_path)
    parsed_m = parse_msg(orig_msg)
    # Patch entry with <Color:7>
    color_ent = next(e for e in parsed_m["entries"] if "<Color:7>" in e["en"])
    new_str = color_ent["en"].replace("Empty Lot", "Tanah Kosong")
    rebuilt_m = rebuild_msg(orig_msg, {color_ent["str_off"]: new_str})
    v_m = parse_msg(rebuilt_m)
    assert len(v_m["entries"]) == len(parsed_m["entries"]), "MSG entry count mismatch!"
    assert v_m["talkers"] == parsed_m["talkers"], "MSG talkers mismatch!"
    assert v_m["entries"][color_ent["seq"]]["en"] == new_str
    repacked_wdr = repack_parc(orig_wdr, {msg_path: rebuilt_m})
    v_wdr = parse_parc(repacked_wdr)
    v_m2 = parse_msg(parc_get_file(v_wdr, msg_path))
    assert v_m2["entries"][color_ent["seq"]]["en"] == new_str
    print(f"  [PASS] wdr.par PARC + MSG with <Color:7> tags ({len(parsed_m['entries'])} entries, {len(parsed_m['talkers'])} talkers)")

    # 3. 20070319 Table surgical rebuild + PARC round-trip on boot.par/explanation_main_scenario.bin_c
    p_boot = os.path.join(game_data_dir, "bootpar/boot.par")
    orig_boot = open(p_boot, "rb").read()
    boot = parse_parc(orig_boot)
    tbl_path = "explanation_main_scenario.bin_c"
    orig_tbl = parc_get_file(boot, tbl_path)
    pt = parse_table_20070319(orig_tbl)
    rebuilt_t = rebuild_table_20070319(orig_tbl, {("EXPLANATION", 0): "Tes ringkasan Bab 1 Yakuza 0."})
    vt = parse_table_20070319(rebuilt_t)
    assert vt["entry_count"] == pt["entry_count"]
    exp_col = next(p for p in vt["params"] if p["name"] == "EXPLANATION")
    assert exp_col["values"][0] == "Tes ringkasan Bab 1 Yakuza 0."
    repacked_boot = repack_parc(orig_boot, {tbl_path: rebuilt_t})
    vb = parse_parc(repacked_boot)
    vt2 = parse_table_20070319(parc_get_file(vb, tbl_path))
    assert next(p for p in vt2["params"] if p["name"] == "EXPLANATION")["values"][0] == "Tes ringkasan Bab 1 Yakuza 0."
    print(f"  [PASS] boot.par PARC + 20070319 Table ({pt['entry_count']} rows, untouched columns verbatim)")
    print("=== ALL SELF-TESTS PASSED ===")


def main():
    ap = argparse.ArgumentParser(description="Yakuza 0 Localization Tool")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_st = sub.add_parser("selftest")
    p_st.add_argument("--game-data", required=True)

    p_dep = sub.add_parser("deploy")
    p_dep.add_argument("--game-data", required=True)
    p_dep.add_argument("--cache-dir", required=True, help="Directory of *.json caches OR single .json / .json.gz delta file")
    p_dep.add_argument("--dry-run", action="store_true")
    p_dep.add_argument("--only-kind", action="append", default=[])
    p_dep.add_argument("--progress", action="store_true")

    p_ver = sub.add_parser("verify")
    p_ver.add_argument("--game-data", required=True)
    p_ver.add_argument("--cache-dir", required=True)
    p_ver.add_argument("--only-kind", action="append", default=[])

    p_tm = sub.add_parser("export-tm")
    p_tm.add_argument("--cache-dir", required=True)
    p_tm.add_argument("--out", required=True)

    p_del = sub.add_parser("export-delta")
    p_del.add_argument("--cache-dir", required=True)
    p_del.add_argument("--out", required=True)

    p_un = sub.add_parser("uninstall")
    p_un.add_argument("--game-data", required=True)
    p_un.add_argument("--keep-backups", action="store_true")
    p_un.add_argument("--progress", action="store_true")

    args = ap.parse_args()
    if args.cmd == "selftest":
        run_selftest(args.game_data)
    elif args.cmd == "deploy":
        ok = set(args.only_kind) if args.only_kind else None
        if ok and "wdr_all" in ok:
            ok.remove("wdr_all")
            ok.update({"wdr_msg", "wdr_pac", "wdr_shop", "wdr_common_shop", "wdr_ai_popup", "wdr_snitch"})
        if ok and "boot_all" in ok:
            ok.remove("boot_all")
            ok.update({"table_20070319", "boot_epmb", "boot_mail", "boot_string_tbl"})
        res = deploy_from_caches(args.game_data, args.cache_dir, dry_run=args.dry_run, only_kinds=ok, progress=args.progress)
        if args.progress:
            total_str = sum(v.get("entries_patched", 0) for v in res["archives_updated"].values())
            print(f"\n[SELESAI] {len(res['archives_updated'])} file/arsip game berhasil diperbarui ({total_str:,} string Bahasa Indonesia)!", flush=True)
        else:
            print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "verify":
        ok = set(args.only_kind) if args.only_kind else None
        if ok and "wdr_all" in ok:
            ok.remove("wdr_all")
            ok.update({"wdr_msg", "wdr_pac", "wdr_shop", "wdr_common_shop", "wdr_ai_popup", "wdr_snitch"})
        if ok and "boot_all" in ok:
            ok.remove("boot_all")
            ok.update({"table_20070319", "boot_epmb", "boot_mail", "boot_string_tbl"})
        res = verify_forensic(args.game_data, args.cache_dir, only_kinds=ok)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if not res["passed"]:
            sys.exit(1)
    elif args.cmd == "export-tm":
        res = export_translation_memory(args.cache_dir, args.out)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "export-delta":
        res = export_delta_patch(args.cache_dir, args.out)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "uninstall":
        res = uninstall_mod(args.game_data, remove_backups=not args.keep_backups, progress=args.progress)
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
