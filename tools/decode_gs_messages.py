#!/usr/bin/env python3
"""Benennt die Spiel-Nachrichten einer Proxy-Aufzeichnung.

DiIiS spricht mit dem echten Client, also sind seine Opcodes und seine Bitpackung
dieselben wie beim echten Dienst. Der Emulator schreibt die Kennung mit
`WriteInt(10, msg.Id)` (siehe GameBitBuffer.EncodeMessage), gelesen wird also
LSB-first je Byte, erstes Bit ist das hoechste. Damit laesst sich jeder
aufgezeichnete Rahmen benennen, ohne zu raten, welche Aktion ihn ausgeloest hat.

Aufruf:
    python3 tools/decode_gs_messages.py captures/run-XXXX --stats
    python3 tools/decode_gs_messages.py captures/run-XXXX --conn conn003-gs
"""

import argparse
import collections
import pathlib
import re

OPCODES_CS = pathlib.Path(__file__).resolve().parents[1] / \
    "src/DiIiS-NA/D3-GameServer/MessageSystem/Opcodes.cs"


def load_opcodes():
    """Opcodes.cs -> {id: name}. Auskommentierte Zeilen werden uebersprungen."""
    text = OPCODES_CS.read_text(encoding="utf-8", errors="ignore")
    table = {}
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("//") or stripped.startswith("/*") or stripped.startswith("*"):
            continue
        m = re.match(r"(\w+)\s*=\s*(\d+)\s*,?", stripped)
        if not m:
            continue
        name, value = m.group(1), int(m.group(2))
        table.setdefault(value, name)  # erster Treffer gewinnt
    return table


def read_int(data, pos, length):
    """Gegenstueck zu GameBitBuffer.ReadInt."""
    result = 0
    while length > 0:
        off = pos & 7
        count = min(8 - off, length)
        mask = (1 << count) - 1
        bits = data[pos >> 3] >> off
        result |= (bits & mask) << (length - count)
        length -= count
        pos += count
    return result, pos


def frames(data):
    off = 0
    while off + 4 <= len(data):
        flags = data[off]
        length = int.from_bytes(data[off + 1:off + 4], "big")
        if length < 4 or off + length > len(data):
            break
        yield flags, data[off + 4:off + length]
        off += length


def decode(payload, count=40):
    """Erste Felder einer Nachricht als Liste (name, wert) - nur zur Orientierung."""
    try:
        opcode, pos = read_int(payload, 0, 10)
    except IndexError:
        return None, None, []
    out = []
    return opcode, pos, out


def frame_times(log_path):
    """(Verbindung, Richtung, kumulierte Bytes) -> Uhrzeit aus capture.log."""
    table = {}
    if not log_path.exists():
        return table
    for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"\[(\d\d:\d\d:\d\d)\.\d+\] (\S+) (C->S|S->C) \d+ bytes \(total (\d+)\)", line)
        if m:
            stamp, conn, direction, total = m.groups()
            table[(conn, "c2s" if direction == "C->S" else "s2c", int(total))] = stamp
    return table


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run", help="Verzeichnis eines Laufs (capture.log + *.bin)")
    ap.add_argument("--conn", help="nur diese Verbindung")
    ap.add_argument("--direction", choices=["s2c", "c2s"], help="nur diese Richtung")
    ap.add_argument("--stats", action="store_true", help="nur die Haeufigkeit je Nachricht")
    ap.add_argument("--limit", type=int, default=40, help="so viele Einzelzeilen zeigen")
    ap.add_argument("--from", dest="since", help="nur Rahmen ab dieser Uhrzeit (HH:MM:SS)")
    ap.add_argument("--to", dest="until", help="nur Rahmen bis zu dieser Uhrzeit (HH:MM:SS)")
    args = ap.parse_args()

    opcodes = load_opcodes()
    run = pathlib.Path(args.run)

    counts = collections.Counter()
    lengths = collections.defaultdict(collections.Counter)
    lines = []

    # Zeitfenster: die Bytezahlen aus capture.log ordnen jedem Rahmen seinen Zeitpunkt zu,
    # denn die Dumps selbst tragen keine Zeitstempel.
    stamps = {}
    if args.since or args.until:
        stamps = frame_times(run / "capture.log")

    for dump in sorted(run.glob("*.bin")):
        conn, direction = dump.stem.rsplit("-", 1)
        if args.conn and conn != args.conn:
            continue
        if args.direction and direction != args.direction:
            continue
        accumulated = 0
        for flags, payload in frames(dump.read_bytes()):
            accumulated += 4 + len(payload)
            if args.since or args.until:
                stamp = stamps.get((conn, direction, accumulated))
                if stamp is None:
                    continue
                if args.since and stamp < args.since:
                    continue
                if args.until and stamp > args.until:
                    continue
            if flags != 0xC0 or len(payload) < 2:
                continue
            opcode, _, _ = decode(payload)
            name = opcodes.get(opcode, f"?{opcode}")
            counts[name] += 1
            lengths[name][len(payload)] += 1
            lines.append((conn, direction, opcode, name, len(payload), payload[:6].hex(" ")))

    total = sum(counts.values())
    print(f"{total} Spiel-Nachrichten, {len(counts)} verschiedene Typen\n")
    for name, n in counts.most_common(25):
        sizes = ", ".join(f"{size}B x{rep}" for size, rep in lengths[name].most_common(3))
        print(f"  {n:>5}x  {name:<34} {sizes}")

    if not args.stats:
        print("\nEinzelne Rahmen:")
        for conn, direction, opcode, name, size, head in lines[: args.limit]:
            print(f"  {conn:<12} {direction}  {opcode:>4} {name:<30} {size:>5} B  {head}")


if __name__ == "__main__":
    main()
