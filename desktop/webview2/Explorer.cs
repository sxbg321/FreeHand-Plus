using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading.Tasks;

internal sealed partial class Host
{
    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")]
    private static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")]
    private static extern bool ShowWindowAsync(IntPtr window, int command);
    [DllImport("user32.dll")]
    private static extern bool SetWindowPos(IntPtr window, IntPtr after, int x, int y, int cx, int cy, uint flags);

    private int folderRequest;

    private bool CanFocusFolder(int request)
    {
        // Windows can briefly have no foreground window while restoring or switching applications.
        IntPtr active = GetForegroundWindow();
        return !closing && request == folderRequest && (active == IntPtr.Zero || active == Handle);
    }

    // An Explorer launch may reuse a minimized window or a tab in a different process. Match its actual location,
    // never a localized window title or the first explorer.exe process.
    private static IntPtr ExplorerWindow(string folder)
    {
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("Shell.Application", true));
        dynamic windows = shell.Windows();
        try
        {
            int count = windows.Count;
            for (int index = 0; index < count; index++)
            {
                dynamic window = windows.Item(index);
                if (window == null) continue;
                try
                {
                    Uri url;
                    if (Uri.TryCreate((string)window.LocationURL, UriKind.Absolute, out url) && url.IsFile
                        && String.Equals(url.LocalPath.TrimEnd('\\'), folder.TrimEnd('\\'),
                                         StringComparison.OrdinalIgnoreCase))
                        return new IntPtr((long)window.HWND);
                }
                catch (COMException) { /* A window closed while enumerating the shell collection. */ }
                finally { Marshal.ReleaseComObject(window); }
            }
        }
        finally
        {
            Marshal.ReleaseComObject(windows);
            Marshal.ReleaseComObject(shell);
        }
        return IntPtr.Zero;
    }

    private async Task FocusFolder(string folder)
    {
        int request = ++folderRequest;
        if (Smoke != null || String.IsNullOrEmpty(folder) || !Path.IsPathRooted(folder)) return;
        try
        {
            // The detached service opened the folder. Only the foreground app can reliably transfer focus.
            for (int attempt = 0; attempt < 10; attempt++)
            {
                if (!CanFocusFolder(request)) return;
                IntPtr window = await Task.Run(() => ExplorerWindow(folder));
                if (!CanFocusFolder(request)) return;
                if (window != IntPtr.Zero)
                {
                    if (IsIconic(window)) ShowWindowAsync(window, 9); // SW_RESTORE
                    // If Windows denies keyboard focus, still raise the normal window without making it topmost.
                    const uint keepBoundsAndFocus = 0x0001 | 0x0002 | 0x0010 | 0x4000;
                    if (!SetForegroundWindow(window))
                        SetWindowPos(window, IntPtr.Zero, 0, 0, 0, 0, keepBoundsAndFocus);
                    return;
                }
                await Task.Delay(100);
            }
        }
        catch (COMException) { /* Explorer may be restarting. The original folder action already succeeded. */ }
    }
}
