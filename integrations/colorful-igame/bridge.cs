using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.ServiceProcess;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using EasyPipes;
using iGameAPI.Contracts;
using iGameAPI.Contracts.LED;
using iGameCenter.Contracts.LED;

internal static class ColorfulIGameLightingBridge
{
    private const string InstallDir = @"C:\Program Files\iGameCenter";
    private const string PipeName = "iGameCenter.LEDService";
    private const string ServiceName = "iGameCenterService";
    private const string StatusDir = @"C:\ProgramData\KindleMonitor";
    private static readonly string GlobalConfig = Path.Combine(InstallDir, @"CCData\Configs\GlobalLightingConfig.json");
    private static readonly string ImmersiveExe = Path.Combine(InstallDir, @"iGameAPI\iGameAPI.LED.Immersive.exe");
    private static readonly string StatusFile = Path.Combine(StatusDir, "lighting-status.json");

    private sealed class StaticPreset
    {
        public int R;
        public int G;
        public int B;
        public int Brightness;
        public string Mode;
    }

    private static System.Reflection.Assembly ResolveAssembly(object sender, ResolveEventArgs args)
    {
        var name = new System.Reflection.AssemblyName(args.Name).Name + ".dll";
        foreach (var dir in new[] { InstallDir, Path.Combine(InstallDir, "iGameAPI") })
        {
            var path = Path.Combine(dir, name);
            if (File.Exists(path)) return System.Reflection.Assembly.LoadFrom(path);
        }
        return null;
    }

    private static string Escape(string text)
    {
        if (text == null) return "";
        return text.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\r", "\\r").Replace("\n", "\\n");
    }

