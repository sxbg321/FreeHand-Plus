using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;
using System.Threading.Tasks;
using System.Web;
using System.Web.Script.Serialization;
using Map = System.Collections.Generic.Dictionary<string, object>;

internal static class Data
{
    public static JavaScriptSerializer Json()
    {
        return new JavaScriptSerializer { MaxJsonLength = 100000000, RecursionLimit = 64 };
    }

    public static string Text(this Map data, string key, string fallback = "")
    {
        object value;
        return data.TryGetValue(key, out value) && value is string ? (string)value : fallback;
    }

    public static bool Flag(this Map data, string key, bool fallback = false)
    {
        object value;
        return data.TryGetValue(key, out value) && value is bool ? (bool)value : fallback;
    }

    public static int Count(this Map data, string key)
    {
        object value;
        if (data == null || !data.TryGetValue(key, out value) || value == null) return 0;
        try { return Convert.ToInt32(value); }
        catch { return 0; }
    }

    public static Map Read(string file)
    {
        if (!File.Exists(file)) return new Map();
        try
        {
            string raw = File.ReadAllText(file);
            if (String.IsNullOrWhiteSpace(raw) || raw.IndexOf('\0') >= 0) throw new ArgumentException();
            return Json().Deserialize<Map>(raw) ?? new Map();
        }
        catch (ArgumentException) { return RecoverCorrupt(file); }
        catch (InvalidOperationException) { return RecoverCorrupt(file); }
    }

    private static Map RecoverCorrupt(string file)
    {
        // Recover cleanly if power loss or crash left truncated/NUL-byte JSON in desktop state files.
        try { File.Copy(file, file + ".corrupt", true); File.Delete(file); } catch { }
        return new Map();
    }

    public static void Write(string file, Map data)
    {
        string json = Json().Serialize(data);
        byte[] bytes = Encoding.UTF8.GetBytes(json);
        if (bytes.Length > 96000000) throw new IOException("Draft backup exceeds 96 MB");
        string tmp = file + ".tmp";
        using (var fs = new FileStream(tmp, FileMode.Create, FileAccess.Write, FileShare.None))
        {
            fs.Write(bytes, 0, bytes.Length);
            fs.Flush(true);
        }
        if (File.Exists(file)) File.Replace(tmp, file, null);
        else File.Move(tmp, file);
    }

    // A late acknowledgement must never discard a newer draft for the same conversation.
    public static void Recovery(Map saved, Map changes, bool ack)
    {
        foreach (var pair in changes)
        {
            string key = pair.Key;
            if (key.Length > 200 || !(key.StartsWith("freehand.", StringComparison.Ordinal)
                || key == "folded" || key == "next" || key == "noside")) throw new ArgumentException();
            object previous;
            saved.TryGetValue(key, out previous);
            Map delta = pair.Value as Map;
            if (delta == null)
            {
                if (!ack) saved[key] = pair.Value;
                else if (Object.Equals(previous, pair.Value)) saved.Remove(key);
                continue;
            }
            if (ack && !(previous is Map)) continue;
            var entries = previous as Map ?? new Map();
            foreach (var entry in delta)
            {
                object old;
                if (!ack) entries[entry.Key] = entry.Value;
                else if (entries.TryGetValue(entry.Key, out old)
                    && Json().Serialize(old) == Json().Serialize(entry.Value)) entries.Remove(entry.Key);
            }
            if (entries.Count == 0) saved.Remove(key);
            else saved[key] = entries;
        }
    }
}

internal sealed class ServiceStatusException : HttpRequestException
{
    public HttpStatusCode StatusCode { get; private set; }
    public ServiceStatusException(HttpStatusCode status) : base("HTTP " + (int)status) { StatusCode = status; }
}

internal sealed class Service
{
    private static readonly HttpClient Client = new HttpClient(new HttpClientHandler {
        UseProxy = false, AllowAutoRedirect = false, UseCookies = false
    }) { Timeout = TimeSpan.FromSeconds(10) };
    public Uri Address { get; private set; }
    public bool Stale { get; private set; }
    public string Origin { get { return Address.GetLeftPart(UriPartial.Authority); } }

    public static Uri Validate(string input)
    {
        Uri url;
        if (!Uri.TryCreate(input, UriKind.Absolute, out url) || url.Scheme != "http" || url.Host != "127.0.0.1"
            || url.UserInfo != "" || url.AbsolutePath != "/" || url.Fragment != "" || url.Port <= 0
            || String.IsNullOrEmpty(HttpUtility.ParseQueryString(url.Query)["token"])) throw new InvalidDataException();
        return url;
    }

    public bool Trusted(string input)
    {
        Uri url;
        return Address != null && Uri.TryCreate(input, UriKind.Absolute, out url) && url.UserInfo == ""
            && url.GetLeftPart(UriPartial.Authority) == Origin && url.AbsolutePath == "/";
    }

    public void Start(string folder)
    {
        string python = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "python");
        var start = new ProcessStartInfo(Path.Combine(python, "agent.exe"), "-B -m freehand web --background") {
            UseShellExecute = false, WorkingDirectory = folder, CreateNoWindow = true, RedirectStandardOutput = true,
            RedirectStandardError = true, StandardOutputEncoding = Encoding.UTF8
        };
        var env = start.EnvironmentVariables;
        env["PYTHONUTF8"] = "1";
        var dirs = new List<string>((env["PATH"] ?? "").Split(';'));
        int index = dirs.FindIndex(d => d.TrimEnd('\\').EndsWith(@"\WindowsApps", StringComparison.OrdinalIgnoreCase));
        dirs.Insert(index < 0 ? dirs.Count : index, python);
        env["PATH"] = String.Join(";", dirs);
        using (var process = Process.Start(start))
        {
            var output = process.StandardOutput.ReadToEndAsync();
            process.BeginErrorReadLine();
            if (!process.WaitForExit(60000))
            {
                process.Kill();
                throw new TimeoutException();
            }
            // The CLI response contains a bearer token. Never include it in diagnostics.
            if (process.ExitCode != 0) throw new InvalidOperationException();
            var result = Data.Json().Deserialize<Map>(output.GetAwaiter().GetResult());
            Address = Validate(result.Text("url"));
            Stale = result.Flag("stale");
        }
    }

    public async Task<Map> Call(string path, object body = null)
    {
        using (var request = new HttpRequestMessage(body == null ? HttpMethod.Get : HttpMethod.Post, Origin + path))
        {
            string token = HttpUtility.ParseQueryString(Address.Query)["token"];
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
            if (body != null) request.Content = new StringContent(Data.Json().Serialize(body), Encoding.UTF8,
                                                                  "application/json");
            using (var response = await Client.SendAsync(request))
            {
                if (!response.IsSuccessStatusCode) throw new ServiceStatusException(response.StatusCode);
                return Data.Json().Deserialize<Map>(await response.Content.ReadAsStringAsync());
            }
        }
    }

    public async Task WaitExit(int timeoutMs)
    {
        if (Address == null) return;
        int waited = 0;
        while (waited < timeoutMs)
        {
            try { await Call("/api/ping"); }
            catch { return; }
            await Task.Delay(100);
            waited += 100;
        }
    }
}
