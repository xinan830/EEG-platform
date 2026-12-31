using System.IO;
using System.Text.Json;
using System.Windows;
using BrainPlatform.Desktop.Modules.Projects.Api;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

public sealed partial class RecordingImportDialog
{
    private bool useImportChannelSettings;
    private bool declareSharedReference;
    private readonly JsonElement? conversion;

    private string? BuildImportChannelSettings()
    {
        if (!useImportChannelSettings && !conversion.HasValue) return null;
        return JsonSerializer.Serialize(new
        {
            ConversionProvenance = conversion,
            DeclareSharedReference = declareSharedReference,
            ImportSignalRows = calibrationRows.Where(row => row.IsSignal).Select(row => new
            {
                RawLabel = row.Channel, DisplayName = row.ScientificLabel,
                row.ScientificLabel, Role = row.ImportRole, row.ShowInReview, row.Site, row.SecondaryUses
            })
        });
    }

    private void ShowMatSource()
    {
        FormatBadgeText.Text = conversion?.GetProperty("source_format").GetString() == "eeglab_set" ? "SET → BDF+" : "MAT → BDF+";
        HeaderStartTimeText.Text = "按文件相对时间导入，未使用采集日期。";
    }

    private async Task LoadChannelSettingsAsync()
    {
        var signals = calibrationRows.Where(row => row.IsSignal).ToArray();
        if (signals.Length == 0 || File.Exists(filePath + ".labels.json")) return;

        using var cancellation = new CancellationTokenSource();
        void CancelOnClose(object? sender, EventArgs args) => cancellation.Cancel();
        Closed += CancelOnClose;
        try
        {
            var headers = signals.Select(row => new ImportChannelHeader(row.Channel, row.SourceUnit)).ToArray();
            var suggestions = await workspace.InspectImportChannelsAsync(headers, cancellation.Token);
            cancellation.Token.ThrowIfCancellationRequested();
            if (!suggestions.Select(row => row.Label).SequenceEqual(headers.Select(row => row.Label), StringComparer.Ordinal))
                throw new InvalidDataException("通道识别结果与文件列顺序不符。");

            for (var i = 0; i < signals.Length; i++)
                signals[i].ApplySuggestion(suggestions[i]);
            useImportChannelSettings = signals.Any(row =>
                !row.ShowInReview || (row.Role == "eeg" && row.ScientificLabel != row.Channel));
            EditChannelsButton.IsEnabled = true;
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested) { }
        catch (Exception exception) when (!cancellation.IsCancellationRequested)
        {
            var instruction = conversion.HasValue ? "请重新打开文件核对通道。" : "导入时将由后端读取文件头。";
            SetStatus($"通道识别预览失败：{exception.Message}。{instruction}", ErrorTextBrush, ErrorBgBrush, ErrorBorderBrush);
        }
        finally
        {
            Closed -= CancelOnClose;
        }
    }

    private void OnEditChannels(object sender, RoutedEventArgs e)
    {
        var signals = calibrationRows.Where(row => row.IsSignal).ToArray();
        var original = signals.Select(r => (r.ScientificLabel, r.Role, r.ShowInReview, r.Site, r.UseAsEogProxy)).ToArray();
        var dialog = new ImportChannelsDialog(signals, declareSharedReference) { Owner = this };
        if (dialog.ShowDialog() != true)
        {
            for (var i = 0; i < signals.Length; i++)
            {
                signals[i].ScientificLabel = original[i].ScientificLabel;
                signals[i].Role = original[i].Role;
                signals[i].ShowInReview = original[i].ShowInReview;
                signals[i].Site = original[i].Site;
                signals[i].UseAsEogProxy = original[i].UseAsEogProxy;
            }
            return;
        }
        declareSharedReference = dialog.DeclareSharedReference;
        useImportChannelSettings = true;
    }
}
