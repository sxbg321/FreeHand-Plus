using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using Map = System.Collections.Generic.Dictionary<string, object>;

internal sealed partial class Host
{
    private Process voice;
    private bool recording;

    [DllImport("winmm.dll")]
    private static extern uint waveInGetNumDevs();

    private void CancelVoice(bool recordingOnly = false)
    {
        if (voice == null || (recordingOnly && !recording)) return;
        var worker = voice;
        voice = null;
        try { if (!worker.HasExited) worker.Kill(); }
        catch (InvalidOperationException) { }
        catch (System.ComponentModel.Win32Exception) { worker.StandardInput.Close(); }
    }

    private async Task<object> Voice(string action)
    {
        string root = Path.Combine(Profile, "voice-zh-en-v2");
        string legacy = Path.Combine(Profile, "voice-zh-en-v1");
        if (action == "status")
        {
            bool ready = File.Exists(Path.Combine(root, "ready"));
            return new {
                ready = ready,
                partial = Directory.Exists(root),
                upgrade = !ready && Directory.Exists(legacy),
                microphone = waveInGetNumDevs() > 0
            };
        }
        if (action == "cancel") { CancelVoice(); return null; }
        if (action == "finish")
        {
            if (voice != null && recording && !voice.HasExited) voice.StandardInput.WriteLine("stop");
            return null;
        }
        if (action != "record" && action != "download" && action != "remove") throw new ArgumentException();
        if (action == "record" && (!ContainsFocus || Smoke != null)) return new { cancelled = true };
        if (voice != null || !Visible || WindowState == System.Windows.Forms.FormWindowState.Minimized)
            throw new InvalidOperationException();
        string python = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "python");
        string script = Path.Combine(python, "voice.py");
        var start = new ProcessStartInfo(Path.Combine(python, "agent.exe"), "-B \"" + script + "\" " + action) {
            UseShellExecute = false, WorkingDirectory = Profile, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true
        };
        using (var worker = Process.Start(start))
        {
            voice = worker;
            recording = action == "record";
            try
            {
                Map result = null;
                string line;
                while ((line = await worker.StandardOutput.ReadLineAsync()) != null)
                {
                    if (worker != voice || closing) return new { cancelled = true };
                    var update = Data.Json().Deserialize<Map>(line);
                    if (update.Flag("done") || update.ContainsKey("error")) result = update;
                    else if (service.Trusted(Core.Source))
                        Core.PostWebMessageAsJson(Data.Json().Serialize(new { command = "voice", value = update }));
                }
                await Task.Run(() => worker.WaitForExit());
                if (worker != voice) return new { cancelled = true };
                if (result == null) return new { error = "engine" };
                return result;
            }
            finally
            {
                if (worker == voice) CancelVoice();
            }
        }
    }
}
