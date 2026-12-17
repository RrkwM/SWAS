// The Python preflight exits before any program file is moved. The exclusive
// launcher lock remains held from crash recovery until the WebUI has exited.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;

static class Upgrade {
    static readonly string[] Paths = {
        "assets", "docs", "module", "sw_core", "tools", "toolkit",
        "AGENTS.md", "README.md", "START.md", "deploy.localhost.yaml",
        "gui.py", "portable.lock.json", "requirements.lock", "toolchain.lock.json"
    };

    public static FileStream Lock(string root) {
        if (Directory.Exists(Path.Combine(root, ".git")))
            throw new InvalidOperationException("更新工具只适用于解压的便携版，不能在源码目录中运行。");
        try {
            return new FileStream(Path.Combine(root, ".swas.lock"), FileMode.OpenOrCreate,
                                  FileAccess.ReadWrite, FileShare.None, 1, FileOptions.DeleteOnClose);
        } catch (IOException) {
            throw new InvalidOperationException("此目录的 SWAS 正在运行，请先暂停任务并退出控制台。");
        }
    }

    static void CheckIdle(string root, bool recovering = false) {
        // v0.1.0 predates the lock. Also refuse a surviving backend or worker.
        var launcher = Path.Combine(root, "SWAS.exe");
        if (!recovering && (!File.Exists(launcher) || !File.Exists(Path.Combine(root, "portable.lock.json"))))
            throw new InvalidOperationException("请把更新工具放到旧版 SWAS.exe 旁边再运行。");
        int self = Process.GetCurrentProcess().Id;
        foreach (var process in Process.GetProcessesByName("SWAS")) {
            using (process) {
                if (process.Id == self) continue;
                string exe;
                try { exe = process.MainModule.FileName; }
                catch (InvalidOperationException) { continue; }
                catch (System.ComponentModel.Win32Exception) { continue; }
                if (String.Equals(exe, launcher, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException("请先退出旧版 SWAS 的控制台，再进行更新。");
            }
        }
        string interpreter = Path.Combine(root, @"toolkit\python\python.exe");
        if (!recovering || File.Exists(interpreter)) {
            using (File.Open(interpreter, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) {}
        }
    }

    static void Move(string from, string to) {
        if (Directory.Exists(from)) Directory.Move(from, to);
        else File.Move(from, to);
    }

    static bool Exists(string name) {
        return Directory.Exists(name) || File.Exists(name);
    }

    // The last atomic replacement of the launcher is the commit point.
    // Before that point each old path in "previous" can be restored independently.
    public static void Recover(string root) {
        string pending = Path.Combine(root, ".swas-pending");
        if (!Directory.Exists(pending)) return;
        string saved = Path.Combine(pending, "previous");
        string fresh = Path.Combine(pending, "SWAS");
        if (!Directory.Exists(saved) || !Directory.Exists(fresh) ||
            (File.GetAttributes(pending) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidOperationException("更新恢复目录异常，请保留原目录并检查。");
        CheckIdle(root, true);
        string oldExe = Path.Combine(saved, "SWAS.exe");
        string installed = Path.Combine(root, "SWAS.exe");
        string staged = Path.Combine(fresh, "SWAS.exe");
        // ReplaceFile error 1177 can leave the original under its backup name.
        if (File.Exists(oldExe) && !File.Exists(installed) && File.Exists(staged))
            File.Move(oldExe, installed);
        if (!File.Exists(installed) || File.Exists(oldExe) == File.Exists(staged))
            throw new InvalidOperationException("启动器替换状态异常，请保留 .swas-pending 并检查。");
        if (!File.Exists(oldExe)) {
            foreach (string name in Paths) {
                string backup = Path.Combine(saved, name);
                if (!Exists(backup)) continue;
                string target = Path.Combine(root, name);
                if (Exists(target)) Move(target, Path.Combine(fresh, name));
                Move(backup, target);
            }
            Directory.Move(pending, Path.Combine(root, ".swas-rejected-" + Guid.NewGuid().ToString("N")));
            Console.WriteLine("上次更新未完成，已还原旧版程序。");
            return;
        }
        string dest = Path.Combine(root, ".swas-backup-" + Guid.NewGuid().ToString("N"));
        Directory.Move(pending, dest);
        Console.WriteLine("更新成功，原配置和账本已保留。旧程序备份在 " + Path.GetFileName(dest));
    }

    public static void Install(string root, string stage) {
        CheckIdle(root);
        string pending = Path.Combine(root, ".swas-pending");
        string fresh = Path.Combine(stage, "SWAS");
        if (!File.Exists(Path.Combine(fresh, "SWAS.exe")))
            throw new InvalidOperationException("新版启动器缺失，已取消更新。");
        foreach (string name in Paths) {
            string target = Path.Combine(root, name);
            if (!Exists(target) || !Exists(Path.Combine(fresh, name)) ||
                (File.GetAttributes(target) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidOperationException("程序文件不完整或使用链接，保留当前版本。");
        }
        Directory.CreateDirectory(Path.Combine(stage, "previous"));
        Directory.Move(stage, pending);
        fresh = Path.Combine(pending, "SWAS");
        string saved = Path.Combine(pending, "previous");
        try {
            foreach (string name in Paths) {
                string target = Path.Combine(root, name);
                Move(target, Path.Combine(saved, name));
                Move(Path.Combine(fresh, name), target);
            }
            File.Replace(Path.Combine(fresh, "SWAS.exe"), Path.Combine(root, "SWAS.exe"),
                         Path.Combine(saved, "SWAS.exe"));
        } finally {
            Recover(root);
        }
    }

    public static int Check(string root, bool force, Func<string, Process> python) {
        string leaf = ".swas-stage-" + Guid.NewGuid().ToString("N");
        string stage = Path.Combine(root, leaf);
        try {
            CheckIdle(root);
            Directory.CreateDirectory(stage);
            using (var code = Assembly.GetExecutingAssembly().GetManifestResourceStream("update.py"))
            using (var output = new FileStream(Path.Combine(stage, "update.py"), FileMode.CreateNew))
                code.CopyTo(output);
            using (var job = python(leaf + @"\update.py" + (force ? " --force" : ""))) {
                job.WaitForExit();
                if (job.ExitCode != 10) {
                    if (job.ExitCode != 0 && force) return 1;
                    return 0;
                }
            }
            Install(root, stage);
            return 0;
        } catch (Exception ex) {
            Console.Error.WriteLine("更新未完成。" + ex.Message);
            if (Directory.Exists(Path.Combine(root, ".swas-pending"))) throw;
            return force ? 1 : 0;
        } finally {
            if (Directory.Exists(stage)) {
                try { Directory.Delete(stage, true); }
                catch (IOException) { Console.WriteLine("可在退出后清理临时目录 " + leaf); }
                catch (UnauthorizedAccessException) { Console.WriteLine("可在退出后清理临时目录 " + leaf); }
            }
        }
    }
}
