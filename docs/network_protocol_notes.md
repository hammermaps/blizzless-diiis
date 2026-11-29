# Netzwerk-Protokoll des offiziellen Dienstes - Messprotokoll

Aufzeichnung vom 28.11.2026, Client 2.8.0.99920 (unverändert, `Diablo III64.exe.orig`) über den
lokalen Proxy (`[Proxy]` in `config.ini`, Start mit `--proxy`). Alles hier Genannte stammt aus
`captures/run-20261128-180934/capture.log` und den zugehörigen `.bin`-Dumps; Vermutungen sind als
solche gekennzeichnet.

## 1. Beteiligte Verbindungen

| Verbindung | Zeitraum | C->S | S->C | Nachrichten |
|---|---|---|---|---|
| `conn001-bnet` | 19:19:28 - 19:29:30 | 10.906 B | 26.101 B | 264 |
| `conn002-gs` | 19:19:47 - 19:25:09 | 1.303 B | 20.836 B | 211 |
| `conn003-gs` | ab 19:28:54 (laeuft weiter) | 138 B | 16.080 B | 35 |

`conn002-gs` ist der erste Weltbeitritt (19:19:47, endet beim Verlassen 19:25:09), `conn003-gs` der
Spieleinstieg „privat, normal, Story" (19:28:54). Beide Spiel-Verbindungen laufen über Port 1119
und werden per iptables-Regel (`D3PROXY`, Zielport 1119 ausser Loopback, root ausgenommen) auf den
Proxy umgeleitet; die echte Zieladresse liest der Proxy über `SO_ORIGINAL_DST` aus dem Socket.

Die Byte-Zahlen stammen aus dem Mitschnitt-Log und sind ein Stand (19:29:40), nicht das Ende der
Sitzung: `conn003-gs` lief danach weiter und schickte ausschliesslich Keepalives (spaeter 266 B
C->S / 16.309 B S->C). Die `.bin`-Dumps sind etwas kleiner als die Log-Zahlen (bei `conn003-gs`
13.566 B gegen 16.080 B), weil sie erst beim Sitzungsende geschrieben werden.

## 2. Battle.net-Gateway (Port 1119, TLS)

Der Client spricht einen normalen Websocket über TLS 1.2
(`TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384`), ohne SNI. Vollständiger Kopf:

```
GET / HTTP/1.1
Host: eu.actual.battle.net:1119
Upgrade: websocket
Connection: Upgrade
Sec-WebSocket-Key: 9kORarSBsb/EeGkbz407WQ==
Sec-WebSocket-Version: 13
Sec-WebSocket-Protocol: v1.rpc.battle.net
```

Der Server antwortet mit `HTTP/1.1 101 Web Socket Protocol Handshake`. Danach laufen
Protobuf-Nachrichten als Websocket-Frames.

### Was der Client über sich meldet

```
Version   2.8.0.99920          (in jedem CustomMessage-Frame)
Platform  Wn64                 Locale deDE
SDK       BGS C++ SDK 6.5.1     Modul 3.14.2-85a27cdec0
Versionsblock (JSON, als Zeichenkette im Frame):
  { "RGKY" : 2052742995, "CPGE" : 2290226472,
    "ULNG" : 2069013116, "SLNG" : 2069013116, "CNME" : 33315 ... }
```

### Was der Server zurückgibt

```
proto_url      https://prod.depot.battle.net/${hash}.${usage}
web_auth_url   https://us.account.battle.net/login/?externalChallenge=login&app=d3
BuildId        9B0636C66AFDDF37-0000000000090807   (frühere Sitzung: 91340A606AFDDF37-...00D0EC)
```

Die BuildId ist je Sitzung verschieden; beobachtet wurden `9B0636C66AFDDF37-0000000000090807` und
`91340A606AFDDF37-000000000008D0EC`. Ein stabiler Anteil lässt sich daraus nicht ableiten.

### Im Verkehr sichtbare Nachrichten- und Feldnamen

Diese Namen stehen als Schema-Strings im Klartext im Strom (Client-Bibliothek), die Werte selbst
sind Protobuf-kodiert:

