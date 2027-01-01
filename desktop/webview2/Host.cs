using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Map = System.Collections.Generic.Dictionary<string, object>;
using Timer = System.Windows.Forms.Timer;

internal sealed partial class Host : Form
{
    private static readonly string Smoke = Environment.GetEnvironmentVariable("FREEHAND_WEBVIEW2_SMOKE");
    private static readonly string Profile = Environment.GetEnvironmentVariable("FREEHAND_DESKTOP_PROFILE")
        ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "FreeHand Plus");
    private static readonly string Settings = Path.Combine(Profile, "desktop.json");
    private static readonly string Recovery = Path.Combine(Profile, "draft-recovery.json");
    private readonly Map prefs = Data.Read(Settings);
    private readonly WebView2 browser = new WebView2 { Dock = DockStyle.Fill, Visible = false };
    private readonly Label loading = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter,
        Text = "FreeHand Plus\r\n\r\n正在连接本地服务…", ForeColor = Color.FromArgb(48, 56, 72) };
    private readonly Timer health = new Timer { Interval = 60000 };
    private readonly Timer deadline = new Timer { Interval = 80000 };
    private readonly Timer updates = new Timer { Interval = 15000 };
    private Service service = new Service();
    private CoreWebView2 Core { get { return browser.CoreWebView2; } }
    private string injection;
    private bool closing, quitting, connecting, checking, testingRestart;
    private int misses;
    private string Folder { get { return Directory.Exists(prefs.Text("folder")) ? prefs.Text("folder") : null; } }
    private string Tr(string en, string zh) { return prefs.Text("language", "zh") == "zh" ? zh : en; }

    [STAThread]
    public static int Main()
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
        bool created;
        using (var signal = new EventWaitHandle(false, EventResetMode.AutoReset,
            Smoke == null ? @"Local\FreeHandPlus.WebView2.Activate" : null, out created))
        {
            if (!created) { signal.Set(); return 0; }
            try
            {
                Directory.CreateDirectory(Profile);
                if (Smoke != null && (String.IsNullOrEmpty(Environment.GetEnvironmentVariable("FREEHAND_HOME"))
                    || String.IsNullOrEmpty(Environment.GetEnvironmentVariable("FREEHAND_DESKTOP_PROFILE"))))
                    return 1;
                using (var host = new Host())
                {
                    var handle = host.Handle;
                    var listener = ThreadPool.RegisterWaitForSingleObject(signal, (state, timeout) => {
                        try { host.BeginInvoke((Action)host.Reveal); } catch (InvalidOperationException) { }
                    }, null, -1, false);
                    Application.Run(host);
                    listener.Unregister(null);
                }
                return Environment.ExitCode;
            }
            catch (Exception error)
            {
                if (Smoke != null) Data.Write(Smoke, new Map { { "failure", error.GetType().Name } });
                else MessageBox.Show("无法打开本地应用配置。请检查目录权限和文件完整性。\n" + Profile, "FreeHand Plus");
                return 1;
            }
        }
    }

    private Host()
    {
        Text = "FreeHand Plus";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Color.White;
        MinimumSize = new Size(720, 490);
        Size = new Size(Math.Min(1320, Screen.PrimaryScreen.WorkingArea.Width),
                        Math.Min(860, Screen.PrimaryScreen.WorkingArea.Height));
        if (Smoke != null) { ShowInTaskbar = false; Opacity = 0; Environment.ExitCode = 1; }
        Controls.Add(browser);
        Controls.Add(loading);
        Shown += async (s, e) => await Startup();
        FormClosing += (s, e) => {
            if (closing) return;
            if (e.CloseReason == CloseReason.UserClosing)
            {
                if (tray.Visible && prefs.Flag("minimizeToTray", true))
                {
                    e.Cancel = true;
                    Hide();
                    return;
                }
                if (Smoke == null)
                {
                    e.Cancel = true;
                    var _ = RequestQuit();
                }
            }
        };
        VisibleChanged += (s, e) => { if (!Visible) CancelVoice(true); };
        Resize += (s, e) => { if (WindowState == FormWindowState.Minimized) CancelVoice(true); };
        FormClosed += (s, e) => {
            closing = true;
            CancelVoice();
            health.Dispose();
            updates.Dispose();
            deadline.Dispose();
            UnregisterHotKey(Handle, 1);
            UnregisterHotKey(Handle, 2);
            tray.Dispose();
        };
        Activated += (s, e) => { tray.Text = Text; unread = 0; };
        health.Tick += async (s, e) => await KeepAlive();
        deadline.Tick += (s, e) => Fail("Timeout");
        updates.Tick += async (s, e) => {
            updates.Interval = 21600000;
            if (prefs.Flag("autoCheckUpdates", true)) await CheckUpdates(false);
        };
    }

    private async Task Startup()
    {
        if (Smoke != null) deadline.Start();
        try
        {
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(Profile, "Browser"));
            await browser.EnsureCoreWebView2Async(env);
            Core.Settings.AreHostObjectsAllowed = false;
            Core.Settings.AreBrowserAcceleratorKeysEnabled = false;
            Core.Settings.IsPasswordAutosaveEnabled = false;
            Core.Settings.IsGeneralAutofillEnabled = false;
            Core.Settings.IsStatusBarEnabled = false;
            Core.NavigationStarting += (s, e) => {
                if (service.Trusted(e.Uri)) { CancelVoice(); return; }
                e.Cancel = true;
                if (e.IsUserInitiated && !e.IsRedirected) External(e.Uri);
            };
            Core.NewWindowRequested += (s, e) => {
                e.Handled = true;
                if (e.IsUserInitiated) External(e.Uri);
            };
            Core.LaunchingExternalUriScheme += (s, e) => e.Cancel = true;
            Core.PermissionRequested += (s, e) => {
                bool paste = service.Trusted(e.Uri) && e.IsUserInitiated
                    && e.PermissionKind == CoreWebView2PermissionKind.ClipboardRead;
                e.State = paste ? CoreWebView2PermissionState.Allow : CoreWebView2PermissionState.Deny;
            };
            Core.WebMessageReceived += OnMessage;
            Core.ProcessFailed += (s, e) => CancelVoice();
            Core.NavigationCompleted += async (s, e) => {
                if (closing || e.WebErrorStatus == CoreWebView2WebErrorStatus.OperationCanceled) return;
                if (!e.IsSuccess || !service.Trusted(Core.Source)) { Fail("Navigation"); return; }
                loading.Hide();
                browser.Show();
                browser.Focus();
                if (Smoke != null) await TestPage();
            };
            if (Smoke == null) { InitTray(); updates.Start(); }
            await Connect(false);
            health.Start();
        }
        catch (WebView2RuntimeNotFoundException)
        {
            if (Smoke == null && MessageBox.Show("需要 Microsoft Edge WebView2 运行时。打开微软官方下载页？",
                Text, MessageBoxButtons.YesNo) == DialogResult.Yes)
                External("https://developer.microsoft.com/microsoft-edge/webview2/");
            Quit();
        }
        catch (Exception ex) { Fail("Startup " + ex.GetType().Name); }
    }

    private void Fail(string reason)
    {
        if (closing) return;
        if (Smoke != null) Data.Write(Smoke, new Map { { "failure", reason } });
        else if (MessageBox.Show("工作台启动失败，请检查完整解压目录及 WebView2 运行时。\n" + reason,
            Text, MessageBoxButtons.RetryCancel, MessageBoxIcon.Warning) == DialogResult.Retry)
        {
            Application.Restart();
        }
        Quit();
    }

    private async Task Connect(bool stop)
    {
        if (connecting) throw new InvalidOperationException();
        connecting = true;
        try
        {
            string folder = Smoke != null ? Profile :
                Folder ?? Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            string hash = service.Trusted(Core.Source) ? new Uri(Core.Source).Fragment : "";
            if (stop)
            {
                await service.Call("/api/shutdown", new {});
                await Task.Delay(800);
            }
            var next = new Service();
            await Task.Run(() => next.Start(folder));
            if (closing || (next.Stale && next.Address == service.Address)) return;
            var saved = Data.Read(Recovery);
            if (saved.Count > 0)
            {
                await next.Call("/api/workbench/state", new { changes = saved });
                var latest = Data.Read(Recovery);
                Data.Recovery(latest, saved, true);
                Data.Write(Recovery, latest);
            }
            if (injection != null) Core.RemoveScriptToExecuteOnDocumentCreated(injection);
            using (var reader = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream("bridge")))
            {
                string js = reader.ReadToEnd().Replace("__SERVICE_ORIGIN__", Data.Json().Serialize(next.Origin));
                injection = await Core.AddScriptToExecuteOnDocumentCreatedAsync(js);
            }
            service = next;
            Core.Navigate(next.Address.AbsoluteUri + hash);
        }
        finally { connecting = false; }
    }

    private async Task KeepAlive()
    {
        if (checking || connecting || closing) return;
        checking = true;
        try
        {
            try
            {
                var status = await service.Call("/api/ping");
                misses = 0;
                if (!service.Stale || status.Flag("busy", true)) return;
            }
            catch { if (++misses < 2) return; }
            if (!closing && !connecting) await Connect(false);
        }
        catch { /* The timer retries after transient service errors. */ }
        finally { checking = false; }
    }

    private static void External(string input)
    {
        Uri uri;
        if (Smoke != null || !Uri.TryCreate(input, UriKind.Absolute, out uri) || uri.UserInfo != ""
            || (uri.Scheme != "https" && uri.Scheme != "http")) return;
        try { Process.Start(new ProcessStartInfo(uri.AbsoluteUri) { UseShellExecute = true }); }
        catch (System.ComponentModel.Win32Exception) { }
    }

    private async Task TestPage()
    {
        try
        {
            await Core.ExecuteScriptAsync(@"(async () => {
              const d = window.freehandDesktop;
              window.smokeChecks = {};
              const prefs = await d.setDesktopPrefs({minimizeToTray:false, globalToggleShortcut:''});
              const test = await d.getDesktopPrefs();
              const pack = await d.voice('status');
              window.smokeChecks.voice = !pack.ready && !pack.partial && !!document.getElementById('voice');
              window.smokeChecks.prefs = !prefs.minimizeToTray && !test.minimizeToTray &&
                test.version.includes('-plus.');
            })()");
            for (int i = 0; i < 100 && !closing; i++)
            {
                if (await Core.ExecuteScriptAsync("typeof view !== 'undefined' && !!view.overview") == "true") break;
                await Task.Delay(100);
            }
            if (!testingRestart)
            {
                if (!service.Trusted(service.Origin + "/") || service.Trusted(service.Origin + "/preview")
                    || service.Trusted("https://example.org/")) throw new InvalidDataException();
                testingRestart = true;
                await Core.ExecuteScriptAsync(@"(async () => {
                  const d = window.freehandDesktop;
                  await d.saveUIState({'freehand.smoke': 'old'});
                  await d.saveUIState({'freehand.smoke': 'new'});
                  await d.ackUIState({'freehand.smoke': 'old'});
                  await d.restartService();
                })()");
                return;
            }
            // Exercise a real disk-backed File through the workbench's own attachment handler.
            string sample = Path.Combine(Profile, "文件 示例.pdf");
            File.WriteAllText(sample, "WebView2 attachment smoke");
            var document = Data.Json().Deserialize<Map>(
                await Core.CallDevToolsProtocolMethodAsync("DOM.getDocument", "{}"));
            var node = Data.Json().Deserialize<Map>(await Core.CallDevToolsProtocolMethodAsync("DOM.querySelector",
                Data.Json().Serialize(new { nodeId = ((Map)document["root"])["nodeId"], selector = "#file" })));
            await Core.CallDevToolsProtocolMethodAsync("DOM.setFileInputFiles",
                Data.Json().Serialize(new { nodeId = node["nodeId"], files = new[] { sample } }));
            for (int i = 0; i < 55 && !closing; i++)
            {
                await Task.Delay(100);
                var data = Data.Json().Deserialize<Map>(await Core.ExecuteScriptAsync(@"({
                  ...window.smokeChecks, page: !!document.getElementById('app'),
                  recovery: localStorage.getItem('freehand.smoke') === 'new',
                  files: view.files.some(f => f.path === " + Data.Json().Serialize(sample) + @"),
                  overview: typeof view !== 'undefined' && !!view.overview,
                  ready: Boolean(document.getElementById('app') && window.smokeChecks?.prefs &&
                    window.smokeChecks.voice && typeof view !== 'undefined' && view.overview),
                  bridge: typeof window.freehandDesktop?.pickFolder === 'function',
                  signedIn: !location.search.includes('token=') })"));
                if ((!data.Flag("ready") || !data.Flag("files")) && i < 54) continue;
                await service.Call("/api/shutdown", new {});
                Data.Write(Smoke, data);
                Environment.ExitCode = data.Flag("ready") ? 0 : 1;
                Quit();
                return;
            }
            Fail("Page checks");
        }
        catch (Exception ex) { Fail("Smoke " + ex.GetType().Name); }
    }
}
