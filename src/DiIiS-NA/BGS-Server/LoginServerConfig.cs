using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Threading.Tasks;

namespace DiIiS_NA.LoginServer
{
	public sealed class LoginServerConfig : Core.Config.Config
	{
		public bool Enabled
		{
			get => GetBoolean(nameof(Enabled), true);
			set => Set(nameof(Enabled), value);
		}

		public string BindIP
		{
			get => GetString(nameof(BindIP), "127.0.0.1");
			set => Set(nameof(BindIP), value);
		}

		public int WebPort
		{
			get => GetInt(nameof(WebPort), 9000);
			set => Set(nameof(WebPort), value);
		}

		public int Port
		{
			get => GetInt(nameof(Port), 1119);
			set => Set(nameof(Port), value);
		}

		[Obsolete]
		public string BindIPv6
		{
			get => GetString(nameof(BindIPv6), "::1");
			set => Set(nameof(BindIPv6), value);
		}

		/// <summary>
		/// Whether Motd should be displayed on login.
		/// </summary>
		public bool MotdEnabled
		{
			get => GetBoolean(nameof(MotdEnabled), true);
			set => Set(nameof(MotdEnabled), value);
		}

		/// <summary>
		/// Meldet dem Client <c>OnlineService.FreeToPlay</c>. Der echte Dienst sendet den Schluessel
		/// gar nicht (im Mitschnitt nachgemessen); eingeschaltet schaltet der Client auf die
		/// Free-to-Play-Variante mit Platin-Shop um. Aus lassen heisst: Schluessel weglassen.
		/// </summary>
		public bool FreeToPlay
		{
			get => GetBoolean(nameof(FreeToPlay), false);
			set => Set(nameof(FreeToPlay), value);
		}

		/// <summary>
		/// Meldet die Schwierigkeits-Freischaltungen (Meister, Qual, Qual 7+) im Konto-Flags-Feld.
		/// Der Client sperrt die Auswahl ohnehin nicht danach -- im Test gemessen: mit geloeschten
		/// Bits blieben alle Stufen waehlbar. Der Schalter ist deshalb nur fuer die Anzeige und um
		/// den Zustand echter Konten nachzustellen.
		/// </summary>
		public bool UnlockDifficultyLevels
		{
			get => GetBoolean(nameof(UnlockDifficultyLevels), true);
			set => Set(nameof(UnlockDifficultyLevels), value);
		}

		/// <summary>
		/// Schreibt die Login-Antwort als Rohbytes nach logs/logon_answer-*.bin. Damit laesst sich
		/// Feld fuer Feld gegen die aufgezeichnete Antwort des echten Dienstes vergleichen, statt
		/// aus dem Clientverhalten zu raten.
		/// </summary>
		public bool DumpLogonAnswer
		{
			get => GetBoolean(nameof(DumpLogonAnswer), false);
			set => Set(nameof(DumpLogonAnswer), value);
		}
		
		/// <summary>
		///	Motd text
		/// </summary>
		public string Motd
		{
			get => GetString(nameof(Motd),
				$"Welcome to Blizzless Server Build {Program.BUILD} - Stage: {Program.STAGE} [{Program.TypeBuild}]!");
			set => Set(nameof(Motd), value);
		}

		/// <summary>
		/// Extra DNS names or IP addresses the login certificate should be valid for, comma separated.
		/// Allows a patched client pointing at an arbitrary address to accept the server's certificate.
		/// </summary>
		public string CertificateNames
		{
			get => GetString(nameof(CertificateNames), string.Empty);
			set => Set(nameof(CertificateNames), value);
		}

		public static readonly LoginServerConfig Instance = new();

		private LoginServerConfig() : base("Battle-Server")
		{
		}
	}
}
