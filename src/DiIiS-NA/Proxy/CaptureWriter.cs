using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;

namespace DiIiS_NA.Proxy
{
	/// <summary>
	/// Writes everything the proxy sees. Every connection produces two raw dumps (client to server
	/// and server to client) that can be replayed with any protobuf/HTTP tool, plus one readable log
	/// with timestamps, sizes and a hex/ascii preview per chunk.
	/// </summary>
	internal sealed class CaptureWriter : IDisposable
	{
		private readonly object _sync = new();
		private readonly string _directory;
		private readonly StreamWriter _log;
		private readonly int _previewBytes;
		private readonly string _pausePath;
		private readonly string _messagesDirectory;
		private readonly Dictionary<string, StreamWriter> _messageWriters = new();
		private readonly Dictionary<string, List<byte>> _pending = new();
		private readonly Dictionary<int, UnknownOpcode> _unknown = new();

		private sealed class UnknownOpcode
		{
			public int Count;
			public readonly Dictionary<int, int> Sizes = new();
			public readonly HashSet<string> Directions = new();
			public DateTime First;
			public DateTime Last;
			public byte[] Sample;
		}
		private const int MaxFrameBytes = 4 * 1024 * 1024;
		private int _connectionCounter;
		private bool _paused;
		private DateTime _pauseChecked = DateTime.MinValue;

		public CaptureWriter(string directory, int previewBytes)
		{
			var root = Path.GetFullPath(string.IsNullOrWhiteSpace(directory) ? "captures" : directory);

			// Every start gets its own directory. The dumps are named after the connection number, so
			// without this a second run would silently overwrite the dumps of the first one.
			_directory = Path.Combine(root, $"run-{DateTime.Now:yyyyMMdd-HHmmss}");
			Directory.CreateDirectory(_directory);
			_previewBytes = Math.Max(64, previewBytes);

			var path = Path.Combine(_directory, "capture.log");
			_log = new StreamWriter(new FileStream(path, FileMode.Append, FileAccess.Write, FileShare.Read))
			{
				AutoFlush = true
			};
			LogPath = path;

			// Anhalten ohne die Verbindung zu kappen: solange diese Datei existiert, wird nichts
			// geschrieben, die Weiterleitung laeuft unveraendert weiter. Ein Proxy-Neustart wuerde
			// die laufende Spielverbindung beenden, deshalb der Umweg ueber eine Markierungsdatei.
			_pausePath = Path.Combine(_directory, ".paused");
			_messagesDirectory = Path.Combine(_directory, "messages");
		}

		public string LogPath { get; }

		public string PausePath => _pausePath;

		/// <summary>Prueft hoechstens zweimal je Sekunde, ob die Markierungsdatei existiert.</summary>
		private bool IsPaused()
		{
			var now = DateTime.UtcNow;
			if ((now - _pauseChecked).TotalMilliseconds < 500)
				return _paused;

			_pauseChecked = now;
			var paused = File.Exists(_pausePath);
			if (paused != _paused)
			{
				_paused = paused;
				Note(paused
					? "== Aufzeichnung angehalten (Weiterleitung laeuft)"
					: "== Aufzeichnung fortgesetzt");
			}
			return _paused;
		}

		public void Note(string text)
		{
			lock (_sync)
				_log.WriteLine($"[{DateTime.Now:HH:mm:ss.fff}] {text}");
		}

		/// <summary>Opens the raw dumps of one connection.</summary>
		public ConnectionCapture OpenConnection(string endpoint, string remote)
		{
			var number = System.Threading.Interlocked.Increment(ref _connectionCounter);
			var name = $"conn{number:000}-{endpoint}";
			Note($"== {name} opened by {remote}");

			return new ConnectionCapture(
				name,
				Path.Combine(_directory, name + "-c2s.bin"),
				Path.Combine(_directory, name + "-s2c.bin"),
				this);
		}

