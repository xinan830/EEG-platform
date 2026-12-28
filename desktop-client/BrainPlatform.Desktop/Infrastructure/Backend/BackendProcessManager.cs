using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Text.Json;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;

namespace BrainPlatform.Desktop.Infrastructure.Backend;

/// <summary>
/// 负责在 WPF 启动时拉起后端进程，并在退出时关闭它。
/// 打包发布时后端可执行文件位于 &lt;AppDir&gt;\backend\brain_backend.exe。
/// 开发模式下（后端可执行不存在）不做任何操作，假设后端已手动启动。
/// </summary>
public sealed class BackendProcessManager : IDisposable
{
    private const string BackendRelativePath = @"backend\brain_backend.exe";
    private const string BackendUrl = "http://127.0.0.1:8000/api/health";
    private const int MaxWaitMs = 20_000;
    private const int PollIntervalMs = 300;

    private Process? _process;
    private StreamWriter? _ownerPipe;
    private bool _ownsProcess;
    private int? _ownedProcessId;
    private bool _disposed;
    public bool OwnsBackendProcess => _process is not null && _ownsProcess;

    /// <summary>
    /// 如果打包后的后端可执行文件存在，启动它并等待就绪。
    /// </summary>
    /// <returns>true = 后端已就绪；false = 跳过（开发模式或启动失败）</returns>
    public async Task<bool> StartAndWaitAsync(CancellationToken cancellationToken = default)
    {
        var exePath = GetBackendExePath();
        DesktopLog.Info($"backend_start_requested packaged={(exePath is not null)}");
        if (exePath is null)
        {
            // 开发模式：不存在打包后端，期望开发者手动启动
            return false;
        }

        if (await IsHealthyAsync(cancellationToken))
        {
            _process = TryRecoverOwnedProcess(exePath);
            _ownsProcess = _process is not null;
            _ownedProcessId = _process?.Id;
            return true;
        }

        var psi = new ProcessStartInfo(exePath)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            WorkingDirectory = Path.GetDirectoryName(exePath)!,
        };
        psi.Environment["BRAIN_OWNER_STDIN"] = "1";

        _process = Process.Start(psi)
            ?? throw new InvalidOperationException("无法启动后端进程");
        _ownerPipe = _process.StandardInput;
        _ownsProcess = true;
        _ownedProcessId = _process.Id;
        WriteOwnershipMarker(exePath, _process.Id);

