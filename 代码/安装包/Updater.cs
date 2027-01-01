// 用 Windows 自带的 .NET Framework 编译。进程在安装目录之外运行，更新器自身也能被覆盖。
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Forms;

internal static class Updater
{
    const string MainName = "BH3Daily.exe";
    static readonly string Stage = AppDomain.CurrentDomain.BaseDirectory;

    static Version ParseVersion(string text)
    {
        Version v;
        if (!Version.TryParse(text, out v) || v.ToString() != text || v.Major < 1000 ||
            v.Revision < 1 || v.Revision > 65535)
            throw new InvalidDataException("版本号格式无效。");
        new DateTime(v.Major, v.Minor, v.Build);
        return v;
    }

    static Version FileVersion(string path)
    {
        var v = FileVersionInfo.GetVersionInfo(path);
        return new Version(v.FileMajorPart, v.FileMinorPart, v.FileBuildPart, v.FilePrivatePart);
    }

    static void Verify(FileStream package, Version version)
    {
        string sig = package.Name + ".sig";
        if (new FileInfo(sig).Length != 384)
            throw new InvalidDataException("更新签名长度不正确。");
        using (var key = Assembly.GetExecutingAssembly().GetManifestResourceStream("BH3Daily.PublicKey"))
        using (var reader = new StreamReader(key))
        using (var rsa = new RSACryptoServiceProvider(new CspParameters(24) { Flags = CspProviderFlags.CreateEphemeralKey }))
        using (var sha = SHA256.Create())
        {
            rsa.FromXmlString(reader.ReadToEnd());
            if (rsa.KeySize != 3072 ||
                !rsa.VerifyHash(sha.ComputeHash(package), CryptoConfig.MapNameToOID("SHA256"), File.ReadAllBytes(sig)))
                throw new InvalidDataException("安装包签名校验未通过。");
        }
        // 标记和文件名来自网络，必须与签名覆盖的 PE 版本一致。
        if (FileVersion(package.Name) != version)
            throw new InvalidDataException("安装包版本与发布版本不一致。");
    }

    static void WaitForExit(int pid)
    {
        Process parent;
        try { parent = Process.GetProcessById(pid); }
        catch (ArgumentException) { return; } // 主窗口已退出
        // 父进程可能已开始卸载模块，不能再依赖 MainModule 读取路径。
        using (parent)
            if (!parent.WaitForExit(60000))
                throw new IOException("等待主程序退出超时，请退出后重试。");
    }

    static FileStream LockInstallation(string data)
    {
        try
        {
            return File.Open(Path.Combine(data, "BH3Daily.update.lock"),
                             FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
        }
        catch (IOException)
        {
            throw new IOException("另一个日常清理窗口、任务或更新仍在运行，请在结束后重试。");
        }
    }

    static void Apply(string[] args)
    {
        int pid = Int32.Parse(args[1]);
        string app = Path.GetFullPath(args[2]);
        string target = Path.GetDirectoryName(app);
        Version version = ParseVersion(args[3]);
        string data = Path.GetFullPath(args[4]);
        if (Path.GetFileName(app) != MainName || !File.Exists(app) || pid <= 0)
            throw new InvalidDataException("无法确认原程序位置。");
#if !TEST
        string expected = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "BH3Daily");
        if (!String.Equals(data, expected, StringComparison.OrdinalIgnoreCase) ||
            !String.Equals(new DirectoryInfo(Stage).Parent.FullName, Path.Combine(expected, "更新缓存"), StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("更新目录无效，请通过程序内的检查更新重试。");
#endif
        string installer = Path.Combine(Stage, "BH3Daily-Setup-v" + version + ".exe");
        WaitForExit(pid);
        using (LockInstallation(data))
        using (var package = File.Open(installer, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            // 从复核到安装程序结束一直禁止改写或替换该文件。
            Verify(package, version);
            if (version <= FileVersion(app))
                throw new InvalidDataException("目标版本不高于当前版本，已取消更新。");
#if TEST
            const string silent = "/VERYSILENT";
#else
            const string silent = "/SILENT";
#endif
            var start = new ProcessStartInfo(installer, silent +
                " /SP- /SUPPRESSMSGBOXES /NORESTART /NOCLOSEAPPLICATIONS /NORESTARTAPPLICATIONS /DIR=\"" + target + "\"");
            start.WorkingDirectory = Stage;
            start.UseShellExecute = false;
            using (var setup = Process.Start(start))
            {
                setup.WaitForExit();
                if (setup.ExitCode != 0)
                    throw new IOException("安装失败，退出码 " + setup.ExitCode + "。请关闭所有日常清理窗口后重试。");
            }
            if (FileVersion(app) != version)
                throw new InvalidDataException("未在原目录检测到新版本，请检查安装结果。");
        }
        // 只重新打开主界面，绝不恢复之前正在运行的任务。
        Process.Start(new ProcessStartInfo(app) { WorkingDirectory = target, UseShellExecute = true });
        try
        {
            File.Delete(installer);
            File.Delete(installer + ".sig");
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool verify = args.Length == 3 && args[0] == "--verify";
        try
        {
            if (verify)
            {
                using (var file = File.OpenRead(args[1])) Verify(file, ParseVersion(args[2]));
            }
            else if (args.Length == 5 && args[0] == "--apply") Apply(args);
            else if (args.Length == 0)
                Process.Start(new ProcessStartInfo(Path.Combine(Stage, MainName), "--check-update")
                              { WorkingDirectory = Stage, UseShellExecute = true });
            else return 2;
            return 0;
        }
        catch (Exception error)
        {
#if TEST
            Console.Error.WriteLine(error.Message);
#else
            if (!verify)
                MessageBox.Show(error.Message + "\n可从项目的 GitHub Releases 手动下载安装包。",
                                "崩坏3日常清理 · 更新未完成", MessageBoxButtons.OK, MessageBoxIcon.Error);
#endif
            return 1;
        }
    }
}