		internal void Write(ConnectionCapture connection, bool fromClient, byte[] data, int length, int totalForDirection)
		{
			if (IsPaused())
				return;

			connection.Dump(fromClient, data, length);
			SplitByMessageType(connection, fromClient, data, length);

			var direction = fromClient ? "C->S" : "S->C";
			var preview = Math.Min(length, _previewBytes);
			var head = Encoding.ASCII.GetString(data, 0, preview)
				.Replace("\r", "\\r").Replace("\n", "\\n");
			var hex = BitConverter.ToString(data, 0, Math.Min(preview, 128)).Replace("-", " ");

			lock (_sync)
			{
				_log.WriteLine($"[{DateTime.Now:HH:mm:ss.fff}] {connection.Name} {direction} {length} bytes (total {totalForDirection})");
				_log.WriteLine($"    ascii: {head}");
				_log.WriteLine($"    hex  : {hex}{(length > 128 ? " ..." : "")}");
			}

			InspectForGameServerAddress(data, length);
		}

		/// <summary>
		/// Schreibt jede Spielnachricht zusaetzlich in eine Datei je Typ (`messages/0135_Name.log`).
		/// Die Rohdumps bleiben bestehen, damit alte Werkzeuge weiter funktionieren; die Aufteilung
		/// ist nur eine Leshilfe. Getrennt wird am Rahmenkopf [Flag 1B][Laenge 3B], und die Kennung
		/// steht wie im Spiel in den ersten 10 Bit der Nutzlast (LSB-first je Byte).
		/// </summary>
		private void SplitByMessageType(ConnectionCapture connection, bool fromClient, byte[] data, int length)
		{
			var key = connection.Name + (fromClient ? "/c2s" : "/s2c");
			if (!_pending.TryGetValue(key, out var buffer))
			{
				buffer = new List<byte>(length + 64);
				_pending[key] = buffer;
			}
			buffer.AddRange(new ArraySegment<byte>(data, 0, length));

			var consumed = 0;
			while (buffer.Count - consumed >= 4)
			{
				var flags = buffer[consumed];
				var frameLength = (buffer[consumed + 1] << 16) | (buffer[consumed + 2] << 8) | buffer[consumed + 3];
				if (frameLength < 4 || frameLength > MaxFrameBytes)
				{
					// Unbekannter Zustand: Puffer verwerfen, statt dauerhaft falsch zu trennen.
					buffer.Clear();
					return;
				}
				if (buffer.Count - consumed < frameLength)
					break;

				// Der Server traegt Spielnachrichten unter 0xC0, der Client unter 0x00. Die
				// Handshake-Rahmen des Servers (0x00) tragen keine Kennung und bleiben aussen vor.
				var isGameMessage = fromClient ? flags == 0x00 : flags == 0xC0;
				if (isGameMessage && frameLength >= 14) // 4 Kopf + mind. 10 Nutzlast
				{
					var payload = new byte[frameLength - 4];
					buffer.CopyTo(consumed + 4, payload, 0, payload.Length);
					WriteSplitMessage(connection, fromClient, payload);
				}
				consumed += frameLength;
			}

			if (consumed > 0)
				buffer.RemoveRange(0, consumed);
		}

		private void WriteSplitMessage(ConnectionCapture connection, bool fromClient, byte[] payload)
		{
			var id = ReadInt10(payload, 0, 10);
			var name = MessageName(id);
			var file = $"{id:0000}_{Sanitize(name)}.log";

			if (char.IsDigit(name[0]))
				NoteUnknownOpcode(id, fromClient, payload);

			lock (_sync)
			{
				if (!_messageWriters.TryGetValue(file, out var writer))
				{
					Directory.CreateDirectory(_messagesDirectory);
					writer = new StreamWriter(new FileStream(
						Path.Combine(_messagesDirectory, file), FileMode.Append, FileAccess.Write, FileShare.Read, 1))
					{
						AutoFlush = true
					};
					_messageWriters[file] = writer;
				}

				var hex = BitConverter.ToString(payload).Replace("-", " ");
				writer.WriteLine(
					$"{DateTime.Now:HH:mm:ss.fff}  {(fromClient ? "c2s" : "s2c")}  {connection.Name}  {payload.Length,5} B  {hex}");
			}
		}