        var ready = await WaitForHealthyAsync(cancellationToken);
        DesktopLog.Info($"backend_start_completed ready={ready}");
        return ready;
    }

    /// <summary>
    /// 轮询 /api/health 直到后端就绪或超时。
    /// </summary>
    private static async Task<bool> WaitForHealthyAsync(CancellationToken cancellationToken)
    {
        using var http = new HttpClient(new DiagnosticHttpMessageHandler(new HttpClientHandler()))
        { Timeout = TimeSpan.FromMilliseconds(1500) };
        var deadline = DateTimeOffset.UtcNow.AddMilliseconds(MaxWaitMs);

        while (DateTimeOffset.UtcNow < deadline)
        {
            cancellationToken.ThrowIfCancellationRequested();
            try
            {
                using var resp = await http.GetAsync(BackendUrl, cancellationToken);
                if (resp.IsSuccessStatusCode)
                    return true;
            }
            catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException)
            {
                // 后端还没起来，继续等
            }

            await Task.Delay(PollIntervalMs, cancellationToken);
        }

        return false;
    }

    private static async Task<bool> IsHealthyAsync(CancellationToken cancellationToken)
    {
        using var http = new HttpClient(new DiagnosticHttpMessageHandler(new HttpClientHandler()))
        { Timeout = TimeSpan.FromMilliseconds(700) };
        try
        {
            using var response = await http.GetAsync(BackendUrl, cancellationToken);
            return response.IsSuccessStatusCode;
        }
        catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException)
        {
            DesktopLog.Warning("backend_health_check_failed");
            return false;
        }
    }

    /// <summary>
    /// 返回打包后后端可执行文件的完整路径；
    /// 若文件不存在（开发模式）则返回 null。
    /// </summary>
    private static string? GetBackendExePath()
    {
        var appDir = AppContext.BaseDirectory;
        var candidate = Path.Combine(appDir, BackendRelativePath);
        return File.Exists(candidate) ? candidate : null;
    }

    private static Process? TryRecoverOwnedProcess(string executablePath)
    {
        var markerPath = GetOwnershipMarkerPath();
        if (!File.Exists(markerPath)) return null;
        try
        {
            var marker = JsonSerializer.Deserialize<BackendOwnershipMarker>(File.ReadAllText(markerPath));
            if (marker is null || marker.ProcessId <= 0 ||
                !string.Equals(marker.ExecutablePath, executablePath, StringComparison.OrdinalIgnoreCase))
                return null;
            var process = Process.GetProcessById(marker.ProcessId);
            if (process.HasExited) return null;
            if (!string.Equals(process.MainModule?.FileName, executablePath, StringComparison.OrdinalIgnoreCase))
            {
                process.Dispose();
                return null;
            }
            return process;
        }
        catch (Exception exception) when (exception is IOException or JsonException or ArgumentException or InvalidOperationException or System.ComponentModel.Win32Exception)
        {
            DesktopLog.Warning("backend_ownership_recovery_failed");
            return null;
        }
    }

    private static string GetOwnershipMarkerPath() => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "BrainPlatform", "backend-owner.json");

    private static void WriteOwnershipMarker(string executablePath, int processId)
    {
        var path = GetOwnershipMarkerPath();
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var marker = new BackendOwnershipMarker(processId, executablePath);
        File.WriteAllText(path, JsonSerializer.Serialize(marker));
    }

    private void ClearOwnershipMarkerIfOwnedProcessStopped()
    {
        if (!_ownedProcessId.HasValue) return;
        var path = GetOwnershipMarkerPath();
        try
        {
            if (!File.Exists(path)) return;
            var marker = JsonSerializer.Deserialize<BackendOwnershipMarker>(File.ReadAllText(path));
            if (marker?.ProcessId == _ownedProcessId.Value) File.Delete(path);
        }
        catch (Exception exception) when (exception is IOException or JsonException)
        {
            DesktopLog.Warning("backend_ownership_marker_cleanup_failed");
        }
    }

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;

        var stopped = !_ownsProcess || _process is null;
        try
        {
            if (_ownsProcess && _process is { HasExited: false })
            {
                if (_ownerPipe is not null)
                {
                    // Signal explicitly even if another process inherited a writer.
                    // Closing the pipe alone still covers an unexpected owner exit.
                    try
                    {
                        using (_ownerPipe)
                        {
                            _ownerPipe.BaseStream.WriteByte(1);
                            _ownerPipe.BaseStream.Flush();
                        }
                    }
                    catch (Exception ex) when (ex is IOException or InvalidOperationException)
                    {
                        DesktopLog.Warning("backend_owner_pipe_close_failed");
                    }
                }
                if (!_process.WaitForExit(10_000))
                {
                    DesktopLog.Warning("backend_process_exit_timeout");
                    try { _process.Kill(entireProcessTree: true); }
                    catch (InvalidOperationException) { }
                    _process.WaitForExit(2_000);
                }
                stopped = _process.HasExited;
            }
            else if (_ownsProcess) stopped = true;
        }
        catch
        {
            // 进程可能已经退出，忽略
            DesktopLog.Warning("backend_process_dispose_failed");
        }
        finally
        {
            if (stopped) ClearOwnershipMarkerIfOwnedProcessStopped();
            _process?.Dispose();
            _ownerPipe = null;
            _process = null;
            _ownsProcess = false;
            _ownedProcessId = null;
        }
    }

    private sealed record BackendOwnershipMarker(int ProcessId, string ExecutablePath);
}
