#!/usr/bin/env python3
"""Zeitachse einer Proxy-Aufzeichnung: ordnet jedem Rahmen seinen Zeitstempel zu.

Die Rohdumps enthalten keine Zeit, das Protokoll aber jede Schreiboperation mit
kumulierter Bytezahl ("conn003-gs S->C 164 bytes (total 13688)"). Weil beide in
derselben Reihenfolge entstehen, ist die kumulierte Bytezahl der Versatz im Dump.

Aufruf:
    python3 tools/gs_timeline.py captures/run-20261128-200402
    python3 tools/gs_timeline.py captures/run-20261128-200402 --conn conn003-gs --min 100
"""

import argparse
import bisect
import pathlib
import re

CHUNK = re.compile(r"\[(\d\d:\d\d:\d\d\.\d+)\] (conn\d+-\w+) (S->C|C->S) (\d+) bytes \(total (\d+)\)")


def load_timeline(log_path):
    """(conn, direction) -> (offsets, timestamps), aufsteigend nach Versatz."""
    raw = {}
    text = log_path.read_text(encoding="utf-8", errors="ignore")
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    for m in CHUNK.finditer(text):
        key = (m.group(2), "s2c" if m.group(3) == "S->C" else "c2s")
        raw.setdefault(key, []).append((int(m.group(5)), m.group(1)))
    return {k: ([o for o, _ in v], [t for _, t in v]) for k, v in raw.items()}


def frames(data):
    """(Versatz, Flags, Nutzlast) je Rahmen; bricht bei unvollständigem Rahmen ab."""
    off = 0
    while off + 4 <= len(data):
        flags = data[off]
        length = int.from_bytes(data[off + 1:off + 4], "big")
        if length < 4 or off + length > len(data):
            # Letzter Rahmen kann noch im Puffer stecken.
            break
        yield off, flags, data[off + 4:off + length]
        off += length


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run", help="Verzeichnis eines Laufs (enthält capture.log und *.bin)")
    ap.add_argument("--conn", help="nur diese Verbindung, z. B. conn003-gs")
    ap.add_argument("--min", type=int, default=0, help="nur Rahmen ab dieser Länge")
    ap.add_argument("--preview", type=int, default=8, help="so viele Nutzlast-Bytes zeigen")
    args = ap.parse_args()

    run = pathlib.Path(args.run)
    timeline = load_timeline(run / "capture.log")
    rows = []
    for dump in sorted(run.glob("*.bin")):
        conn, direction = dump.stem.rsplit("-", 1)
        if args.conn and conn != args.conn:
            continue
        times = timeline.get((conn, direction))
        if not times:
            continue
        offsets, stamps = times
        for off, flags, payload in frames(dump.read_bytes()):
            if len(payload) < args.min:
                continue
            i = bisect.bisect_right(offsets, off) - 1
            stamp = stamps[i] if i >= 0 else "?"
            rows.append((stamp, conn, direction, len(payload), flags, payload[: args.preview]))

    rows.sort()
    for stamp, conn, direction, ln, flags, head in rows:
        print(f"{stamp}  {conn:<12} {direction}  {ln:>5} B  {flags:#04x}  {head.hex(' ')}")
    print(f"\n{len(rows)} Rahmen")


if __name__ == "__main__":
    main()
