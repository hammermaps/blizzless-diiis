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
    target = pathlib.Path(args.out) if args.out else pathlib.Path.home() / "capture-analysis" / run.name
    target.mkdir(parents=True, exist_ok=True)

    handles = {}
    payload_files = {}
    counts = collections.Counter()
    sizes = collections.defaultdict(collections.Counter)
    first_seen = {}

    try:
        for record in records:
            stem = f"{record['id']:04d}_{safe(record['name'])}"
            counts[stem] += 1
            sizes[stem][record["size"]] += 1
            first_seen.setdefault(stem, record["time"] or "--:--:--")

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

    print(f"{sum(counts.values())} Nachrichten in {len(counts)} Dateien -> {target}")
    print(f"  Uebersicht: {index}")


if __name__ == "__main__":
    main()
