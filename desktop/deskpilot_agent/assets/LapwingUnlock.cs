// Lapwing unlock helper: lets your phone see and type on the Windows lock screen, so you can unlock the PC
// remotely by typing your PIN/password yourself (Lapwing never stores it).
//
// Windows draws the lock screen on a protected desktop that only the system can see or type on, so this runs
// as a small Windows service (LocalSystem). `lapwing-cli unlock enable` compiles this file with the C#
// compiler built into Windows into C:\Program Files\Lapwing\ and installs the service (one admin prompt).
//
//   LapwingUnlock.exe            the service (session 0): keeps the helper running in the console session
//   LapwingUnlock.exe --helper   the helper (SYSTEM, in your session): serves \\.\pipe\LapwingUnlock
//   LapwingUnlock.exe --selftest <keyfile> <box>   decrypts one box (tests)
//
// Safety:
// - Input must be sealed by your phone with the unlock key (AES-256-GCM, from C:\ProgramData\Lapwing\unlock.key,
//   readable only by SYSTEM and administrators). The Lapwing agent only relays it: it can't read or forge it,
//   and neither can any other program running as you. Each message is single-use and must be < 60 s old.
// - It only shows and acts on the lock screen (the "Winlogon" desktop). It never acts while an administrator
//   (UAC) prompt is up, and does nothing on your normal desktop.
//
// Pipe protocol (little-endian): request = cmd byte + int32 length + payload.
//   'F' frame:  reply = status byte (0 ok, 1 not locked, 2 admin prompt, 3 error) [+ int32 w, int32 h, w*h*4 BGRA]
//   'I' input:  payload = base64 box; reply = 0 done, 1 rejected (key/replay/stale/bad), 2 not locked, 3 admin prompt
//
// C# 5 (the compiler in .NET Framework 4.x).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

[assembly: System.Reflection.AssemblyTitle("Lapwing unlock helper")]
[assembly: System.Reflection.AssemblyVersion("1.0.0.0")]

static class Program
{
    public const string PipeName = "LapwingUnlock";
    public static readonly string DataDir =
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "Lapwing");

    static int Main(string[] args)
    {
        if (args.Length > 0 && args[0] == "--helper") return Helper.Run();
        if (args.Length > 2 && args[0] == "--selftest") return SelfTest(args[1], args[2]);
        ServiceBase.Run(new UnlockService());
        return 0;
    }

    static int SelfTest(string keyFile, string box)
    {
        UnlockKey k = UnlockKey.Load(keyFile);
        string reason;
        Dictionary<string, object> ev = k.Open(box, out reason);
        Console.WriteLine(ev == null ? "rejected: " + reason : new JavaScriptSerializer().Serialize(ev));
        return ev == null ? 1 : 0;
    }

    public static void Log(string msg)
    {
        try
        {
            string path = Path.Combine(DataDir, "unlock.log");
            if (File.Exists(path) && new FileInfo(path).Length > 1024 * 1024) File.Delete(path);
            File.AppendAllText(path, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " [" +
                Process.GetCurrentProcess().Id + "] " + msg + Environment.NewLine);
        }
        catch (Exception) { }
    }
}

// ---------------- the service: keep one helper running in the console session ----------------

class UnlockService : ServiceBase
{
    Thread loop;
    volatile bool stopping;
    Process helper;
    uint helperSession = 0xFFFFFFFF;

    public UnlockService() { ServiceName = "LapwingUnlock"; CanStop = true; }

    protected override void OnStart(string[] args)
    {
        Program.Log("service started");
        loop = new Thread(Loop);
        loop.IsBackground = true;
        loop.Start();
    }

    protected override void OnStop()
    {
        stopping = true;
        KillHelper();
        Program.Log("service stopped");
    }

