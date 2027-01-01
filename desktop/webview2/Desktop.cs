using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Map = System.Collections.Generic.Dictionary<string, object>;

internal sealed partial class Host
{
    [DllImport("user32.dll")]
    private static extern bool RegisterHotKey(IntPtr hwnd, int id, uint modifiers, uint key);
    [DllImport("user32.dll")]
    private static extern bool UnregisterHotKey(IntPtr hwnd, int id);

    private readonly NotifyIcon tray = new NotifyIcon();
    private bool hotkey;
    private bool captureHotkey;
    private int unread;
    private string noticeId;
    private bool updating;
    private const string Releases = "https://github.com/sxbg321/FreeHand-Plus/releases";
    private static readonly string VersionName = FileVersionInfo.GetVersionInfo(Application.ExecutablePath)
        .ProductVersion;

    private void Quit()
    {
        closing = true;
        Close();
    }

    private string BusySummary(Map status)
    {
        int sessions = status != null ? status.Count("active_sessions") : 0;
        int teams = status != null ? status.Count("active_teams") : 0;
        int terminals = status != null ? status.Count("active_terminals") : 0;
        var parts = new List<string>();
        if (sessions > 0) parts.Add(Tr(sessions + " active conversation(s)", sessions + " 个运行中的对话"));
        if (teams > 0) parts.Add(Tr(teams + " multi-agent run(s)", teams + " 个多智能体任务"));
        if (terminals > 0) parts.Add(Tr(terminals + " integrated terminal(s)", terminals + " 个运行中的内置终端"));
        return parts.Count > 0 ? String.Join(Tr(", ", "、"), parts) : Tr("running tasks", "正在运行的任务");
    }

    private async Task FlushDraftsBeforeQuit()
    {
        if (Core == null || !service.Trusted(Core.Source)) return;
        try
        {
            var flush = Core.ExecuteScriptAsync(
                "(async () => { try { if (typeof keepDraft === 'function') keepDraft(); "
                + "if (typeof saveDrafts === 'function') saveDrafts(); "
                + "if (window.freehandStorage && window.freehandStorage.flush) await window.freehandStorage.flush(); "
                + "} catch {} return true; })()");
            await Task.WhenAny(flush, Task.Delay(1500));
        }
        catch { }
    }

    private async Task RequestQuit()
    {
        if (closing || quitting) return;
        if (Smoke != null || service.Address == null) { Quit(); return; }
        quitting = true;
        try
        {
            await FlushDraftsBeforeQuit();
            Map status;
            try { status = await service.Call("/api/ping"); }
            catch { Quit(); return; }
            bool busy = status.Flag("busy");
            if (!busy)
            {
                bool stopped = false;
                try
                {
                    await service.Call("/api/shutdown", new { only_if_idle = true });
                    stopped = true;
                }
                catch (ServiceStatusException ex)
                {
                    if (ex.StatusCode == HttpStatusCode.Conflict) busy = true;
                    else stopped = true;
                }
                catch
                {
                    // The server can drop the connection right as it shuts down.
                    stopped = true;
                }
                if (stopped)
                {
                    await service.WaitExit(1500);
                    Quit();
                    return;
                }
                try { status = await service.Call("/api/ping"); }
                catch { }
            }
            if (busy)
            {
                Reveal();
                string details = BusySummary(status);
                string message = Tr(
                    "Active work is still running (" + details + ").\n\n"
                    + "Force stop all running tasks and quit FreeHand Plus now?\n"
                    + "Choose No to cancel and keep running.",
                    "当前仍有正在运行的任务（" + details + "）。\n\n"
                    + "是否强制停止所有任务并立即退出 FreeHand Plus？\n"
                    + "选择“否”将取消退出，保留当前任务继续运行。");
                if (MessageBox.Show(this, message, Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
                    MessageBoxDefaultButton.Button2) != DialogResult.Yes)
                    return;
                try { await service.Call("/api/shutdown", new { force = true }); }
                catch { }
                await service.WaitExit(2000);
                Quit();
            }
        }
        finally
        {
            if (!closing) quitting = false;
        }
    }

    private void Reveal()
    {
        Show();
        if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
        Activate();
        browser.Focus();
    }

    private void Toggle()
    {
        if (Visible && WindowState != FormWindowState.Minimized) Hide();
        else Reveal();
    }

    private void Command(string command, string value = null)
    {
        Reveal();
        if (Core != null && service.Trusted(Core.Source))
            Core.PostWebMessageAsJson(Data.Json().Serialize(new { command, value }));
    }