		/// <summary>
		/// Kennungen ohne Eintrag in Opcodes.cs sammeln. Sie sind die Kandidaten fuer die
		/// Binaeranalyse; die Notiz nennt Haeufigkeit, Groessen, Richtung, Zeitraum und ein
		/// Beispiel, damit sich der Fund spaeter eindeutig wiederfinden laesst.
		/// </summary>
		private void NoteUnknownOpcode(int id, bool fromClient, byte[] payload)
		{
			lock (_sync)
			{
				if (!_unknown.TryGetValue(id, out var entry))
				{
					entry = new UnknownOpcode { First = DateTime.Now, Sample = payload };
					_unknown[id] = entry;
				}
				entry.Count++;
				entry.Last = DateTime.Now;
				entry.Directions.Add(fromClient ? "c2s" : "s2c");
				entry.Sizes.TryGetValue(payload.Length, out var seen);
				entry.Sizes[payload.Length] = seen + 1;

				// Bei einer neuen Kennung sofort notieren, damit die Liste auch waehrend des
				// Laufs vollstaendig ist; sonst nur, wenn eine Groesse dazukommt.
				if (entry.Count == 1 || seen == 0)
					WriteUnknownSummary();
			}
		}

		private void WriteUnknownSummary()
		{
			try
			{
				Directory.CreateDirectory(_messagesDirectory);
				using var writer = new StreamWriter(new FileStream(
					Path.Combine(_messagesDirectory, "unknown_opcodes.txt"),
					FileMode.Create, FileAccess.Write, FileShare.Read, 1));
				writer.WriteLine($"# Kennungen ohne Eintrag in Opcodes.cs - Stand {DateTime.Now:yyyy-MM-dd HH:mm:ss}");
				writer.WriteLine("# Je Kennung: Anzahl, Richtung, Groessen, Zeitraum, Beispiel-Nutzlast.");
				writer.WriteLine("# Name nach der Analyse ersetzen; die letzte Zeile passt so in die Tabelle.");
				foreach (var pair in _unknown.OrderBy(p => p.Key))
				{
					var entry = pair.Value;
					var sizes = string.Join(", ", entry.Sizes
						.OrderByDescending(size => size.Value)
						.Select(size => $"{size.Key}B x{size.Value}"));
					var directions = string.Join("/", entry.Directions.OrderBy(d => d));
					writer.WriteLine();
					writer.WriteLine($"{pair.Key}  {entry.Count}x  {directions}  {sizes}  {entry.First:HH:mm:ss}..{entry.Last:HH:mm:ss}");
					writer.WriteLine($"    Beispiel: {BitConverter.ToString(entry.Sample).Replace("-", " ")}");
					writer.WriteLine($"    -> Opcodes.cs:  Unknown{pair.Key} = {pair.Key},");
				}
			}
			catch (Exception ex)
			{
				Note($"== unknown_opcodes.txt nicht schreibbar: {ex.Message}");
			}
		}

		/// <summary>Gegenstueck zu GameBitBuffer.ReadInt: 10 Bit, LSB-first je Byte.</summary>
		private static int ReadInt10(byte[] data, int offset, int length)
		{
			var result = 0;
			var pos = 0;
			while (length > 0)
			{
				var off = pos & 7;
				var count = Math.Min(8 - off, length);
				var mask = (1 << count) - 1;
				var bits = data[offset + (pos >> 3)] >> off;
				result |= (bits & mask) << (length - count);
				length -= count;
				pos += count;
			}
			return result;
		}