    void Loop()
    {
        while (!stopping)
        {
            try
            {
                uint session = Native.WTSGetActiveConsoleSessionId();
                bool alive = helper != null && !helper.HasExited;
                if (session != 0xFFFFFFFF && session != 0 && (!alive || helperSession != session))
                {
                    KillHelper();
                    helper = LaunchHelper(session);
                    helperSession = session;
                }
            }
            catch (Exception e) { Program.Log("service: " + e.Message); }
            Thread.Sleep(2000);
        }
    }

    void KillHelper()
    {
        try { if (helper != null && !helper.HasExited) helper.Kill(); } catch (Exception) { }
        helper = null;
    }

    // Start "this.exe --helper" as SYSTEM in the user's session, on the secure (Winlogon) desktop.
    static Process LaunchHelper(uint session)
    {
        IntPtr token, dup;
        if (!Native.OpenProcessToken(Native.GetCurrentProcess(), Native.TOKEN_ALL_ACCESS, out token))
            throw new Exception("OpenProcessToken " + Marshal.GetLastWin32Error());
        try
        {
            if (!Native.DuplicateTokenEx(token, Native.MAXIMUM_ALLOWED, IntPtr.Zero, 2 /*impersonation*/,
                                         1 /*primary*/, out dup))
                throw new Exception("DuplicateTokenEx " + Marshal.GetLastWin32Error());
        }
        finally { Native.CloseHandle(token); }
        try
        {
            int sid = (int)session;
            if (!Native.SetTokenInformation(dup, 12 /*TokenSessionId*/, ref sid, 4))
                throw new Exception("SetTokenInformation " + Marshal.GetLastWin32Error());
            string exe = Process.GetCurrentProcess().MainModule.FileName;
            Native.STARTUPINFO si = new Native.STARTUPINFO();
            si.cb = Marshal.SizeOf(si);
            si.lpDesktop = "winsta0\\winlogon";
            Native.PROCESS_INFORMATION pi;
            if (!Native.CreateProcessAsUser(dup, exe, "\"" + exe + "\" --helper", IntPtr.Zero, IntPtr.Zero, false,
                                            0x08000000 /*CREATE_NO_WINDOW*/, IntPtr.Zero, Path.GetDirectoryName(exe),
                                            ref si, out pi))
                throw new Exception("CreateProcessAsUser " + Marshal.GetLastWin32Error());
            Native.CloseHandle(pi.hThread);
            Native.CloseHandle(pi.hProcess);
            Program.Log("helper started in session " + session + " (pid " + pi.dwProcessId + ")");
            return Process.GetProcessById(pi.dwProcessId);
        }
        finally { Native.CloseHandle(dup); }
    }
}

// ---------------- the helper: lock-screen frames and phone-sealed input over a local pipe ----------------

static class Helper
{
    const int MaxClients = 4;  // the agent's screen process, plus e.g. `lapwing check`; a stuck one can't block it
    static UnlockKey key;
    [ThreadStatic] static IntPtr desk;  // capture and input happen on each client's own thread

    public static int Run()
    {
        Native.SetProcessDPIAware();  // real pixels, so taps land where the phone shows them
        try { key = UnlockKey.Load(Path.Combine(Program.DataDir, "unlock.key")); }
        catch (Exception e) { Program.Log("helper: no unlock key: " + e.Message); return 2; }
        Program.Log("helper ready");
        while (true)
        {
            NamedPipeServerStream pipe = null;
            try
            {
                pipe = NewPipe();
                pipe.WaitForConnection();
            }
            catch (Exception e)
            {
                if (pipe != null) pipe.Dispose();
                Program.Log("helper: " + e.Message);
                Thread.Sleep(500);  // e.g. all instances busy
                continue;
            }
            NamedPipeServerStream client = pipe;
            Thread t = new Thread(delegate()
            {
                try { Serve(client); }
                catch (Exception e) { Program.Log("helper client: " + e.Message); }
                finally { client.Dispose(); if (desk != IntPtr.Zero) { Native.CloseDesktop(desk); desk = IntPtr.Zero; } }
            });
            t.IsBackground = true;
            t.Start();
        }
    }

