using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
public static class Standin {
  public static int Main() {
    string dir = AppDomain.CurrentDomain.BaseDirectory;
    string mode = "sleep";
    try { mode = File.ReadAllText(Path.Combine(dir, "standin_mode.txt")).Trim(); } catch (Exception) { }
    bool child = Environment.GetEnvironmentVariable("AR_STANDIN_CHILD") == "1";
    if (!child && mode == "spawn") {
      var psi = new ProcessStartInfo(Process.GetCurrentProcess().MainModule.FileName);
      psi.UseShellExecute = false;
      psi.EnvironmentVariables["AR_STANDIN_CHILD"] = "1";
      Process.Start(psi);
      Thread.Sleep(350);
      return 0;
    }
    if (mode == "fail") { return 2; }
    Thread.Sleep(child ? 3800 : 4200);
    return 0;
  }
}