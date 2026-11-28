#!/usr/bin/env python3
"""Zerlegt einen Game-Server-Mitschnitt des Proxys in seine Rahmen.

Das Rahmenformat beider Richtungen ist ``[Flags 1B][Laenge 3B big-endian][Nutzlast]``, wobei die
Laenge den ganzen Rahmen einschliesslich der vier Kopfbytes zaehlt (siehe
docs/network_protocol_notes.md). Nutzlasten mit Flags 0xe0 sind zlib-komprimiert, 0xc0 ist opak,
0x00 sind Steuerrahmen.

    python3 tools/parse_gs_capture.py captures/conn003-gs-s2c.bin
    python3 tools/parse_gs_capture.py captures/conn003-gs-s2c.bin --dump 3
"""
import argparse
import collections
import pathlib
import zlib


def frames(data):
    """Liefert (offset, flags, laenge, nutzlast) je Rahmen; bricht bei einem ungueltigen Kopf ab."""
    offset = 0
    while offset + 4 <= len(data):
        flags = data[offset]
        length = int.from_bytes(data[offset + 1:offset + 4], "big")
        if length < 4 or offset + length > len(data):
            raise ValueError(f"ungueltiger Rahmen bei {offset}: flags {flags:#04x}, Laenge {length}")
        yield offset, flags, length, data[offset + 4:offset + length]
        offset += length
    if offset != len(data):
        raise ValueError(f"{len(data) - offset} Restbytes nach dem letzten Rahmen")


def unpack(payload):
    """Entpackt eine e0-Nutzlast. Sie ist deflate ohne Prüfsumme am Ende: zlib meldet
    'incomplete or truncated stream', deshalb der Rückfall auf rohes deflate nach den zwei
    Kopfnbytes."""
    try:
        return zlib.decompress(payload)
    except zlib.error:
        return zlib.decompressobj(-15).decompress(payload[2:])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=pathlib.Path)
    parser.add_argument("--dump", type=int, metavar="N", help="Nutzlast des N-ten Rahmens als Hexdump")
    args = parser.parse_args()

    data = args.path.read_bytes()
    counts = collections.Counter()
    sizes = collections.defaultdict(list)
    total = 0

    for index, (offset, flags, length, payload) in enumerate(frames(data)):
        counts[flags] += 1
        sizes[flags].append(length)
        total += length
        if args.dump is not None and index == args.dump:
            print(f"Rahmen {index} @ {offset}: flags {flags:#04x}, {length} B")
            print(payload[:256].hex(" ") + (" ..." if len(payload) > 256 else ""))
            if flags == 0xE0:
                try:
                    unpacked = unpack(payload)
                    print(f"\nzlib: {len(payload)} B -> {len(unpacked)} B")
                    print(unpacked[:256].hex(" "))
                except zlib.error as error:
                    print(f"zlib-Fehler: {error}")

    print(f"{args.path.name}: {len(data)} B, {sum(counts.values())} Rahmen, {total} B gelesen")
    for flags, count in counts.most_common():
        values = sizes[flags]
        print(f"  flags {flags:#04x}: {count:>5} Rahmen, {min(values)}-{max(values)} B, "
              f"zusammen {sum(values)} B")


if __name__ == "__main__":
    main()