```
CustomMessage / CustomMessageId / CustomMessageDestination
D3.AchNotificationMessage            D3.NotificationMessage.Payload
D3.Party.GameCreateParams            D3.Party.GameId
D3.Party.JoinPermission              D3.Party.LockReasons
D3.Party.ScreenStatus                D3.Party.EnterGame.Members
D3.PartyMember.GameId                Game.Tag
Game.CurrentAct                      Game.CurrentQuest
MatchmakingPartition                 MatchmakerShard
MonsterLevel                         HandicapLevel
GameAccount                          ServerPool / Questing
channel_id / request_type / web_auth_url / real_id_friend
```

Damit ist die Spiel-Erstellung über die Party-Nachrichten belegt: `GameCreateParams` trägt
`Game.CurrentAct`, `Game.CurrentQuest`, `MonsterLevel` (Schwierigkeit), `MatchmakingPartition`
und `MatchmakerShard` - also genau die Parameter „privat, normal, Story".

## 3. Game-Server (Port 1119, kein TLS)

Der Spielserver spricht **unverschlüsseltes TCP**. Beide Richtungen verwenden dasselbe Rahmenformat:

```
[1 Byte Flags][3 Byte Laenge, big-endian][Nutzlast]
```

Die Länge zählt den **gesamten** Rahmen einschliesslich der vier Kopfbytes. Belegt ist das dadurch,
dass sich beide Dumps vollständig und ohne Restbytes zerlegen lassen: `conn003-gs-c2s` 12.140 B in
419 Rahmen, `conn003-gs-s2c` 114.707 B in 1.159 Rahmen.

| Flags | Vorkommen | Inhalt der Nutzlast |
|---|---|---|
| `0x00` | erste Nachricht beider Richtungen, alle Client-Nachrichten | Steuerdaten |
| `0xe0` | einmal pro Sitzung (Server) | zlib-Strom |
| `0xc0` | alle weiteren Server-Nachrichten | opak |

### Erste Nachricht vom Server (26 Byte, Flags `00`)

```
00 00 00 1a   Flags 00, Laenge 26
05            Nutzlast beginnt mit Opcode 05
e8 77 8f 9b 25 1d c4 89 30  9 Byte, in conn002 UND conn003 byte-identisch
"2.8.0.100525"              12 Byte ASCII
```

Die Nutzlast ist 22 Byte: `05` + 9 Byte Konstante + 12 Byte Version. Die 9 Byte sind zwischen zwei
Sitzungen identisch, also keine Zufallschallenge.

Darauf folgt direkt der Rahmen der Weltdaten: `e0 00 36 07` (Sitzung 19:19) bzw. `e0 00 34 e4`
(Sitzung 19:28) - Flags `e0`, Länge 13.831 bzw. 13.540, also 13.827 bzw. 13.536 Byte zlib.

### Antwort des Clients (34 Byte, Flags `00`)

```
00 00 00 22   Flags 00, Laenge 34
04            Opcode 04
(33 Byte)     Antwort, je Sitzung verschieden
```

Danach folgen ausschliesslich kleine Rahmen (6-15 Byte), in `conn003-gs` insgesamt 419 Stück.

**Wichtiger Unterschied:** Der Dienst meldet `2.8.0.100525`, der Client selbst `2.8.0.99920`.
Der Client akzeptiert das ohne sichtbare Beschwerde.

### Weltdaten (Flags `e0`)

| Lauf | Sitzung | Rahmen | Nutzlast | entpackt |
|---|---|---|---|---|
| 20261128-180934 | `conn002-gs` | 13.831 B | 13.827 B | 29.792 B |
| 20261128-180934 | `conn003-gs` | 13.540 B | 13.536 B | 29.309 B |
| 20261128-200402 | `conn002-gs` | 14.551 B | 14.547 B | 32.726 B |

Die Nutzlast ist **deflate ohne Prüfsumme am Ende**: `zlib.decompress` meldet
`incomplete or truncated stream`, weil das Adlersummen-Ende fehlt. Mit rohem deflate
(`zlib.decompressobj(-15)` nach den zwei Kopfnbytes `78 9c`) geht es vollständig auf.
`tools/parse_gs_capture.py` macht genau diesen Rückfall.