    private void InitTray()
    {
        tray.Text = Text;
        tray.Icon = Icon;
        tray.DoubleClick += (s, e) => Toggle();
        tray.BalloonTipClicked += (s, e) => Command("session", noticeId);
        tray.ContextMenuStrip = new ContextMenuStrip();
        tray.ContextMenuStrip.Opening += (s, e) => {
            var items = tray.ContextMenuStrip.Items;
            items.Clear();
            items.Add(Visible ? Tr("Hide", "隐藏窗口") : Tr("Show", "显示窗口"), null, (a, b) => Toggle());
            items.Add(Tr("New conversation", "新建对话"), null, (a, b) => Command("new"));
            items.Add(Tr("Snip screen to draft", "区域截屏入稿"), null, (a, b) => TriggerGlobalCapture());
            items.Add(Tr("Settings", "设置"), null, (a, b) => Command("settings"));
            items.Add(Tr("Check for updates", "检查更新"), null, async (a, b) => {
                Reveal();
                var result = await CheckUpdates(true);
                if (!closing && result != "") MessageBox.Show(this, result, Text);
            });
            items.Add(new ToolStripSeparator());
            items.Add(Tr("Quit", "退出"), null, async (a, b) => await RequestQuit());
        };
        tray.Visible = true;
        ApplyHotkey();
    }

    protected override void WndProc(ref Message m)
    {
        if (m.Msg == 0x0312 && m.WParam.ToInt32() == 1) Toggle();
        else if (m.Msg == 0x0312 && m.WParam.ToInt32() == 2) TriggerGlobalCapture();
        else base.WndProc(ref m);
    }

    private void ApplyHotkey()
    {
        if (Smoke != null) return;
        UnregisterHotKey(Handle, 1);
        UnregisterHotKey(Handle, 2);
        string key = prefs.Text("globalToggleShortcut", "Alt+Space");
        hotkey = key == "Alt+Space" ? RegisterHotKey(Handle, 1, 0x4001, 32)
            : key == "Ctrl+Alt+F" ? RegisterHotKey(Handle, 1, 0x4003, 70)
            : key == "Ctrl+Shift+Space" && RegisterHotKey(Handle, 1, 0x4006, 32);
        string cap = prefs.Text("captureShortcut", "Alt+Shift+S");
        captureHotkey = cap == "Alt+Shift+S" ? RegisterHotKey(Handle, 2, 0x4005, 83)
            : cap == "Ctrl+Shift+A" ? RegisterHotKey(Handle, 2, 0x4006, 65)
            : cap == "Ctrl+Alt+S" && RegisterHotKey(Handle, 2, 0x4003, 83);
    }

    private object Preferences(Map patch)
    {
        if (patch != null)
        {
            string key = patch.Text("globalToggleShortcut");
            if (key != "" && key != "Alt+Space" && key != "Ctrl+Alt+F" && key != "Ctrl+Shift+Space")
                throw new ArgumentException();
            string cap = patch.Text("captureShortcut");
            if (cap != "" && cap != "Alt+Shift+S" && cap != "Ctrl+Shift+A" && cap != "Ctrl+Alt+S")
                throw new ArgumentException();
            if (patch.ContainsKey("updateChannel") && patch.Text("updateChannel") != "stable"
                && patch.Text("updateChannel") != "preview") throw new ArgumentException();
            foreach (var item in patch)
            {
                bool flag = item.Key == "minimizeToTray" || item.Key == "autoCheckUpdates";
                bool text = item.Key == "globalToggleShortcut" || item.Key == "captureShortcut"
                    || item.Key == "updateChannel";
                if (!(flag && item.Value is bool || text && item.Value is string)) throw new ArgumentException();
            }
            foreach (var item in patch) prefs[item.Key] = item.Value;
            Data.Write(Settings, prefs);
            if (patch.ContainsKey("globalToggleShortcut") || patch.ContainsKey("captureShortcut")) ApplyHotkey();
        }
        return new {
            minimizeToTray = prefs.Flag("minimizeToTray", true),
            autoCheckUpdates = prefs.Flag("autoCheckUpdates", true),
            globalToggleShortcut = prefs.Text("globalToggleShortcut", "Alt+Space"), globalShortcutActive = hotkey,
            captureShortcut = prefs.Text("captureShortcut", "Alt+Shift+S"), captureShortcutActive = captureHotkey,
            platform = "win32", version = VersionName, updateChannel = prefs.Text("updateChannel", "preview")
        };
    }

