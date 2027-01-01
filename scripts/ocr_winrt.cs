// ocr_winrt.cs — MWCE OCR 辅助（WinRT Windows.Media.Ocr）的 .NET Framework 控制台实现。
// 为什么要它：scripts/ocr.ps1 原来用 PowerShell 的 WinRT 类型投影（[Windows.Storage.StorageFile, ..., ContentType=WindowsRuntime]）。
//   如果本机 powershell.exe 被 IFEO 重定向到 PowerShell 7（`HKLM\...\Image File Execution Options\powershell.exe` 的 Debugger →
//   pwsh-redirect.exe），PS7 不支持这种 WinRT 类型字面量 → 报 "Unable to find type ..."。此时 ocr.ps1 会回退到本程序：
//   用 .NET Framework 的 csc.exe（v4.0.30319，WinRT 投影是内建的）把本文件现场编译到 %TEMP%\mwce_ocr\ 再调用。
// 用法：ocr_winrt.exe <图片路径> [-Boxes]
// 输出（UTF-8 无 BOM，每行一条）：
//   默认：每行识别文本
//   -Boxes：LINE<TAB>x<TAB>y<TAB>w<TAB>h<TAB>行文字   （整行外接框）
//           WORD<TAB>x<TAB>y<TAB>w<TAB>h<TAB>词文字   （行内每个词/字的外接框）
// 坐标单位=图片像素（左上原点），与 ocr.ps1 原实现一致。
// 实现备注：不用 async/await + AsTask（那会拖进 System.Runtime.WindowsRuntime 对 Windows.winmd 门面的依赖），
//   改为直接轮询 IAsyncOperation.Status + GetResults()，只依赖 WinMetadata 下各个 winmd。
using System;
using System.IO;
using System.Text;
using System.Threading;
using Windows.Foundation;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Storage;
using Windows.Storage.Streams;

static class OcrWinRT
{
    static int Main(string[] args)
    {
        try
        {
            return Run(args);
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine(ex.ToString());
            return 1;
        }
    }

    static T Wait<T>(IAsyncOperation<T> op)
    {
        while (op.Status == AsyncStatus.Started) Thread.Sleep(10);
        if (op.Status == AsyncStatus.Error) throw op.ErrorCode;
        if (op.Status == AsyncStatus.Canceled) throw new OperationCanceledException();
        return op.GetResults();
    }

    static int Run(string[] args)
    {
        Console.OutputEncoding = new UTF8Encoding(false);
        if (args.Length < 1)
        {
            Console.Error.WriteLine("usage: ocr_winrt.exe <image path> [-Boxes]");
            return 1;
        }
        bool boxes = false;
        for (int i = 1; i < args.Length; i++)
        {
            if (string.Equals(args[i], "-Boxes", StringComparison.OrdinalIgnoreCase)) boxes = true;
        }
        string full = Path.GetFullPath(args[0]);
        StorageFile file = Wait(StorageFile.GetFileFromPathAsync(full));
        using (IRandomAccessStream stream = Wait(file.OpenAsync(FileAccessMode.Read)))
        {
            BitmapDecoder decoder = Wait(BitmapDecoder.CreateAsync(stream));
            using (SoftwareBitmap bitmap = Wait(decoder.GetSoftwareBitmapAsync()))
            {
                OcrEngine engine = OcrEngine.TryCreateFromUserProfileLanguages();
                if (engine == null)
                {
                    Console.Error.WriteLine("NO_OCR_ENGINE");
                    return 2;
                }
                OcrResult result = Wait(engine.RecognizeAsync(bitmap));
                string tab = "\t";
                foreach (OcrLine line in result.Lines)
                {
                    string lineText = Clean(line.Text);
                    if (!boxes)
                    {
                        Console.WriteLine(lineText);
                        continue;
                    }
                    double minX = double.MaxValue, minY = double.MaxValue, maxX = 0, maxY = 0;
                    foreach (OcrWord w in line.Words)
                    {
                        Rect r = w.BoundingRect;
                        if (r.X < minX) minX = r.X;
                        if (r.Y < minY) minY = r.Y;
                        if (r.X + r.Width > maxX) maxX = r.X + r.Width;
                        if (r.Y + r.Height > maxY) maxY = r.Y + r.Height;
                    }
                    if (maxX < minX) continue;
                    Console.WriteLine(string.Join(tab, new string[] {
                        "LINE", ((int)minX).ToString(), ((int)minY).ToString(),
                        ((int)(maxX - minX)).ToString(), ((int)(maxY - minY)).ToString(), lineText }));
                    foreach (OcrWord w in line.Words)
                    {
                        Rect r = w.BoundingRect;
                        Console.WriteLine(string.Join(tab, new string[] {
                            "WORD", ((int)r.X).ToString(), ((int)r.Y).ToString(),
                            ((int)r.Width).ToString(), ((int)r.Height).ToString(), Clean(w.Text) }));
                    }
                }
            }
        }
        return 0;
    }

    static string Clean(string s)
    {
        if (s == null) return "";
        return System.Text.RegularExpressions.Regex.Replace(s, "[\t\r\n]+", " ");
    }
}