Entpackt ist der Inhalt zweiteilig:

```
0a 21 1b 56 5a e7 4e f1 f3 0d 2b 00 00 01 ...   Feld 1, 33 Byte, opak (Sitzungskopf)
00 00 01 70 25 fe ff ff ff ff ff ff ff ff ff 11 e9 ff ff ff 3f 41 00 ...   Rohdaten
```

Nach dem 33-Byte-Blob ist es **kein Protobuf mehr**: nur 19,4 % druckbare Bytes, wiederkehrende
`fe ff ff ff ...`-Muster. Das sieht nach einem Gitter aus (Höhen- bzw. Begehbarkeitsdaten der
Szene), das der Server fertig liefert - im Gegensatz zum Emulator, der die Welt lokal per DRLG
erzeugt.

### Spiel-Nachrichten (Flags `c0`)

Nach dem Welt-Snapshot folgen nur noch `c0`-Rahmen, 12 bis 2.265 Byte gross, in `conn003-gs`
1.157 Stück. Ihre Nutzlast lässt sich **nicht** als Protobuf lesen: die ersten Bytes streuen
(`92`, `d2`, `62`, `12`, `a2`, `4a`, `02`) und ein Parser bricht nach ein bis zwei Feldern ab.
Das ist mit hoher Wahrscheinlichkeit verschlüsselte oder pro Nachricht komprimierte Nutzlast.

Der Verkehrsverlauf zeigt, wo die Daten fliessen (S->C, 10-Sekunden-Summen):
```
19:28:50  15.036 B   Welt-Snapshot beim Einstieg
19:29:00 - 19:33:20  je 32-57 B   vier Minuten nur Keepalives
19:33:20+ 5.474 / 7.058 / 16.266 / 5.667 / 11.858 / 19.596 / 12.303 B   Stadt und Spielgeschehen
```

**Beim Auswerten beachten:** Die `.bin`-Dumps werden gepuffert geschrieben. Liest man sie, während
die Sitzung noch läuft, fehlt der letzte Block im Puffer; erst nach dem Schliessen der Verbindung
sind sie vollständig. Ausserdem muss die Nutzlast **rahmenweise** entpackt werden - ein
`zlib.decompress` über den Rest der Datei scheitert, weil hinter dem zlib-Strom der nächste Rahmen
beginnt (das hat mich bei der ersten Auswertung in die Irre geführt).

## 4. Belegt vs. vermutet

**Belegt durch den Mitschnitt**

- Der Battle.net-Teil ist vollständig lesbar; Login, Charakterwahl, Charaktererstellung und
  Spiel-Erstellung laufen als Protobuf über den Websocket.
- Der Game-Server spricht kein TLS. Rahmenformat in beiden Richtungen:
  `[Flags 1B][Länge 3B big-endian][Nutzlast]`, Länge inklusive Kopf. Beide Dumps gehen ohne
  Restbyte darin auf (12.140 B / 419 Rahmen, 114.707 B / 1.063 Rahmen).
- Die erste Servernachricht (Flags `00`, 26 B) trägt `05`, 9 Byte Konstante und den
  Versionsstring `2.8.0.100525`; der Client antwortet mit `04` + 33 Byte.
- Die Weltdaten kommen als eigener Rahmen (Flags `e0`): 13.536 B zlib -> 29.309 B entpackt.
- Alle weiteren Servernachrichten (Flags `c0`) sind einzeln 12-2.265 B gross und nicht als
  Protobuf lesbar.
- Nach dem Einstieg lagen vier Minuten nur Keepalives an, bevor die Stadt-Daten kamen.
- Der Dienst läuft auf Build 2.8.0.100525.

**Vermutet (nicht belegt)**

- Die Nutzlast der `c0`-Rahmen ist verschlüsselt (oder pro Nachricht komprimiert). Dafür sprechen
  die streuenden Anfangsbytes und dass ein Protobuf-Parser nach ein bis zwei Feldern abbricht.
