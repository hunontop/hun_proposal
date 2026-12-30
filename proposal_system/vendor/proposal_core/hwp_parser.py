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


class PasswordProtected(ValueError):
    pass


def _aes_tables():
    sbox, p, q = [0] * 256, 1, 1
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        rot = lambda n: ((q << n) | (q >> (8 - n))) & 0xFF
        sbox[p] = q ^ rot(1) ^ rot(2) ^ rot(3) ^ rot(4) ^ 0x63
        if p == 1:
            break
    sbox[0] = 0x63
    inv = [0] * 256
    for i, v in enumerate(sbox):
        inv[v] = i
    return sbox, inv


def _aes128_ecb_decrypt(key: bytes, data: bytes) -> bytes:
    sbox, inv = _aes_tables()

    def mul(a, b):
        r = 0
        while b:
            if b & 1:
                r ^= a
            a = ((a << 1) ^ 0x11B) if a & 0x80 else a << 1
            b >>= 1
        return r

    m9, mb, md, me = ([mul(x, k) for x in range(256)] for k in (9, 11, 13, 14))
    w, rcon = [list(key[i:i + 4]) for i in range(0, 16, 4)], 1
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = [sbox[x] for x in t[1:] + t[:1]]
            t[0] ^= rcon
            rcon = mul(rcon, 2)
        w.append([a ^ b for a, b in zip(w[i - 4], t)])
    keys = [sum(w[r * 4:r * 4 + 4], []) for r in range(11)]
    back = [(i - 4 * (i % 4)) % 16 for i in range(16)]
    out = bytearray()
    for pos in range(0, len(data) - len(data) % 16, 16):
        s = [a ^ b for a, b in zip(data[pos:pos + 16], keys[10])]
        for r in range(9, -1, -1):
            s = [inv[s[back[i]]] ^ keys[r][i] for i in range(16)]
            if r:
                n = []
                for c in range(0, 16, 4):
                    a, b, d, e = s[c:c + 4]
                    n += [me[a] ^ mb[b] ^ md[d] ^ m9[e], m9[a] ^ me[b] ^ mb[d] ^ md[e],
                          md[a] ^ m9[b] ^ me[d] ^ mb[e], mb[a] ^ md[b] ^ m9[d] ^ me[e]]
                s = n
        out += bytes(s)
    return bytes(out)


def _open_view_text(data: bytes) -> bytes:
    hdr = struct.unpack_from("<I", data, 0)[0]
    if hdr & 0x3FF != 28 or hdr >> 20 != 256 or len(data) < 276:
        raise ValueError("배포용 문서 정보를 찾지 못했다")
    box = bytearray(data[4:260])
    seed = state = struct.unpack_from("<I", box, 0)[0]

    def rand():
        nonlocal state
        state = (state * 214013 + 2531011) & 0xFFFFFFFF
        return (state >> 16) & 0x7FFF

    left = val = 0
    for i in range(256):
        if not left:
            val = rand() & 0xFF
            left = (rand() & 0xF) + 1
        if i >= 4:
            box[i] ^= val
        left -= 1
    at = 4 + (seed & 0xF)
    return _aes128_ecb_decrypt(bytes(box[at:at + 16]), data[260:])


def _inflate(data: bytes) -> bytes:
    d = zlib.decompressobj(-15)
    return d.decompress(data) + d.flush()


def extract_text(path: str) -> str:
    ole = olefile.OleFileIO(path)
    try:
        header = ole.openstream("FileHeader").read()
        compressed = bool(header[36] & 1)
        if header[36] & 2:
            raise PasswordProtected("비밀번호가 걸린 문서")
        folder = "ViewText" if header[36] & 4 else "BodyText"


        sections = []
        for entry in ole.listdir():
            if len(entry) == 2 and entry[0] == folder and entry[1].startswith("Section"):
                try:
                    num = int(entry[1].replace("Section", ""))
                except ValueError:
                    num = 0
                sections.append((num, entry))
        sections.sort()

        parts = []
        for _, entry in sections:
            data = ole.openstream(entry).read()
            if folder == "ViewText":
                data = _open_view_text(data)
                data = _inflate(data) if compressed else data
            elif compressed:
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
