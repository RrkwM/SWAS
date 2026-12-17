// Build with tools/package_release.py using the in-box .NET Framework compiler.
using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;

class SWAS {
    static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;

    static readonly bool Helper = !String.Equals(Path.GetFileName(System.Reflection.Assembly.GetExecutingAssembly().Location),
                                                "SWAS.exe", StringComparison.OrdinalIgnoreCase);

    static Process Python(string args) {
        var runtime = Path.Combine(Root, @"toolkit\python");
        var start = new ProcessStartInfo(Path.Combine(runtime, "python.exe"), "-B -X utf8 " + args);
        start.UseShellExecute = false;
        start.WorkingDirectory = Root;
        foreach (string key in new[] {"PYTHONPATH", "PYTHONHOME", "MAAFW_BINARY_PATH"})
            start.EnvironmentVariables.Remove(key);
        start.EnvironmentVariables["PATH"] = runtime + ";" + Environment.GetEnvironmentVariable("PATH");
        start.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";
        start.EnvironmentVariables["PYTHONUTF8"] = "1";
        return Process.Start(start);
    }

    static void OpenWhenReady(Process server, string url) {
        for (int i = 0; i < 150 && !server.HasExited; i++) {
            try {
                var request = WebRequest.CreateHttp(url);
                request.Proxy = null;
                request.Timeout = 800;
                request.AllowAutoRedirect = false;
                using (var response = (HttpWebResponse)request.GetResponse()) {
                    if (response.StatusCode != HttpStatusCode.OK || server.HasExited) return;
                }
                Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
                return;
            } catch (WebException) {
                Thread.Sleep(200);
            } catch (Exception) {
                return; // The URL is also printed for manual access.
            }
        }
    }

    static int Run(string[] args) {
        int port = 22267;
        bool check = false, browser = true, update = Helper, skip = false;
        for (int i = 0; i < args.Length; i++) {
            if (args[i] == "--check") check = true;
            else if (args[i] == "--update") update = true;
            else if (args[i] == "--no-update") skip = true;
            else if (args[i] == "--no-browser") browser = false;
            else if (args[i] != "--port" || ++i >= args.Length ||
                     !Int32.TryParse(args[i], out port) || port < 1 || port > 65535)
                throw new ArgumentException("Usage: SWAS.exe [--check | --update | --no-update] [--no-browser] [--port 22267]");
        }
        if (update && (check || skip)) throw new ArgumentException("更新选项冲突。");
        Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e) { e.Cancel = true; };
        Upgrade.Recover(Root);
        if (update) return Upgrade.Check(Root, true, Python);
        if (!check && !skip && Environment.GetEnvironmentVariable("SWAS_AUTO_UPDATE") != "0")
            Upgrade.Check(Root, false, Python);
        Console.WriteLine(check ? "SWAS | 正在校验程序与运行环境。" :
            "SWAS | 启动前检查运行环境与 ADB。首次启动将下载并校验 Alasio、MaaFramework 和简中 OCR。");
        using (var setup = Python(@"tools\portable.py" + (check ? " --check" : ""))) {
            setup.WaitForExit();
            if (setup.ExitCode != 0 || check) return setup.ExitCode;
        }
        string url = "http://127.0.0.1:" + port + "/";
        var listener = new System.Net.Sockets.TcpListener(IPAddress.Loopback, port);
        try {
            listener.ExclusiveAddressUse = true;
            listener.Start();
        } finally { listener.Stop(); }
        Console.WriteLine("浏览器地址  " + url);
        Console.WriteLine(@"首次登录请打开 config\deploy.yaml，复制 Backend 下的 Password，点击登录或按回车。");
        Console.WriteLine("先在界面内暂停任务，再按 Ctrl+C 退出。");
        using (var server = Python("gui.py --port " + port)) {
            if (browser) OpenWhenReady(server, url);
            server.WaitForExit();
            return server.ExitCode;
        }
    }

    static int Main(string[] args) {
        Console.OutputEncoding = new UTF8Encoding(false);
        int status = 1;
        try { using (Upgrade.Lock(Root)) status = Run(args); }
        catch (Exception e) { Console.Error.WriteLine(e.Message); }
        if ((Helper || status != 0) && args.Length == 0 && !Console.IsInputRedirected) {
            if (status != 0) Console.Error.WriteLine("操作失败。请检查网络、端口或目录权限，参阅 START.md 后重试。");
            else Console.WriteLine("更新检查完成。请使用 SWAS.exe 启动。");
            Console.WriteLine("按回车退出。");
            Console.ReadLine();
        }
        return status;
    }
}
