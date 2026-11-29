#!/usr/bin/env python3
"""Findet in einem Rohstrom eine Protobuf-Nachricht und gibt ihre Feldstruktur aus.

Gedacht fuer den Vergleich der Login-Antwort: der echte Dienst schickt sie in einem
TLS-Strom voller Rahmenbytes, DiIiS schreibt sie als Datei. Beide lassen sich so als
Feldbaum (Nummer, Typ, Groesse) gegenueberstellen, ohne die Bytes von Hand zu deuten.

Aufruf:
    python3 tools/proto_scan.py <datei> --anchor "OnlineService.Season.Num"
    python3 tools/proto_scan.py <datei> --at 1234 --depth 3
"""

import argparse
import pathlib


def read_varint(buf, pos):
    value = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise ValueError("Ende beim Varint")
        b = buf[pos]
        value |= (b & 0x7F) << shift
        pos += 1
        shift += 7
        if not b & 0x80:
            return value, pos
        if shift > 63:
            raise ValueError("Varint zu lang")


def parse_message(buf, start, end, depth=0, max_fields=4000):
    """Zerlegt buf[start:end] in Felder. Bricht beim ersten ungueltigen Tag ab."""
    fields = []
    pos = start
    while pos < end and len(fields) < max_fields:
        tag_start = pos
        try:
            tag, pos = read_varint(buf, pos)
        except ValueError:
            break
        number, wire = tag >> 3, tag & 0x7
        if number == 0 or wire in (6, 7):
            break
        if wire == 0:
            try:
                value, pos = read_varint(buf, pos)
            except ValueError:
                break
            fields.append((tag_start, number, wire, value, b""))
        elif wire == 1:
            if pos + 8 > end:
                break
            fields.append((tag_start, number, wire, 8, buf[pos:pos + 8]))
            pos += 8
        elif wire == 5:
            if pos + 4 > end:
                break
            fields.append((tag_start, number, wire, 4, buf[pos:pos + 4]))
            pos += 4
        elif wire == 2:
            try:
                length, pos = read_varint(buf, pos)
            except ValueError:
                break
            if pos + length > end:
                break
            fields.append((tag_start, number, wire, length, buf[pos:pos + length]))
            pos += length
    return fields, pos


def looks_like_text(raw):
    if not raw:
        return False
    printable = sum(1 for b in raw if 32 <= b < 127)
    return printable / len(raw) > 0.85


def show(buf, start, end, depth, indent=0, out=print):
    fields, _ = parse_message(buf, start, end)
    for tag_start, number, wire, value, raw in fields:
        label = f"{' ' * indent}#{number:<4} w{wire}"
        if wire == 2:
            text = ""
            if looks_like_text(raw):
                text = "  " + raw[:70].decode("ascii", "replace").replace("\n", " ")
            out(f"{label} len={value:<6} @{tag_start}{text}")
            if depth > 0 and not looks_like_text(raw):
                show(buf, tag_start + (len_varint_bytes(number << 3 | 2) + len_varint_bytes(value)),
                     tag_start + len_varint_bytes(number << 3 | 2) + len_varint_bytes(value) + value,
                     depth - 1, indent + 3, out)
        elif wire == 0:
            out(f"{label} varint={value} @{tag_start}")
        else:
            out(f"{label} raw={raw.hex()} @{tag_start}")


def len_varint_bytes(value):
    n = 1
    while value > 0x7F:
        value >>= 7
        n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--anchor", help="Textstelle, in deren Umgebung die Nachricht gesucht wird")
    ap.add_argument("--window", type=int, default=4000, help="Suchfenster vor dem Anker")
    ap.add_argument("--at", type=int, help="direkt bei diesem Versatz beginnen")
    ap.add_argument("--depth", type=int, default=1, help="wie tief verschachtelte Nachrichten gezeigt werden")
    args = ap.parse_args()

    buf = pathlib.Path(args.file).read_bytes()

    if args.at is not None:
        show(buf, args.at, len(buf), args.depth)
        return

    if not args.anchor:
        raise SystemExit("--anchor oder --at angeben")
    needle = args.anchor.encode()
    anchor = buf.find(needle)
    if anchor < 0:
        raise SystemExit(f"Anker {args.anchor!r} nicht gefunden")

    best = None
    for cand in range(max(0, anchor - args.window), anchor):
        fields, end = parse_message(buf, cand, len(buf))
        if not fields or end < anchor + len(needle):
            continue
        covered = end - cand
        if best is None or covered > best[1] - best[0]:
            best = (cand, end)

    if best is None:
        raise SystemExit("keine lesbare Nachricht gefunden")
    start, end = best
    print(f"Nachricht @{start}..{end} ({end - start} B), Anker @{anchor}\n")
    show(buf, start, end, args.depth)


if __name__ == "__main__":
    main()
