param([int]$Seconds = 75, [string]$OutFile = "dbgout.txt")

$src = @"
using System;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

public static class DbgListener {
    public static void Run(int seconds, string outFile) {
        using (var bufferReady = new EventWaitHandle(false, EventResetMode.AutoReset, "DBWIN_BUFFER_READY"))
        using (var dataReady = new EventWaitHandle(false, EventResetMode.AutoReset, "DBWIN_DATA_READY"))
        using (var mmf = MemoryMappedFile.CreateNew("DBWIN_BUFFER", 4096))
        using (var view = mmf.CreateViewAccessor(0, 4096))
        using (var sw = new StreamWriter(outFile, false, Encoding.UTF8)) {
            var end = DateTime.UtcNow.AddSeconds(seconds);
            bufferReady.Set();
            var bytes = new byte[4096 - 4];
            while (DateTime.UtcNow < end) {
                if (dataReady.WaitOne(500)) {
                    int pid = view.ReadInt32(0);
                    view.ReadArray(4, bytes, 0, bytes.Length);
                    int len = Array.IndexOf(bytes, (byte)0);
                    if (len < 0) len = bytes.Length;
                    string msg = Encoding.Default.GetString(bytes, 0, len);
                    sw.WriteLine("[" + pid + "] " + msg.TrimEnd('\r', '\n'));
                    sw.Flush();
                    bufferReady.Set();
                }
            }
        }
    }
}
"@
Add-Type -TypeDefinition $src
[DbgListener]::Run($Seconds, $OutFile)
Write-Output "listener done -> $OutFile"