    static NamedPipeServerStream NewPipe()
    {
        PipeSecurity ps = new PipeSecurity();
        ps.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null),
                                            PipeAccessRights.FullControl, AccessControlType.Allow));
        // the signed-in user's programs (the Lapwing agent) may connect; input still needs the phone's key
        ps.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.InteractiveSid, null),
                                            PipeAccessRights.ReadWrite, AccessControlType.Allow));
        ps.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.NetworkSid, null),
                                            PipeAccessRights.FullControl, AccessControlType.Deny));
        return new NamedPipeServerStream(Program.PipeName, PipeDirection.InOut, MaxClients, PipeTransmissionMode.Byte,
                                          PipeOptions.None, 64 * 1024, 4 * 1024 * 1024, ps);
    }

    static void Serve(Stream s)
    {
        BinaryReader r = new BinaryReader(s);
        BinaryWriter w = new BinaryWriter(s);
        while (true)
        {
            int cmd = s.ReadByte();
            if (cmd < 0) return;
            int len = r.ReadInt32();
            if (len < 0 || len > 64 * 1024) return;
            byte[] payload = r.ReadBytes(len);
            if (cmd == 'F') SendFrame(w);
            else if (cmd == 'I') w.Write(Input(Encoding.UTF8.GetString(payload)));
            else return;
            w.Flush();
        }
    }

    // 0 lock screen showing; 1 not locked (normal desktop); 2 an admin prompt is up
    static byte State()
    {
        IntPtr d = Native.OpenInputDesktop(0, false, Native.GENERIC_ALL);
        if (d == IntPtr.Zero) return 1;
        string name = Native.DesktopName(d);
        if (!name.Equals("Winlogon", StringComparison.OrdinalIgnoreCase)) { Native.CloseDesktop(d); return 1; }
        foreach (Process p in Process.GetProcessesByName("consent"))
            if (p.SessionId == Process.GetCurrentProcess().SessionId) { Native.CloseDesktop(d); return 2; }
        // capture and input must happen on the desktop that's showing
        if (!Native.SetThreadDesktop(d)) { Native.CloseDesktop(d); return 1; }
        if (desk != IntPtr.Zero) Native.CloseDesktop(desk);
        desk = d;
        return 0;
    }

    static void SendFrame(BinaryWriter w)
    {
        byte st = State();
        if (st != 0) { w.Write(st); return; }
        int width = Native.GetSystemMetrics(0), height = Native.GetSystemMetrics(1);
        byte[] px = Capture(width, height);
        if (px == null) { w.Write((byte)3); return; }
        w.Write((byte)0);
        w.Write(width);
        w.Write(height);
        w.Write(px);
    }

    static byte[] Capture(int width, int height)
    {
        IntPtr screen = Native.GetDC(IntPtr.Zero);
        IntPtr mem = Native.CreateCompatibleDC(screen);
        Native.BITMAPINFOHEADER bi = new Native.BITMAPINFOHEADER();
        bi.biSize = Marshal.SizeOf(bi);
        bi.biWidth = width;
        bi.biHeight = -height;  // top-down
        bi.biPlanes = 1;
        bi.biBitCount = 32;
        IntPtr bits;
        IntPtr bmp = Native.CreateDIBSection(screen, ref bi, 0, out bits, IntPtr.Zero, 0);
        try
        {
            if (bmp == IntPtr.Zero) return null;
            IntPtr old = Native.SelectObject(mem, bmp);
            bool ok = Native.BitBlt(mem, 0, 0, width, height, screen, 0, 0, 0x00CC0020 | 0x40000000);
            Native.SelectObject(mem, old);
            if (!ok) return null;
            byte[] px = new byte[width * height * 4];
            Marshal.Copy(bits, px, 0, px.Length);
            return px;
        }
        finally
        {
            if (bmp != IntPtr.Zero) Native.DeleteObject(bmp);
            Native.DeleteDC(mem);
            Native.ReleaseDC(IntPtr.Zero, screen);
        }
    }

    static byte Input(string box)
    {
        string reason;
        Dictionary<string, object> ev = key.Open(box, out reason);
        if (ev == null) { Program.Log("input rejected: " + reason); return 1; }
        byte st = State();
        if (st == 1) return 2;
        if (st == 2) { Program.Log("input refused: an admin prompt is showing"); return 3; }
        try { Inject.Event(ev); }
        catch (Exception e) { Program.Log("input failed: " + e.Message); return 1; }
        return 0;
    }
}