- Die 33-Byte-Antwort des Clients und der 33-Byte-Blob im Weltdaten-Strom sind Schlüssel- oder
  Integritätsmaterial für genau diese Verschlüsselung.
- Die `fe ff ff ff`-Werte im Weltdaten-Blob sind Höhen- oder Begehbarkeitsdaten der Szene,
  keine Spawn-Liste.
- Die sechs kurzen `Host: localhost:1119`-Verbindungen (`conn003`-`conn008-bnet`, je 848 B
  Handshake, 298 B Antwort) gehören zum Ablauf der Charaktererstellung und nicht zu einem Fehler.

## 5. Offene Punkte

1. **Verschlüsselung der `c0`-Rahmen**: zu klären, woraus der Client seine 33-Byte-Antwort
   (Opcode `04`) bildet und wie der 33-Byte-Blob im `e0`-Rahmen damit zusammenhängt. Erst danach
   sind Bewegung, Kampf und Inventar lesbar. Kandidaten: HMAC über die Sitzungs-ID, Ableitung aus
   dem Login-Token oder ein Austausch nach dem Muster von `SRP`.
2. **Weltdaten vergleichen**: die drei vorliegenden Snapshots sind unterschiedlich gross
   (29.792, 29.309 und 32.726 B). Alle beginnen mit `0a 21` (Feld 1, 33 Byte) und teilen danach
   die Bytes `4e f1 f3 0d 2b`, weichen aber im 33-Byte-Blob und in der Groesse ab - der Blob ist
   also sitzungsspezifisch, der Rest nicht ohne weiteres vergleichbar. Ob das am unterschiedlichen
   Gebiet liegt oder an pro Sitzung erzeugtem Layout, beantwortet erst ein zweiter Einstieg in
   dieselbe Stadt bei gleichem Schwierigkeitsgrad.

   Vergleich zweier Laeufe (Stadt 18:09 gegen conn003 aus 20:04), beide Akt 1 normal:
   Laengen 29.309 und 29.314 B, 37,9 % der Bytes gleich, davon 21,7 % beidseitige Nullen also
   16,2 % echte Uebereinstimmung; im 8-Byte-Raster sind von 3.659 Werten 1.042 gleich (28,5 %),
   die ersten sechs Werte stimmen ueberein. Von den Abweichungen teilen nur 111 die oberen und
   100 die unteren vier Bytes, und nur 2,9 % sind betragsmaessig kleine Zahlen - es sind also
   keine reinen Objekt-IDs, die den Unterschied erklaeren.

   Mit `difflib.SequenceMatcher` (autojunk=False) liegen 13.915 von 29.314 Bytes in gleichen
   Bloecken (47,5 %), und zwar an denselben Versaetzen: 2.055 B bei 1033, 2.053 B bei 20.109
   (neu 20.121), 746 B bei 14, 292 B bei 3336. Die Abweichungen sitzen als viele kleine Luecken
   von 1-8 Bytes dazwischen. Gedeutet: die Blockstruktur des Weltdaten-Containers ist zwischen
   zwei unabhaengig erzeugten Spielen derselben Stelle gleich, die Werte darin werden pro Spiel
   neu belegt. Ein 12-Byte-Versatz (20.109 -> 20.121) zeigt zusaetzlich eine Einfuegung.
3. **Partyzustand**: `D3.Party.ScreenStatus`/`LockReasons` auswerten, um den Unterschied zwischen
   privatem Spiel und öffentlicher Gruppe im Protokoll zu benennen.

## 6. Reproduktion

Das Hilfsskript liegt nicht im Repo, sondern unter
`~/.hermes/cache/scratch/d3_capture_on.sh` (es setzt die Capability, legt die lokale CA in den
System-Speicher, prueft `/etc/hosts`, setzt die iptables-Regel und startet den Proxy):

```bash
sudo bash ~/.hermes/cache/scratch/d3_capture_on.sh     # einschalten
./Diablo\ III/x64/Diablo\ III64.exe.orig -launch       # einloggen, Spiel betreten
sudo bash ~/.hermes/cache/scratch/d3_capture_on.sh --off   # alles zuruecknehmen
```

