using DiIiS_NA.Core.Logging;
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;

namespace DiIiS_NA.GameServer.MessageSystem
{
	public abstract class GameMessage
	{
		protected static readonly Logger Logger = LogManager.CreateLogger();

		private static readonly Dictionary<Opcodes, Type> MessageTypes = new Dictionary<Opcodes, Type>();
		private static readonly Dictionary<Opcodes, Consumers> MessageConsumers = new Dictionary<Opcodes, Consumers>();

		// Kennungen, die der Client schickt und fuer die es hier keine Nachrichtenklasse gibt.
		private static readonly ConcurrentDictionary<int, int> UnknownOpcodes = new ConcurrentDictionary<int, int>();

		static GameMessage()
		{
			foreach (var type in Assembly.GetExecutingAssembly().GetTypes())
			{
				if (!type.IsSubclassOf(typeof(GameMessage))) continue;

				var attributes = (MessageAttribute[])type.GetCustomAttributes(typeof(MessageAttribute), true);
				if (attributes.Length == 0) continue;
				foreach (MessageAttribute attribute in attributes)
				{
					foreach (var opcode in attribute.Opcodes)
					{
						if (MessageTypes.ContainsKey(opcode))
						{
							Logger.Fatal("Duplicate opcode detected: {0}", opcode.ToString());
						}
						else
						{
							MessageTypes.Add(opcode, type);
							MessageConsumers.Add(opcode, attribute.Consumer);
						}
					}
				}
			}
		}

		public static T Allocate<T>(Opcodes opcode) where T : GameMessage
		{
			if (!MessageTypes.ContainsKey(opcode))
			{
				Logger.Debug("Unimplemented message: " + opcode.ToString());
				return null;
			}

			var ctorWithParameterExists = MessageTypes[opcode].GetConstructor(new[] { typeof(Opcodes) }) != null;
			var msg = (T)Activator.CreateInstance(MessageTypes[opcode], ctorWithParameterExists ? new object[] { opcode } : null);

			msg.Id = (int)opcode;
			msg.Consumer = MessageConsumers[opcode];
			return msg;
		}

		public static GameMessage ParseMessage(GameBitBuffer buffer)
		{
			int id = buffer.ReadInt(10);
			var msg = Allocate<GameMessage>((Opcodes)id);
			if (msg == null)
			{
				// Der Client schickt je nach Situation auch Kennungen, die diese Tabelle nicht kennt.
				// Bekannt sind das aus dem Mitschnitt 587, 648, 649, 651, 777, 778, 841, 905 und 907.
				// Jede nur einmal melden, sonst ueberflutet eine Bewegungsnachricht das Log; die Zahl
				// bleibt abrufbar, damit sichtbar ist, was dem Server fehlt.
				var first = !UnknownOpcodes.ContainsKey(id);
				UnknownOpcodes.AddOrUpdate(id, 1, (_, seen) => seen + 1);
				if (first)
					Logger.Warn("Received opcode {0} with no message class; counting it and dropping the rest of its packet.", id);
				return null;
			}

			msg.Id = id;
			msg.Parse(buffer);
			return msg;
		}

		/// <summary>Kennungen ohne Nachrichtenklasse mit ihrer Anzahl, seit der Server laeuft.</summary>
		public static IReadOnlyDictionary<int, int> UnknownOpcodeCounts => UnknownOpcodes;

		protected GameMessage() 
		{
			if (this is Message.Definitions.Encounter.BossEncounterMessage)
				(this as Message.Definitions.Encounter.BossEncounterMessage).Id = 295;
			//UIElementMessage
		}

		protected GameMessage(int id)
		{
			Id = id;
		}

		protected GameMessage(Opcodes opcode)
		{
			Id = (int)opcode;
		}

		public int Id { get; set; }
		public Consumers Consumer { get; set; }

		public abstract void Parse(GameBitBuffer buffer);
		public abstract void Encode(GameBitBuffer buffer);
		public abstract void AsText(StringBuilder b, int pad);

		public string AsText()
		{
			var builder = new StringBuilder();
			builder.AppendLine("GameMessage(0x" + Id.ToString("X4") + ") - Opcode - " + Id);
			AsText(builder, 0);
			return builder.ToString();
		}
	}
}
