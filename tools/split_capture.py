#!/usr/bin/env python3
"""Teilt eine Aufzeichnung nach Nachrichtentyp auf, eine Datei je Typ.

Statt eines grossen Dumps je Verbindung entsteht ein Verzeichnis `messages/` mit
einer Datei pro Nachricht: Kennung und Name im Dateinamen, je Zeile Zeitpunkt,
Richtung, Groesse und die Nutzlast als Hex. Unbekannte Kennungen landen unter
ihrer Nummer, damit nichts verloren geht.

Zusaetzlich entsteht `index.txt` mit der Haeufigkeit je Typ - das ist die
Uebersicht, die man beim Suchen zuerst liest.

Aufruf:
    python3 tools/split_capture.py captures/run-XXXX
    python3 tools/split_capture.py captures/run-XXXX --bin --no-traffic
"""

import argparse
import collections
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import decode_gs_messages as decoder  # noqa: E402  (gleiches Verzeichnis)


def safe(name):
    """Dateinamen ohne Sonderzeichen; der Nutzer will Unterstriche statt Bindestriche."""
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")
    return cleaned or "unbenannt"


def movement_ranges(stamps, gap_seconds=2.0):
    """Zeitpunkte -> zusammenhaengende Fenster; eine Pause laenger als gap_seconds trennt."""
    def seconds(text):
        h, m, rest = text.split(":")
        return int(h) * 3600 + int(m) * 60 + float(rest)

    windows = []
    for stamp in stamps:
        start = seconds(stamp)
        if windows and start - windows[-1][1] <= gap_seconds:
            windows[-1][1] = start
        else:
            windows.append([start, start])
    return windows


def inside(timestamp, windows):
    if not timestamp:
        return False
    h, m, rest = timestamp.split(":")
    value = int(h) * 3600 + int(m) * 60 + float(rest)
    return any(start <= value <= end + 2.0 for start, end in windows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run", help="Verzeichnis eines Laufs (capture.log + *.bin)")
    ap.add_argument("--out", help="Zielverzeichnis (Standard: ~/capture-analysis/<run>)")
    ap.add_argument("--bin", action="store_true", help="zusaetzlich die reinen Nutzlasten sammeln")
    ap.add_argument("--no-traffic", action="store_true", help="Lebenszeichen weglassen")
    args = ap.parse_args()

    run = pathlib.Path(args.run)
    if not run.is_dir():
        raise SystemExit(f"{run} ist kein Verzeichnis")

    opcodes = decoder.load_opcodes()
    records = decoder.collect(run, opcodes)
    if args.no_traffic:
        records = [r for r in records if r["size"] not in decoder.KEEPALIVE_SIZES]

    # Der Proxy laeuft als root, seine Laeufe gehoeren also root. Deshalb standardmaessig
    # in das eigene Verzeichnis schreiben statt neben die Aufzeichnung.
    # Bewegungsfenster aus der Client-Nachricht 135 ableiten: sie wird nur beim Laufen
    # geschickt. Damit laesst sich jede unbekannte Kennung als "nur beim Laufen" oder
    # "auch im Stand" einordnen, ohne die Aufzeichnung von Hand durchzusehen.
    moving = [r for r in records if r["id"] == 135 and r["time"]]
    movement_windows = movement_ranges([r["time"] for r in moving])

    target = pathlib.Path(args.out) if args.out else pathlib.Path.home() / "capture-analysis" / run.name
    target.mkdir(parents=True, exist_ok=True)

    handles = {}
    payload_files = {}
    counts = collections.Counter()
    sizes = collections.defaultdict(collections.Counter)
    first_seen = {}
    unknown = {}

    try:
        for record in records:
            stem = f"{record['id']:04d}_{safe(record['name'])}"
            counts[stem] += 1
            sizes[stem][record["size"]] += 1
            first_seen.setdefault(stem, record["time"] or "--:--:--")

            # Kennungen ohne Eintrag in Opcodes.cs sammeln: sie sind die Kandidaten fuer die
            # Binaeranalyse, und der Eintrag fuer die Tabelle laesst sich direkt abschreiben.
            if record["name"].startswith("?"):
                info = unknown.setdefault(record["id"], {
                    "count": 0, "sizes": collections.Counter(), "dirs": set(),
                    "first": record["time"], "last": record["time"], "sample": record["payload"],
                })
                info["count"] += 1
                info["moving"] = info.get("moving", 0) + (1 if inside(record["time"], movement_windows) else 0)
                info["sizes"][record["size"]] += 1
                info["dirs"].add(record["dir"])
                info["last"] = record["time"]

            if stem not in handles:
                handles[stem] = (target / f"{stem}.log").open("w", encoding="utf-8")
            handles[stem].write(
                f"{record['time'] or '--:--:--'}  {record['dir']}  {record['conn']}  "
                f"{record['size']:>5} B  {record['payload'].hex(' ')}\n")

            if args.bin:
                if stem not in payload_files:
                    payload_files[stem] = (target / f"{stem}.bin").open("wb")
                payload_files[stem].write(record["payload"])
    finally:
        for handle in list(handles.values()) + list(payload_files.values()):
            handle.close()

    index = target / "index.txt"
    with index.open("w", encoding="utf-8") as out:
        out.write(f"# {run.name}: {sum(counts.values())} Nachrichten, {len(counts)} Typen\n")
        out.write(f"# {'Anzahl':>7}  {'ID':>4}  {'Name':<34} {'Groessen':<24} ab\n")
        for stem, n in counts.most_common():
            opcode, _, name = stem.partition("_")
            size_list = ", ".join(f"{size}B x{rep}" for size, rep in sizes[stem].most_common(3))
            out.write(f"  {n:>7}  {opcode:>4}  {name:<34} {size_list:<24} {first_seen[stem]}\n")

    unknown_path = target / "unknown_opcodes.txt"
    with unknown_path.open("w", encoding="utf-8") as out:
        out.write(f"# {run.name}: Kennungen ohne Eintrag in Opcodes.cs\n")
        out.write("# Je Kennung: Anzahl, Groessen, Richtung, Zeitraum, Beispiel-Nutzlast,\n")
        out.write("# Vorschlag fuer die Tabelle - Name nach der Analyse ersetzen.\n\n")
        for opcode in sorted(unknown):
            info = unknown[opcode]
            size_list = ", ".join(f"{size}B x{rep}" for size, rep in info["sizes"].most_common(4))
            out.write(f"{opcode}  {info['count']}x  {'/'.join(sorted(info['dirs']))}  "
                      f"{size_list}  {info['first']}..{info['last']}\n")
            out.write(f"    Beispiel: {info['sample'].hex(' ')}\n")
            share = info.get("moving", 0)
            if share == info["count"]:
                hint = "nur beim Laufen"
            elif share == 0:
                hint = "auch im Stand"
            else:
                hint = f"{share} von {info['count']} beim Laufen"
            out.write(f"    Verhalten: {hint} (Bewegung aus Kennung 135 abgeleitet)\n")
            out.write(f"    -> Opcodes.cs:  Unknown{opcode} = {opcode},\n\n")

    print(f"{sum(counts.values())} Nachrichten in {len(counts)} Dateien -> {target}")
    print(f"  Uebersicht: {index}")
    if unknown:
        print(f"  Unbekannte Kennungen: {len(unknown)} -> {unknown_path}")


if __name__ == "__main__":
    main()