Ohne das Skript genuegen: `[Proxy]` in `config.ini` (Ports 443/1119/1120, `CertificateNames`,
`CaptureDirectory`), `setcap cap_net_bind_service=+ep Blizzless`, die CA im System-Speicher und
die Regel `iptables -t nat -A D3PROXY -p tcp --dport 1119 ! -d 127.0.0.0/8 -m owner ! --uid-owner 0
-j REDIRECT --to-ports 1120`, eingehängt in `OUTPUT`. Der Proxy muss als root laufen, sonst leitet
die Regel seine eigene Verbindung zum Spielserver wieder auf ihn selbst um.

Jeder Start legt ein eigenes Verzeichnis `run-<zeitstempel>` unter `[Proxy] CaptureDirectory` an,
darin `capture.log` und die Rohdumps `connNNN-<kanal>-{c2s,s2c}.bin`. Ohne diese Trennung wuerde ein
zweiter Lauf die Dumps des ersten ueberschreiben, weil sie nur nach Verbindungsnummer benannt sind. Die Dumps zerlegt `tools/parse_gs_capture.py`
in Rahmen und entpackt die `e0`-Nutzlast:

```bash
python3 tools/parse_gs_capture.py captures/conn003-gs-s2c.bin
python3 tools/parse_gs_capture.py captures/conn003-gs-s2c.bin --dump 1   # Weltdaten
```

## Was der echte Dienst zusaetzlich tut (Stand Mitschnitt 2026-11-29)

Die Aufzeichnung des ersten Akts enthaelt neun Kennungen, fuer die dieser Server keine
Nachrichtenklasse hat. Sie sind **serverseitig** (s2c), der Client schickt sie nie — der
Emulator verpasst beim Empfangen also nichts, er sendet an diesen Stellen weniger oder
anders als der echte Dienst:

| Kennung | Anzahl | Groessen        | Verhalten                          |
|---------|--------|-----------------|------------------------------------|
| 777     | 6      | 24–194 B        | nur beim Laufen                    |
| 778     | 7      | 41–111 B        | nur beim Laufen                    |
| 649     | 3      | 23–242 B        | nur beim Laufen                    |
| 651     | 1      | 29 B            | nur beim Laufen                    |
| 905     | 1      | 44 B            | nur beim Laufen                    |
| 907     | 2      | 179–264 B       | nur beim Laufen                    |
| 587     | 4      | 28–194 B        | 3 von 4 beim Laufen, eine beim Start |
| 648     | 1      | 753 B           | im Stand                           |
| 841     | 1      | 60 B            | im Stand, beim Betreten            |

"Beim Laufen" heisst: im Zeitfenster einer Client-Nachricht 135 (`ACDClientTranslateMessage`),
die der Client ausschliesslich beim Bewegen schickt. `tools/split_capture.py` leitet die
Fenster daraus ab und schreibt die Einordnung in `unknown_opcodes.txt`.

Bekannte Abweichung: der echte Dienst quittiert jede Bewegungsmeldung des Clients mit einer
Nachricht aus der 777/778-Familie. Dieser Server antwortet nur mit `ACDTranslateSyncMessage`,
und nur wenn die gemeldete Position um mehr als 300 Einheiten abweicht
(`Player.cs`, `OnPlayerMovement`). Das Layout von 777/778 ist nicht bekannt — aus dem Client
laesst es sich nicht holen: die Namenstabelle im `.rdata` (315 Eintraege, z. B.
`ACDClientTranslateMessage` @ `0x1410bb078`) haengt an Datensaetzen ohne Zahlenfeld, und auf
diese Datensaetze zeigt kein Code. Die Kennung entsteht dort als Konstante im Code.

Namenlos, aber nicht bedeutungslos: `GameMessage.UnknownOpcodeCounts` zaehlt zur Laufzeit jede
Kennung ohne Nachrichtenklasse, damit sichtbar bleibt, ob der Client doch etwas schickt, das
hier fehlt.