    private static double UnixTime()
    {
        return (DateTime.UtcNow - new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc)).TotalSeconds;
    }

    private static void WriteStatus(string state, bool ok, string mode, string error, int result, StaticPreset preset)
    {
        try
        {
            Directory.CreateDirectory(StatusDir);
            var color = preset == null ? "null" : "[" + preset.R + "," + preset.G + "," + preset.B + "]";
            var brightness = preset == null ? "null" : preset.Brightness.ToString();
            var json = "{\"timestamp\":" + UnixTime().ToString("F3", System.Globalization.CultureInfo.InvariantCulture) +
                       ",\"state\":\"" + Escape(state) + "\",\"ok\":" + (ok ? "true" : "false") +
                       ",\"mode\":\"" + Escape(mode) + "\",\"error\":\"" + Escape(error) +
                       "\",\"result\":" + result + ",\"brightness\":" + brightness + ",\"color\":" + color + "}";
            var temporary = StatusFile + ".new";
            File.WriteAllText(temporary, json, new UTF8Encoding(false));
            if (File.Exists(StatusFile)) File.Delete(StatusFile);
            File.Move(temporary, StatusFile);
        }
        catch { }
    }

    private static bool TryReadCurrentPreset(out StaticPreset preset)
    {
        preset = null;
        try
        {
            var json = File.ReadAllText(GlobalConfig);
            var bri = Regex.Match(json, "\\\"Bri\\\"\\s*:\\s*(\\d+)");
            var color = Regex.Match(json, "\\\"Static\\\"\\s*:\\s*\\{\\s*\\\"R\\\"\\s*:\\s*(\\d+)\\s*,\\s*\\\"G\\\"\\s*:\\s*(\\d+)\\s*,\\s*\\\"B\\\"\\s*:\\s*(\\d+)");
            var effect = Regex.Match(json, "\\\"SelectEffect\\\"\\s*:\\s*(\\d+)");
            int brightness, r, g, b, selected;
            if (!bri.Success || !color.Success ||
                !int.TryParse(bri.Groups[1].Value, out brightness) ||
                !int.TryParse(color.Groups[1].Value, out r) ||
                !int.TryParse(color.Groups[2].Value, out g) ||
                !int.TryParse(color.Groups[3].Value, out b)) return false;
            selected = -1;
            if (effect.Success) int.TryParse(effect.Groups[1].Value, out selected);
            preset = new StaticPreset
            {
                R = Math.Max(0, Math.Min(255, r)),
                G = Math.Max(0, Math.Min(255, g)),
                B = Math.Max(0, Math.Min(255, b)),
                Brightness = Math.Max(0, Math.Min(255, brightness)),
                Mode = selected == 1 ? "constant" : selected == 9 ? "immersive" : "unknown"
            };
            return true;
        }
        catch { return false; }
    }

    private static bool LedPipeExists()
    {
        try
        {
            return Directory.GetFiles(@"\\.\pipe\").Any(path => path.EndsWith(PipeName, StringComparison.OrdinalIgnoreCase));
        }
        catch { return false; }
    }

    private static bool RestartLedService()
    {
        try
        {
            using (var service = new ServiceController(ServiceName))
            {
                service.Refresh();
                if (service.Status != ServiceControllerStatus.Stopped && service.Status != ServiceControllerStatus.StopPending)
                    service.Stop();
                service.WaitForStatus(ServiceControllerStatus.Stopped, TimeSpan.FromSeconds(15));
                service.Start();
                service.WaitForStatus(ServiceControllerStatus.Running, TimeSpan.FromSeconds(15));
            }
            for (var i = 0; i < 40; i++)
            {
                if (LedPipeExists()) return true;
                Thread.Sleep(250);
            }
        }
        catch { }
        return LedPipeExists();
    }

    private static bool EnsureLedPipe()
    {
        return LedPipeExists() || RestartLedService();
    }

    private static void StopImmersiveProcess()
    {
        foreach (var process in Process.GetProcessesByName("iGameAPI.LED.Immersive"))
        {
            try
            {
                process.Kill();
                process.WaitForExit(3000);
            }
            catch { }
            finally { process.Dispose(); }
        }
    }

    private static bool StartImmersiveProcess()
    {
        if (Process.GetProcessesByName("iGameAPI.LED.Immersive").Length > 0) return true;
        try
        {
            var info = new ProcessStartInfo
            {
                FileName = ImmersiveExe,
                WorkingDirectory = Path.GetDirectoryName(ImmersiveExe),
                UseShellExecute = false,
                CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden
            };
            Process.Start(info);
            for (var i = 0; i < 20; i++)
            {
                if (Process.GetProcessesByName("iGameAPI.LED.Immersive").Length > 0) return true;
                Thread.Sleep(100);
            }
        }
        catch { }
        return false;
    }

    private static iGameEasyCalc_LEDParameter MakeParameter(iGameEasyCalc_LEDType effect, StaticPreset preset)
    {
        var parameter = new iGameEasyCalc_LEDParameter(0);
        parameter.LEDType = effect;
        parameter.Color = new RGB { R = (byte)preset.R, G = (byte)preset.G, B = (byte)preset.B };
        parameter.Brightness = preset.Brightness;
        parameter.Sensitivity = 137;
        parameter.Speed = 2;
        parameter.LEDCount = 100;
        parameter.FPS = 30;
        parameter.Direction = 0;
        return parameter;
    }

    private static int Run(string[] args)
    {
        var command = args.Length == 0 ? "status" : args[0].ToLowerInvariant();
        StaticPreset preset;
        if (!TryReadCurrentPreset(out preset))
        {
            WriteStatus("complete", false, command, "preset_read_failed", 6, null);
            return 6;
        }
        WriteStatus("running", false, command, "", -1, preset);
        if (command != "status" && command != "constant" && command != "immersive")
        {
            WriteStatus("complete", false, command, "unknown_command", 2, preset);
            return 2;
        }
        if (command == "constant") StopImmersiveProcess();
        if (!EnsureLedPipe())
        {
            WriteStatus("complete", false, command, "led_service_recovery_failed", 7, preset);
            return 7;
        }
        if (command == "immersive" && !StartImmersiveProcess())
        {
            WriteStatus("complete", false, command, "immersive_process_start_failed", 8, preset);
            return 8;
        }
        if (command == "immersive") Thread.Sleep(500);

        Client client = null;
        try
        {
            client = new Client(PipeName);
            if (!client.Connect(false))
            {
                WriteStatus("complete", false, command, "pipe_connect_failed", 3, preset);
                return 3;
            }
            var service = client.GetServiceProxy<ILEDAPIService>();
            if (command == "status")
            {
                WriteStatus("complete", true, preset.Mode, "", 0, preset);
                return 0;
            }
            var effect = command == "constant" ? iGameEasyCalc_LEDType.Static : iGameEasyCalc_LEDType.ImmersiveGameplay;
            if (command == "constant") service.StopSpaceCalc();
            var result = service.SetAtmosSyncLightingEffect(MakeParameter(effect, preset));
            var ok = result == iGameAPI_Result.Success;
            WriteStatus("complete", ok, command, ok ? "" : "igame_result", (int)result, preset);
            return ok ? 0 : 4;
        }
        catch (Exception ex)
        {
            WriteStatus("complete", false, command, ex.GetType().Name + ": " + ex.Message, 5, preset);
            return 5;
        }
        finally
        {
            if (client != null)
            {
                try { client.Disconnect(false); }
                catch { }
            }
        }
    }

    private static int Main(string[] args)
    {
        AppDomain.CurrentDomain.AssemblyResolve += ResolveAssembly;
        return Run(args);
    }
}
