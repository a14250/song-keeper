# Folder picker via .NET WinForms, running in an isolated child process.
# The main process does not load WinForms in-process, so a dialog failure
# cannot take down the Flask server.
# Output: absolute selected folder path (one line); empty when cancelled.
# NOTE: keep this file ASCII-only. Windows PowerShell 5.1 reads a no-BOM .ps1
# using the system ANSI codepage, so non-ASCII bytes would break parsing.

Add-Type -AssemblyName System.Windows.Forms

$cs = @'
using System;
using System.Text;
using System.Threading;
using System.Runtime.InteropServices;

public static class Win {
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool BringWindowToTop(IntPtr h);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int n);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc cb, IntPtr l);
    delegate bool EnumProc(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern int GetClassName(IntPtr h, StringBuilder s, int n);

    static uint targetPid;
    static Thread pollThread;
    static bool running;

    static void ForegroundCurrent() {
        EnumWindows((h, l) => {
            uint p; GetWindowThreadProcessId(h, out p);
            if (p == targetPid && IsWindowVisible(h)) {
                StringBuilder c = new StringBuilder(64);
                GetClassName(h, c, 64);
                if (c.ToString() == "#32770") {
                    ShowWindow(h, 9);
                    BringWindowToTop(h);
                    SetForegroundWindow(h);
                }
            }
            return true;
        }, IntPtr.Zero);
    }

    static void PollLoop() {
        while (running) {
            ForegroundCurrent();
            Thread.Sleep(250);
        }
    }

    public static void Start(uint pid) {
        targetPid = pid;
        running = true;
        pollThread = new Thread(PollLoop);
        pollThread.IsBackground = true;
        pollThread.Start();
    }

    public static void Stop() {
        running = false;
        if (pollThread != null) pollThread.Join(500);
    }
}
'@
Add-Type -TypeDefinition $cs -Language CSharp

# Hidden TopMost host so the dialog opens in the foreground.
$owner = New-Object System.Windows.Forms.Form
$owner.TopMost = $true
$owner.ShowInTaskbar = $false
$owner.WindowState = [System.Windows.Forms.FormWindowState]::Minimized

$procId = [System.Diagnostics.Process]::GetCurrentProcess().Id
[Win]::Start($procId)

$dlg = New-Object System.Windows.Forms.FolderBrowserDialog
$dlg.Description = 'Select Song Folder'
$dlg.ShowNewFolderButton = $true
$dlg.RootFolder = [System.Environment+SpecialFolder]::MyComputer

$selected = ''
if ($dlg.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) {
    $selected = $dlg.SelectedPath
}

[Win]::Stop()
$owner.Dispose()

if ($selected) { Write-Output $selected }
