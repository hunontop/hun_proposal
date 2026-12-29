# -*- coding: utf-8 -*-
import io
import zlib
import struct
import zipfile
import xml.etree.ElementTree as ET
import olefile

CTRL_CHAR = {0, 10, 13}
CTRL_8WCHAR = {1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23}


def _decode_para_text(body: bytes) -> str:
    out = []
    i, n = 0, len(body)
    while i + 2 <= n:
        code = struct.unpack_from("<H", body, i)[0]
        if code in CTRL_CHAR:
            if code in (10, 13):
                out.append("\n")
            i += 2
        elif code in CTRL_8WCHAR:
            if code == 9:
                out.append("\t")
            i += 16
        elif code < 32:
            i += 2
        else:
            out.append(chr(code))
            i += 2
    return "".join(out)


def extract_text(path: str) -> str:
    ole = olefile.OleFileIO(path)
    try:
        header = ole.openstream("FileHeader").read()
        compressed = bool(header[36] & 1)


        sections = []
        for entry in ole.listdir():
            if len(entry) == 2 and entry[0] == "BodyText" and entry[1].startswith("Section"):
                try:
                    num = int(entry[1].replace("Section", ""))
                except ValueError:
                    num = 0
                sections.append((num, entry))
        sections.sort()

        parts = []
        for _, entry in sections:
            data = ole.openstream(entry).read()
            if compressed:
                data = zlib.decompress(data, -15)
            parts.append(_parse_section(data))
        return "\n".join(parts)
    finally:
        ole.close()


def _parse_section(data: bytes) -> str:
    texts = []
    i, n = 0, len(data)
    while i + 4 <= n:
        hdr = struct.unpack_from("<I", data, i)[0]
        tag_id = hdr & 0x3FF
        size = (hdr >> 20) & 0xFFF
        i += 4
        if size == 0xFFF:
            size = struct.unpack_from("<I", data, i)[0]
            i += 4
        body = data[i:i + size]
        i += size
        if tag_id == 67:
            texts.append(_decode_para_text(body))
    return "\n".join(texts)


def extract_text_hwpx(path: str) -> str:
    z = zipfile.ZipFile(path)
    try:
        secs = sorted(
            n for n in z.namelist()
            if n.startswith("Contents/section") and n.endswith(".xml")
        )
        out = []
        for sec in secs:
            data = z.read(sec)
            for event, elem in ET.iterparse(io.BytesIO(data), events=("end",)):
                tag = elem.tag.rsplit("}", 1)[-1]
                if tag == "t":
                    out.append("".join(elem.itertext()))
                elif tag == "tc":
                    out.append("\t")
                elif tag == "p":
                    out.append("\n")
        return "".join(out)
    finally:
        z.close()


def extract_any(path: str) -> str:
    with open(path, "rb") as f:
        head = f.read(8)
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return extract_text(path)
    if head.startswith(b"PK\x03\x04"):
        return extract_text_hwpx(path)
    return extract_text_hwpx(path) if path.lower().endswith(".hwpx") else extract_text(path)


if __name__ == "__main__":
    import sys, os
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(__file__), "data", "R26BK01573755-000", "제안요청서.hwp")
    txt = extract_any(path)
    print(f"[추출 길이] {len(txt):,}자\n")

    idx = txt.find("평가 및 선정")
    if idx < 0:
        idx = txt.find("평가")
    print("[평가/배점 섹션 발췌]")
    print(txt[idx:idx + 1500] if idx >= 0 else txt[:1500])