		private static string MessageName(int id)
		{
			var opcode = (DiIiS_NA.GameServer.MessageSystem.Opcodes)id;
			return Enum.IsDefined(typeof(DiIiS_NA.GameServer.MessageSystem.Opcodes), opcode)
				? opcode.ToString()
				: id.ToString();
		}

		private static string Sanitize(string name)
		{
			var cleaned = new string(name.Select(c => char.IsLetterOrDigit(c) ? c : '_').ToArray()).Trim('_');
			return cleaned.Length == 0 ? "unbenannt" : cleaned;
		}

		/// <summary>
		/// Looks for a Battle.net or IP:port address in the captured bytes; that is the game server
		/// address the client is told to use, and the one that has to be redirected to capture play.
		/// </summary>
		private void InspectForGameServerAddress(byte[] data, int length)
		{
			var text = Encoding.ASCII.GetString(data, 0, length);
			var match = System.Text.RegularExpressions.Regex.Match(
				text,
				@"((?:[a-z0-9][a-z0-9\-]*\.)+(?:battle\.net|blizzard\.com)|(?:\d{1,3}\.){3}\d{1,3})[^\x20-\x7e]{0,3}?(\d{2,5})",
				System.Text.RegularExpressions.RegexOptions.IgnoreCase);

			if (!match.Success) return;

			var address = $"{match.Groups[1].Value}:{match.Groups[2].Value}";
			if (_seenAddresses.Add(address))
				Note($"    !! possible game server address in stream: {address} " +
				     "(redirect that name to [Proxy] ListenIP:GameServerPort and add it to CertificateNames)");
		}

		private readonly HashSet<string> _seenAddresses = new();

		public void Dispose()
		{
			lock (_sync)
			{
				foreach (var writer in _messageWriters.Values)
				{
					writer.Flush();
					writer.Dispose();
				}
				_messageWriters.Clear();

				_log.Flush();
				_log.Dispose();
			}
		}
	}

	internal sealed class ConnectionCapture
	{
		private readonly FileStream _clientToServer;
		private readonly FileStream _serverToClient;
		private readonly CaptureWriter _owner;
		private readonly object _sync = new();
		private int _clientBytes;
		private int _serverBytes;

		public ConnectionCapture(string name, string clientToServerPath, string serverToClientPath, CaptureWriter owner)
		{
			Name = name;
			_owner = owner;
			// Puffergroesse 1: eine Aufzeichnung muss waehrend des Laufs lesbar sein. Mit dem
			// Standardpuffer von 4096 B fehlen auf der Platte bis zu 4 KB je Richtung, und ein
			// Rahmen, der noch im Puffer liegt, sieht wie ein abgeschnittener Rahmen aus.
			_clientToServer = new FileStream(clientToServerPath, FileMode.Create, FileAccess.Write, FileShare.Read, 1);
			_serverToClient = new FileStream(serverToClientPath, FileMode.Create, FileAccess.Write, FileShare.Read, 1);
		}

		public string Name { get; }

		internal void Dump(bool fromClient, byte[] data, int length)
		{
			// FileStream is not thread safe, and a connection is fed from both directions. The pump
			// loops use one stream each, so this is a guard rather than a fix for an observed
			// corruption: a dump read while the session is still running only looks broken because
			// the buffered tail is missing.
			lock (_sync)
			{
				if (fromClient) _clientToServer.Write(data, 0, length);
				else _serverToClient.Write(data, 0, length);
			}
		}

		public void Record(bool fromClient, byte[] data, int length)
		{
			var total = fromClient
				? (_clientBytes += length)
				: (_serverBytes += length);

			_owner.Write(this, fromClient, data, length, total);
		}

		public void Flush()
		{
			_clientToServer.Flush();
			_serverToClient.Flush();
		}

		public void Finish()
		{
			Flush();
			_clientToServer.Dispose();
			_serverToClient.Dispose();
			_owner.Note($"== {Name} closed ({_clientBytes} bytes up, {_serverBytes} bytes down)");
		}
	}
}