// ---------------- the key: AES-256-GCM, same box format as the rest of Lapwing ----------------

class UnlockKey
{
    readonly byte[] key;
    readonly byte[] aad;
    readonly HashSet<string> seen = new HashSet<string>();
    readonly Queue<string> order = new Queue<string>();

    UnlockKey(byte[] key, string deviceId) { this.key = key; aad = Encoding.UTF8.GetBytes(deviceId + "|unlock"); }

    public static UnlockKey Load(string path)
    {
        Dictionary<string, object> d = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(
            File.ReadAllText(path));
        byte[] k = Convert.FromBase64String((string)d["key"]);
        if (k.Length != 32) throw new Exception("bad key length");
        return new UnlockKey(k, (string)d["device_id"]);
    }

    // box = base64(nonce(12) || ciphertext || tag(16)) of JSON with "_id" and "_ts" (unix seconds)
    public Dictionary<string, object> Open(string box, out string reason)
    {
        reason = "";
        byte[] raw;
        try { raw = Convert.FromBase64String(box.Trim()); }
        catch (FormatException) { reason = "not base64"; return null; }
        byte[] plain = Gcm.Decrypt(key, raw, aad);
        if (plain == null) { reason = "wrong key or tampered"; return null; }
        Dictionary<string, object> ev;
        try { ev = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(Encoding.UTF8.GetString(plain)); }
        catch (Exception) { reason = "not JSON"; return null; }
        object ts, id;
        if (!ev.TryGetValue("_ts", out ts) || !ev.TryGetValue("_id", out id)) { reason = "no _ts/_id"; return null; }
        double age = (DateTime.UtcNow - new DateTime(1970, 1, 1)).TotalSeconds - Convert.ToDouble(ts);
        if (Math.Abs(age) > 60) { reason = "stale"; return null; }
        string mid = Convert.ToString(id);
        lock (seen)
        {
            if (seen.Contains(mid)) { reason = "replayed"; return null; }
            seen.Add(mid);
            order.Enqueue(mid);
            if (order.Count > 5000) seen.Remove(order.Dequeue());
        }
        ev.Remove("_ts");
        ev.Remove("_id");
        return ev;
    }
}

static class Gcm
{
    [StructLayout(LayoutKind.Sequential)]
    struct AuthInfo
    {
        public int cbSize, dwInfoVersion;
        public IntPtr pbNonce; public int cbNonce;
        public IntPtr pbAuthData; public int cbAuthData;
        public IntPtr pbTag; public int cbTag;
        public IntPtr pbMacContext; public int cbMacContext;
        public int cbAAD; public long cbData; public int dwFlags;
    }

    [DllImport("bcrypt.dll", CharSet = CharSet.Unicode)]
    static extern uint BCryptOpenAlgorithmProvider(out IntPtr alg, string id, string impl, uint flags);
    [DllImport("bcrypt.dll", CharSet = CharSet.Unicode)]
    static extern uint BCryptSetProperty(IntPtr h, string prop, byte[] input, int len, int flags);
    [DllImport("bcrypt.dll")]
    static extern uint BCryptGenerateSymmetricKey(IntPtr alg, out IntPtr key, IntPtr obj, int objLen, byte[] secret,
                                                   int secretLen, int flags);
    [DllImport("bcrypt.dll")]
    static extern uint BCryptDecrypt(IntPtr key, byte[] input, int inLen, ref AuthInfo info, byte[] iv, int ivLen,
                                     byte[] output, int outLen, out int written, int flags);
    [DllImport("bcrypt.dll")] static extern uint BCryptDestroyKey(IntPtr key);
    [DllImport("bcrypt.dll")] static extern uint BCryptCloseAlgorithmProvider(IntPtr alg, int flags);

