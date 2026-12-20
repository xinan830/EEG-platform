using BrainPlatform.Desktop.Modules.Review.Export;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    private IRecordingSignalExportClient? signalExportClient;
    private CancellationTokenSource? signalExportCancellation;
    private string signalExportStatus = "";
    public string SignalExportStatus
    {
        get => signalExportStatus;
        private set => SetProperty(ref signalExportStatus, value);
    }
    public bool IsSignalExporting => signalExportCancellation is not null;
    public string SignalExportButtonText => IsSignalExporting ? "取消导出" : "导出";
    public void CancelSignalExport() => signalExportCancellation?.Cancel();

    public async Task ExportRecordingAsync(string targetPath, string format,
        CancellationToken cancellationToken = default)
    {
        if (IsSignalExporting) throw new InvalidOperationException("正在导出录音，请等待完成或取消。");
        var client = signalExportClient ?? throw new InvalidOperationException("当前页面未配置后端导出服务。");
        var directory = analysisRecordingDirectory;
        var registeredId = analysisRecording?.Id;
        if (string.IsNullOrWhiteSpace(directory) && string.IsNullOrWhiteSpace(registeredId))
            throw new InvalidOperationException("未找到原始录音目录或已注册录音身份。");
        using var cancellation = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken, analysisLifetime.Token);
        signalExportCancellation = cancellation;
        RaisePropertyChanged(nameof(IsSignalExporting));
        RaisePropertyChanged(nameof(SignalExportButtonText));
        SignalExportStatus = "正在导出整段原始录音…";
        try
        {
            await RecordingReviewSignalExporter.ExportAsync(targetPath, format,
                (stream, token) => !string.IsNullOrWhiteSpace(directory)
                    ? client.DownloadRawSignalExportAsync(directory, format, stream, token)
                    : client.DownloadRegisteredRecordingSignalExportAsync(registeredId!, format, stream, token),
                cancellation.Token);
            SignalExportStatus = "整段录音已导出。";
            if (notifications is not null) await notifications.PublishSuccessAsync(SignalExportStatus);
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested)
        {
            SignalExportStatus = "导出已取消。";
            if (!analysisLifetime.IsCancellationRequested && notifications is not null)
                await notifications.PublishInformationAsync(SignalExportStatus);
        }
        catch
        {
            SignalExportStatus = "导出失败。";
            throw;
        }
        finally
        {
            signalExportCancellation = null;
            RaisePropertyChanged(nameof(IsSignalExporting));
            RaisePropertyChanged(nameof(SignalExportButtonText));
        }
    }

    public void ReportSignalExportError(Exception exception) => ReportCommandError(exception);
}