    private async void OnMessage(object sender, CoreWebView2WebMessageReceivedEventArgs args)
    {
        if (closing || !service.Trusted(args.Source) || !service.Trusted(Core.Source)) return;
        Service owner = service;
        int id = 0;
        object result = null;
        string error = null;
        try
        {
            var message = Data.Json().Deserialize<Map>(args.WebMessageAsJson);
            id = (int)message["id"];
            object value;
            message.TryGetValue("value", out value);
            var data = value as Map;
            string text = value as string;
            string method = message.Text("method");
            // WebView2 callbacks must unwind before starting a modal WinForms message loop.
            if (method == "filePath")
            {
                var file = args.AdditionalObjects.Count == 1 ? args.AdditionalObjects[0] as CoreWebView2File : null;
                result = file == null ? "" : file.Path;
            }
            else
            {
                await Task.Yield();
                if (closing || owner != service || !service.Trusted(Core.Source)) return;
                switch (method)
                {
                    case "voice": result = await Voice(text); break;
                    case "captureScreen": result = CaptureScreen(); break;
                    case "lastFolder": result = Folder; break;
                    case "focusFolder": await FocusFolder(text); break;
                    case "rememberFolder":
                        if (value == null || Directory.Exists(text))
                        {
                            prefs["folder"] = text;
                            Data.Write(Settings, prefs);
                        }
                        break;
                    case "setLanguage":
                        if (text != "en" && text != "zh") throw new ArgumentException();
                        prefs["language"] = text;
                        Data.Write(Settings, prefs);
                        break;
                    case "getDesktopPrefs": result = Preferences(null); break;
                    case "setDesktopPrefs": result = Preferences(data); break;
                    case "pickFolder":
                        using (var dialog = new FolderBrowserDialog {
                            Description = Tr("Open project folder", "打开项目文件夹"), SelectedPath = Folder ?? ""
                        }) if (dialog.ShowDialog(this) == DialogResult.OK) result = dialog.SelectedPath;
                        break;
                    case "saveAs":
                        using (var dialog = new SaveFileDialog { FileName = Path.GetFileName(text ?? "artifact") })
                            if (dialog.ShowDialog(this) == DialogResult.OK) result = dialog.FileName;
                        break;
                    case "restartService": await Connect(true); break;
                    case "quitFreehand": var _ = RequestQuit(); break;
                    case "checkUpdates": result = new { message = await CheckUpdates(true) }; break;
                    case "saveUIState":
                    case "ackUIState":
                        var saved = Data.Read(Recovery);
                        Data.Recovery(saved, data, method == "ackUIState");
                        Data.Write(Recovery, saved);
                        break;
                    case "attention":
                        if (!ContainsFocus) tray.Text = Text + " (" + (++unread) + ")";
                        break;
                    case "focus": Reveal(); break;
                    case "notify":
                        if (!ContainsFocus && tray.Visible)
                        {
                            noticeId = data.Text("id");
                            tray.ShowBalloonTip(5000, data.Text("title", Text), data.Text("body", Text),
                                                ToolTipIcon.Info);
                        }
                        break;
                    default: throw new ArgumentException();
                }
            }
        }
        catch (HttpRequestException) { error = Tr("Service unavailable or busy.", "本地服务不可用或有任务运行中。"); }
        catch (Exception) { error = Tr("Desktop operation failed.", "桌面操作失败。"); }
        if (closing || owner != service || !service.Trusted(Core.Source)) return;
        Core.PostWebMessageAsJson(Data.Json().Serialize(new { id, value = result, error }));
    }

    // Plus releases have a numeric build suffix, independent of the upstream Python version.
    internal static Version ReleaseVersion(string tag)
    {
        var match = Regex.Match(tag, @"^v(\d+\.\d+\.\d+)-plus\.(\d+)$");
        Version version;
        return match.Success && Version.TryParse(match.Groups[1].Value + "." + match.Groups[2].Value, out version)
            ? version : null;
    }

    private async Task<string> CheckUpdates(bool manual)
    {
        if (updating || Smoke != null) return Tr("Checking for updates…", "正在检查更新…");
        updating = true;
        try
        {
            var current = ReleaseVersion("v" + VersionName);
            if (current == null) throw new InvalidDataException();
            string latest = null;
            bool stable = prefs.Text("updateChannel") == "stable";
            using (var client = new HttpClient { Timeout = TimeSpan.FromSeconds(15) })
            {
                client.DefaultRequestHeaders.UserAgent.ParseAdd("FreeHand-Plus/" + VersionName);
                string json = await client.GetStringAsync(
                    "https://api.github.com/repos/sxbg321/FreeHand-Plus/releases?per_page=100");
                foreach (var release in Data.Json().Deserialize<Map[]>(json))
                {
                    if (release.Flag("draft") || (stable && release.Flag("prerelease"))) continue;
                    string tag = release.Text("tag_name");
                    var version = ReleaseVersion(tag);
                    if (version != null && version > current)
                    {
                        current = version;
                        latest = tag;
                    }
                }
            }
            if (latest == null) return Tr("No newer Plus release found.", "当前通道暂无新版。");
            if (closing) return "";
            if (!manual && (!prefs.Flag("autoCheckUpdates", true) || prefs.Text("notified") == latest)) return "";
            string ask = Tr("Open the release page for ", "打开新版发布页 ") + latest + "?";
            if (MessageBox.Show(this, ask, Text, MessageBoxButtons.YesNo) == DialogResult.Yes)
                External(Releases + "/tag/" + latest);
            prefs["notified"] = latest;
            Data.Write(Settings, prefs);
            return "";
        }
        catch { return Tr("Update check failed.", "无法检查更新，请检查网络连接。"); }
        finally { updating = false; }
    }
}