    public static byte[] Decrypt(byte[] key, byte[] box, byte[] aad)
    {
        if (box.Length < 12 + 16) return null;
        byte[] nonce = new byte[12], tag = new byte[16], ct = new byte[box.Length - 28];
        Buffer.BlockCopy(box, 0, nonce, 0, 12);
        Buffer.BlockCopy(box, 12, ct, 0, ct.Length);
        Buffer.BlockCopy(box, box.Length - 16, tag, 0, 16);
        IntPtr alg = IntPtr.Zero, k = IntPtr.Zero;
        GCHandle hn = GCHandle.Alloc(nonce, GCHandleType.Pinned), ht = GCHandle.Alloc(tag, GCHandleType.Pinned),
                 ha = GCHandle.Alloc(aad, GCHandleType.Pinned);
        try
        {
            if (BCryptOpenAlgorithmProvider(out alg, "AES", null, 0) != 0) return null;
            byte[] mode = Encoding.Unicode.GetBytes("ChainingModeGCM\0");
            if (BCryptSetProperty(alg, "ChainingMode", mode, mode.Length, 0) != 0) return null;
            if (BCryptGenerateSymmetricKey(alg, out k, IntPtr.Zero, 0, key, key.Length, 0) != 0) return null;
            AuthInfo info = new AuthInfo();
            info.cbSize = Marshal.SizeOf(typeof(AuthInfo));
            info.dwInfoVersion = 1;
            info.pbNonce = hn.AddrOfPinnedObject(); info.cbNonce = 12;
            info.pbAuthData = ha.AddrOfPinnedObject(); info.cbAuthData = aad.Length;
            info.pbTag = ht.AddrOfPinnedObject(); info.cbTag = 16;
            byte[] plain = new byte[ct.Length];
            int written;
            uint st = BCryptDecrypt(k, ct, ct.Length, ref info, null, 0, plain, plain.Length, out written, 0);
            return st == 0 ? plain : null;  // a wrong key or any tampering fails the tag check
        }
        finally
        {
            if (k != IntPtr.Zero) BCryptDestroyKey(k);
            if (alg != IntPtr.Zero) BCryptCloseAlgorithmProvider(alg, 0);
            hn.Free(); ht.Free(); ha.Free();
        }
    }
}

// ---------------- input: the same events as Take control ----------------

static class Inject
{
    static readonly Dictionary<string, ushort> Keys = new Dictionary<string, ushort>
    {
        {"enter", 0x0D}, {"tab", 0x09}, {"space", 0x20}, {"backspace", 0x08}, {"escape", 0x1B}, {"delete", 0x2E},
        {"home", 0x24}, {"end", 0x23}, {"pageup", 0x21}, {"pagedown", 0x22},
        {"left", 0x25}, {"up", 0x26}, {"right", 0x27}, {"down", 0x28},
    };

