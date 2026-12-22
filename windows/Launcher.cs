using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.NetworkInformation;
using System.Reflection;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

[assembly: AssemblyTitle("PaperRepro 启动器")]
[assembly: AssemblyProduct("PaperRepro")]
[assembly: AssemblyVersion("0.4.1.0")]
[assembly: AssemblyFileVersion("0.4.1.0")]

internal static class Launcher
{
    private const string Product = "PaperRepro";
    private const string ApiTitle = "PaperRepro API";
    private const int Port = 8791;
    private static readonly string Url = "http://127.0.0.1:" + Port;

    [STAThread]
    private static int Main()
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string logDirectory = Directory.Exists(@"D:\")
            ? @"D:\ZIAN_Cache\PaperRepro\launcher"
            : Path.Combine(root, ".launcher");
        string log = Path.Combine(logDirectory, "backend.log");

        try
        {
            using (var mutex = new Mutex(false, @"Local\paper_repro_8791"))
            {
                bool entered;
                try { entered = mutex.WaitOne(TimeSpan.FromSeconds(90)); }
                catch (AbandonedMutexException) { entered = true; }
                if (!entered)
                    throw new InvalidOperationException("启动仍在进行，请稍后重试。");
                try
                {
                    EnsureBackend(root, logDirectory, log);
                }
                finally { mutex.ReleaseMutex(); }
            }
            Process.Start(new ProcessStartInfo(Url) { UseShellExecute = true });
            return 0;
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message + "\r\n\r\n项目地址 " + Url
                + "\r\n后端日志 " + log, Product + " 启动失败",
                MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static void EnsureBackend(string root, string logDirectory, string log)
    {
        if (IsReady()) return;

        // A process may already be starting, or another program may own this port.
        // Wait for the expected API and leave an unrelated process undisturbed.
        if (PortInUse())
        {
            for (int i = 0; i < 30; i++)
            {
                if (IsReady()) return;
                Thread.Sleep(500);
            }
            throw new InvalidOperationException("端口 " + Port
                + " 已被占用，但对应的后端未正常响应。请检查正在运行的服务。");
        }

        string python = Path.Combine(root, @".venv\Scripts\python.exe");
        string entry = Path.Combine(root, @"windows\backend.py");
        if (!File.Exists(python) || !File.Exists(entry))
            throw new FileNotFoundException("未找到项目 Python 环境或后端入口。请将 EXE 放在原项目根目录，并按 README 安装依赖。");

        Directory.CreateDirectory(logDirectory);
        var start = new ProcessStartInfo
        {
            FileName = python,
            Arguments = "-X utf8 -u \"" + entry + "\" " + Port + " \"" + log + "\"",
            WorkingDirectory = root,
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden
        };

        using (Process process = Process.Start(start))
        {
            var timer = Stopwatch.StartNew();
            while (timer.Elapsed < TimeSpan.FromSeconds(75))
            {
                if (IsReady()) return;
                if (process.HasExited)
                    throw new InvalidOperationException("后端启动失败，退出代码 " + process.ExitCode + "。请查看日志。");
                Thread.Sleep(350);
            }
        }
        throw new TimeoutException("后端在 75 秒内未就绪，请查看日志，稍后可再次双击。");
    }

    private static bool PortInUse()
    {
        return IPGlobalProperties.GetIPGlobalProperties()
            .GetActiveTcpListeners().Any(address => address.Port == Port);
    }

    private static bool IsReady()
    {
        try
        {
            var serializer = new JavaScriptSerializer { MaxJsonLength = 8 * 1024 * 1024 };
            var schema = serializer.DeserializeObject(Get("/openapi.json"))
                as System.Collections.Generic.Dictionary<string, object>;
            if (schema == null || !schema.ContainsKey("info")) return false;
            var info = schema["info"] as System.Collections.Generic.Dictionary<string, object>;
            if (info == null || !info.ContainsKey("title") || (string)info["title"] != ApiTitle) return false;
            var health = serializer.DeserializeObject(Get("/api/health"))
                as System.Collections.Generic.Dictionary<string, object>;
            return health != null && health.ContainsKey("status") && (string)health["status"] == "ok";
        }
        catch (WebException) { return false; }
        catch (InvalidOperationException) { return false; }
        catch (ArgumentException) { return false; }
        catch (InvalidCastException) { return false; }
    }

    private static string Get(string path)
    {
        var request = (HttpWebRequest)WebRequest.Create(Url + path);
        request.Proxy = null;
        request.Timeout = 1500;
        request.ReadWriteTimeout = 1500;
        request.AllowAutoRedirect = false;
        using (var response = request.GetResponse())
        using (var reader = new StreamReader(response.GetResponseStream()))
            return reader.ReadToEnd();
    }
}
