#!/usr/bin/env python3
"""Benennt die Spiel-Nachrichten einer Proxy-Aufzeichnung und filtert sie.

DiIiS spricht mit dem echten Client, also sind seine Opcodes und seine Bitpackung
dieselben wie beim echten Dienst. Der Emulator schreibt die Kennung mit
`WriteInt(10, msg.Id)` (siehe GameBitBuffer.EncodeMessage), gelesen wird also
LSB-first je Byte, erstes Bit ist das hoechste. Damit laesst sich jeder
aufgezeichnete Rahmen benennen, ohne zu raten, welche Aktion ihn ausgeloest hat.

Filter arbeiten auf Kennung oder Name: `--hide 11` blendet eine Kennung aus,
`--only ACDClientTranslateMessage` zeigt nur diese. Mehrere Angaben durch Komma
trennen. `--no-traffic` ist die Kurzform fuer die beiden Lebenszeichen-Formen
(6 und 2 Byte Nutzlast), die sonst jede Ausgabe zumuellen.

Aufruf:
    python3 tools/decode_gs_messages.py captures/run-XXXX --stats --no-traffic
    python3 tools/decode_gs_messages.py captures/run-XXXX --only 135,84 --timeline
    python3 tools/decode_gs_messages.py captures/run-XXXX --direction c2s --hide 392
    python3 tools/decode_gs_messages.py captures/run-XXXX --stats --from 10:07:00 --to 10:08:40
"""

import argparse
import collections
import pathlib
import re

OPCODES_CS = pathlib.Path(__file__).resolve().parents[1] / \
    "src/DiIiS-NA/D3-GameServer/MessageSystem/Opcodes.cs"

# Die beiden Lebenszeichen-Formen im Client->Server-Strom: 6 Byte Nutzlast mit
# hochzaehlender Nummer, 2 Byte Quittung. Sie tragen keine Spielinformation.
KEEPALIVE_SIZES = {6, 2}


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
        # Letzter Treffer gewinnt: die Datei enthaelt mehrere Versionsabschnitte, und die
        # neueren (2.7.4) passen zu dem, was der Client wirklich schickt. In 2.7.1 steht z. B.
        # 392 als SpongMessagge, in 2.7.4 als SpingMessage.
        table[value] = name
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
    """Zerlegt einen Dump in (Flag, Nutzlast). Bricht bei unvollstaendigem Rahmen ab."""
    off = 0
    while off + 4 <= len(data):
        flags = data[off]
        length = int.from_bytes(data[off + 1:off + 4], "big")
        if length < 4 or off + length > len(data):
            break
        yield flags, data[off + 4:off + length]
        off += length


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


def resolve(tokens, opcodes):
    """'135,ACDClientTranslateMessage' -> {135}. Zahlen sind Kennungen, Rest Namensteile."""
    wanted = set()
    for token in tokens.replace(" ", "").split(","):
        if not token:
            continue
        if token.isdigit():
            wanted.add(int(token))
            continue
        lowered = token.lower()
        matches = {op for op, name in opcodes.items() if lowered in name.lower()}
        if not matches:
            raise SystemExit(f"kein Nachrichtenname enthaelt {token!r}")
        wanted |= matches
    return wanted


def collect(run, opcodes, direction_filter=None, conn_filter=None):
    """Alle Spiel-Nachrichten eines Laufs als Liste von dicts."""
    times = frame_times(run / "capture.log")
    records = []
    for dump in sorted(run.glob("*.bin")):
        conn, direction = dump.stem.rsplit("-", 1)
        if conn_filter and conn != conn_filter:
            continue
        if direction_filter and direction != direction_filter:
            continue
        accumulated = 0
        for flags, payload in frames(dump.read_bytes()):
            accumulated += 4 + len(payload)
            # Beide Richtungen tragen die Kennung in den ersten 10 Bit, nur das Rahmenflag
            # unterscheidet sie: der Server schickt 0xC0, der Client 0x00.
            if flags not in (0xC0, 0x00) or len(payload) < 2:
                continue
            opcode, _ = read_int(payload, 0, 10)
            records.append({
                "time": times.get((conn, direction, accumulated)),
                "conn": conn,
                "dir": direction,
                "id": opcode,
                "name": opcodes.get(opcode, f"?{opcode}"),
                "size": len(payload),
                "flag": flags,
                "payload": payload,
            })
    return records


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run", help="Verzeichnis eines Laufs (capture.log + *.bin)")
    ap.add_argument("--conn", help="nur diese Verbindung")
    ap.add_argument("--direction", choices=["s2c", "c2s"], help="nur diese Richtung")
    ap.add_argument("--only", help="nur diese Kennungen/Namen (Komma)")
    ap.add_argument("--hide", help="diese Kennungen/Namen ausblenden (Komma)")
    ap.add_argument("--no-traffic", action="store_true",
                    help="Lebenszeichen ausblenden (6- und 2-Byte-Nutzlast)")
    ap.add_argument("--from", dest="since", help="ab dieser Uhrzeit (HH:MM:SS)")
    ap.add_argument("--to", dest="until", help="bis zu dieser Uhrzeit (HH:MM:SS)")
    ap.add_argument("--stats", action="store_true", help="Haeufigkeit je Nachricht")
    ap.add_argument("--timeline", action="store_true", help="eine Zeile je Nachricht mit Uhrzeit")
    ap.add_argument("--limit", type=int, default=60, help="so viele Zeilen bei --timeline")
    args = ap.parse_args()

    opcodes = load_opcodes()
    run = pathlib.Path(args.run)
    if not run.is_dir():
        raise SystemExit(f"{run} ist kein Verzeichnis")

    records = collect(run, opcodes, args.direction, args.conn)
    filtered = bool(args.only or args.hide or args.no_traffic or args.since or args.until)

    if args.only:
        keep = resolve(args.only, opcodes)
        records = [r for r in records if r["id"] in keep]
    if args.hide:
        drop = resolve(args.hide, opcodes)
        records = [r for r in records if r["id"] not in drop]
    if args.no_traffic:
        records = [r for r in records if r["size"] not in KEEPALIVE_SIZES]
    if args.since:
        records = [r for r in records if r["time"] and r["time"] >= args.since]
    if args.until:
        records = [r for r in records if r["time"] and r["time"] <= args.until]

    print(f"{len(records)} Spiel-Nachrichten"
          + (f" (gefiltert aus {run.name})" if filtered else ""))

    if args.timeline or not args.stats:
        print()
        for r in records[: args.limit]:
            print(f"  {r['time'] or '--:--:--'}  {r['dir']}  {r['id']:>4}  "
                  f"{r['name']:<32} {r['size']:>5} B")
        if len(records) > args.limit:
            print(f"  ... {len(records) - args.limit} weitere")

    if args.stats:
        counts = collections.Counter((r["id"], r["name"], r["dir"]) for r in records)
        sizes = collections.defaultdict(collections.Counter)
        for r in records:
            sizes[(r["id"], r["dir"])][r["size"]] += 1
        print()
        for (opcode, name, direction), n in counts.most_common(25):
            top = ", ".join(f"{size}B x{rep}" for size, rep in sizes[(opcode, direction)].most_common(3))
            print(f"  {n:>5}x  {direction}  {opcode:>4}  {name:<32} {top}")


if __name__ == "__main__":
    main()