    public static void Event(Dictionary<string, object> ev)
    {
        string t = Convert.ToString(Get(ev, "t"));
        int w = Native.GetSystemMetrics(0), h = Native.GetSystemMetrics(1);
        if (t == "move" || t == "click" || t == "down" || t == "up")
        {
            double x = Clamp(Convert.ToDouble(Get(ev, "x") ?? 0)), y = Clamp(Convert.ToDouble(Get(ev, "y") ?? 0));
            Native.SetCursorPos((int)Math.Round(x * (w - 1)), (int)Math.Round(y * (h - 1)));
        }
        bool right = Convert.ToString(Get(ev, "b")) == "right";
        uint down = right ? 0x0008u : 0x0002u, up = right ? 0x0010u : 0x0004u;
        switch (t)
        {
            case "move": Mouse(0x0001, 0); break;
            case "click": Mouse(down, 0); Mouse(up, 0); break;
            case "down": Mouse(0x0002, 0); break;
            case "up": Mouse(0x0004, 0); break;
            case "scroll":
                int dy = Convert.ToInt32(Get(ev, "dy") ?? 0);
                if (dy != 0) Mouse(0x0800, dy * 3);
                break;
            case "text": Text(Convert.ToString(Get(ev, "s") ?? "")); break;
            case "key":
                Key(Convert.ToString(Get(ev, "k") ?? "").ToLowerInvariant(),
                    Get(ev, "mods") as System.Collections.IEnumerable);
                break;
        }
    }

    static object Get(Dictionary<string, object> d, string k) { object v; return d.TryGetValue(k, out v) ? v : null; }
    static double Clamp(double v) { return v < 0 ? 0 : v > 1 ? 1 : v; }

    static void Mouse(uint flags, int data)
    {
        Native.INPUT i = new Native.INPUT();
        i.type = 0;
        i.u.mi.dwFlags = flags;
        i.u.mi.mouseData = data;
        Send(i);
    }

    static void KeyEvent(ushort vk, ushort scan, uint flags)
    {
        Native.INPUT i = new Native.INPUT();
        i.type = 1;
        i.u.ki.wVk = vk;
        i.u.ki.wScan = scan;
        i.u.ki.dwFlags = flags;
        Send(i);
    }

    static void Send(Native.INPUT i)
    {
        Native.INPUT[] arr = new Native.INPUT[] { i };
        Native.SendInput(1, arr, Marshal.SizeOf(typeof(Native.INPUT)));
    }

    static void Text(string s)
    {
        foreach (char c in s.Replace("\r\n", "\n"))
        {
            if (c == '\n') { KeyEvent(0x0D, 0, 0); KeyEvent(0x0D, 0, 2); }
            else { KeyEvent(0, c, 4 /*UNICODE*/); KeyEvent(0, c, 4 | 2 /*UP*/); }
            Thread.Sleep(30);  // paced, like the agent's typing: some UIs drop fast bursts
        }
    }

    static void Key(string name, System.Collections.IEnumerable mods)
    {
        ushort vk;
        if (!Keys.TryGetValue(name, out vk))
        {
            if (name.Length == 1 && char.IsLetterOrDigit(name[0])) vk = (ushort)char.ToUpperInvariant(name[0]);
            else return;
        }
        List<ushort> held = new List<ushort>();
        if (mods != null)
            foreach (object m in mods)
            {
                string mm = Convert.ToString(m);
                ushort mv = mm == "shift" ? (ushort)0x10 : mm == "alt" ? (ushort)0x12 : (mm == "cmd" || mm == "ctrl") ? (ushort)0x11 : (ushort)0;
                if (mv != 0 && !held.Contains(mv)) held.Add(mv);
            }
        foreach (ushort m in held) KeyEvent(m, 0, 0);
        KeyEvent(vk, 0, 0);
        KeyEvent(vk, 0, 2);
        for (int i = held.Count - 1; i >= 0; i--) KeyEvent(held[i], 0, 2);
    }
}

// ---------------- Windows APIs ----------------

static class Native
{
    public const uint TOKEN_ALL_ACCESS = 0xF01FF, MAXIMUM_ALLOWED = 0x02000000, GENERIC_ALL = 0x10000000;

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public struct STARTUPINFO
    {
        public int cb; public string lpReserved; public string lpDesktop; public string lpTitle;
        public int dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars, dwFillAttribute, dwFlags;
        public short wShowWindow, cbReserved2; public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct PROCESS_INFORMATION { public IntPtr hProcess, hThread; public int dwProcessId, dwThreadId; }

    [StructLayout(LayoutKind.Sequential)]
    public struct BITMAPINFOHEADER
    {
        public int biSize, biWidth, biHeight; public short biPlanes, biBitCount;
        public int biCompression, biSizeImage, biXPelsPerMeter, biYPelsPerMeter, biClrUsed, biClrImportant;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct MOUSEINPUT { public int dx, dy, mouseData; public uint dwFlags, time; public IntPtr dwExtraInfo; }

    [StructLayout(LayoutKind.Sequential)]
    public struct KEYBDINPUT { public ushort wVk, wScan; public uint dwFlags, time; public IntPtr dwExtraInfo; }

    [StructLayout(LayoutKind.Explicit)]
    public struct InputUnion { [FieldOffset(0)] public MOUSEINPUT mi; [FieldOffset(0)] public KEYBDINPUT ki; }

    [StructLayout(LayoutKind.Sequential)]
    public struct INPUT { public uint type; public InputUnion u; }

    [DllImport("kernel32.dll")] public static extern uint WTSGetActiveConsoleSessionId();
    [DllImport("kernel32.dll")] public static extern IntPtr GetCurrentProcess();
    [DllImport("kernel32.dll", SetLastError = true)] public static extern bool CloseHandle(IntPtr h);
    [DllImport("advapi32.dll", SetLastError = true)]
    public static extern bool OpenProcessToken(IntPtr process, uint access, out IntPtr token);
    [DllImport("advapi32.dll", SetLastError = true)]
    public static extern bool DuplicateTokenEx(IntPtr token, uint access, IntPtr attrs, int level, int type, out IntPtr dup);
    [DllImport("advapi32.dll", SetLastError = true)]
    public static extern bool SetTokenInformation(IntPtr token, int cls, ref int value, int len);
    [DllImport("advapi32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    public static extern bool CreateProcessAsUser(IntPtr token, string app, string cmd, IntPtr pa, IntPtr ta, bool inherit,
                                                  uint flags, IntPtr env, string dir, ref STARTUPINFO si,
                                                  out PROCESS_INFORMATION pi);

    [DllImport("user32.dll", SetLastError = true)]
    public static extern IntPtr OpenInputDesktop(uint flags, bool inherit, uint access);
    [DllImport("user32.dll", SetLastError = true)] public static extern bool SetThreadDesktop(IntPtr desk);
    [DllImport("user32.dll")] public static extern bool CloseDesktop(IntPtr desk);
    [DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern bool GetUserObjectInformation(IntPtr obj, int index, StringBuilder info, int len, out int needed);
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] public static extern int GetSystemMetrics(int index);
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll", SetLastError = true)]
    public static extern uint SendInput(uint count, INPUT[] inputs, int size);
    [DllImport("user32.dll")] public static extern IntPtr GetDC(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern int ReleaseDC(IntPtr hwnd, IntPtr dc);

    [DllImport("gdi32.dll")] public static extern IntPtr CreateCompatibleDC(IntPtr dc);
    [DllImport("gdi32.dll")] public static extern bool DeleteDC(IntPtr dc);
    [DllImport("gdi32.dll")] public static extern IntPtr SelectObject(IntPtr dc, IntPtr obj);
    [DllImport("gdi32.dll")] public static extern bool DeleteObject(IntPtr obj);
    [DllImport("gdi32.dll")]
    public static extern IntPtr CreateDIBSection(IntPtr dc, ref BITMAPINFOHEADER bmi, uint usage, out IntPtr bits,
                                                 IntPtr section, uint offset);
    [DllImport("gdi32.dll")]
    public static extern bool BitBlt(IntPtr dst, int x, int y, int w, int h, IntPtr src, int sx, int sy, uint rop);

    public static string DesktopName(IntPtr desk)
    {
        StringBuilder sb = new StringBuilder(256);
        int needed;
        return GetUserObjectInformation(desk, 2 /*UOI_NAME*/, sb, sb.Capacity * 2, out needed) ? sb.ToString() : "";
    }
}
