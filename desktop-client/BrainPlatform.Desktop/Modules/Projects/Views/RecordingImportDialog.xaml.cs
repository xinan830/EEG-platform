using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Projects.Api;
using BrainPlatform.Desktop.Modules.Projects.Storage;
using BrainPlatform.Desktop.Modules.Projects.ViewModels;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

/// <summary>Dialog for validating EDF/BDF headers, calibrating physical ranges, and importing recordings.</summary>
public sealed partial class RecordingImportDialog : Window
{
    private static readonly SolidColorBrush NeutralTextBrush = new(Color.FromRgb(0x47, 0x55, 0x69));
    private static readonly SolidColorBrush NeutralBgBrush = new(Color.FromRgb(0xF8, 0xFA, 0xFC));
    private static readonly SolidColorBrush NeutralBorderBrush = new(Color.FromRgb(0xE2, 0xE8, 0xF0));
    private static readonly SolidColorBrush SuccessTextBrush = new(Color.FromRgb(0x04, 0x78, 0x57));
    private static readonly SolidColorBrush SuccessBgBrush = new(Color.FromRgb(0xEC, 0xFD, 0xF5));
    private static readonly SolidColorBrush SuccessBorderBrush = new(Color.FromRgb(0xA7, 0xF3, 0xD0));
    private static readonly SolidColorBrush ErrorTextBrush = new(Color.FromRgb(0xB9, 0x1C, 0x1C));
    private static readonly SolidColorBrush ErrorBgBrush = new(Color.FromRgb(0xFE, 0xF2, 0xF2));
    private static readonly SolidColorBrush ErrorBorderBrush = new(Color.FromRgb(0xFE, 0xCA, 0xCA));
    private static readonly SolidColorBrush ModifiedSummaryBrush = new(Color.FromRgb(0x1D, 0x4E, 0xD8));

    private readonly ProjectWorkspaceViewModel workspace;
    private readonly string filePath;
    private readonly long fileLength;
    private CancellationTokenSource? uploadCancellation;
    private bool importCompleted;
    private List<RecordingImportChannelRow> calibrationRows = [];

    public RecordingImportDialog(ProjectWorkspaceViewModel workspace, string filePath, bool fromMat = false)
    {
        InitializeComponent();
        this.workspace = workspace;
        this.filePath = filePath;
        var info = new FileInfo(filePath);
        fileLength = info.Exists ? info.Length : 0;

        FormatBadgeText.Text = Path.GetExtension(filePath).TrimStart('.').ToUpperInvariant() is { Length: > 0 } ext ? ext : "EEG";
        FileNameText.Text = Path.GetFileName(filePath);
        FileNameText.ToolTip = filePath;
        FileSizeText.Text = FormatSize(fileLength);
        if (File.Exists(filePath + ".labels.json"))
            SidecarBadgeBorder.Visibility = Visibility.Visible;

        LoadHeaderPreview();
        if (fromMat) ShowMatSource();
        Loaded += OnDialogLoaded;
    }

    private void LoadHeaderPreview()
    {
        try
        {
            var preview = new EdfBdfImportPreviewReader().Read(filePath);
            HeaderStartTimeText.Text = $"文件头起始：{preview.StartDate} {preview.StartTime}".Trim();
            MetricChannelsText.Text = $"{preview.Channels.Count} 通道";
            MetricSamplingRateText.Text = preview.CommonSamplingRateHz is { } rate
                ? $"{rate.ToString("0.###", CultureInfo.InvariantCulture)} Hz"
                : "多采样率";
            MetricDurationText.Text = FormatDuration(preview.DurationSeconds);
            MetricRecordsText.Text = $"{preview.RecordCount} × {preview.RecordDurationSeconds.ToString("0.###", CultureInfo.InvariantCulture)} s";
            if (!string.IsNullOrWhiteSpace(preview.RecordingMode))
            {
                MetricModeText.Text = preview.RecordingMode;
                MetricModeContainer.Visibility = Visibility.Visible;
            }
            PreviewMetricsPanel.Visibility = Visibility.Visible;

            calibrationRows = preview.Channels
                .Select(channel => new RecordingImportChannelRow(channel, UpdateCalibrationSummary))
                .ToList();
            EditChannelsButton.IsEnabled = false;
            if (SidecarBadgeBorder.Visibility == Visibility.Visible)
                EditChannelsButton.ToolTip = "此文件使用配套导出快照，导入时校验并读取已保存的通道和导联。";
            PreviewChannelsList.ItemsSource = calibrationRows;
            ChannelCountBadgeText.Text = $"{calibrationRows.Count} 通道";
            BatchToggleButton.IsEnabled = calibrationRows.Any(row => row.CanCalibrate);
            UpdateCalibrationSummary();
        }
        catch (Exception exception) when (exception is IOException or InvalidDataException or OverflowException)
        {
            EditChannelsButton.IsEnabled = false;
            PreviewUnavailableText.Text = $"无法预览文件头：{exception.Message}。仍可尝试导入，后端会再次校验文件。";
            PreviewUnavailableBanner.Visibility = Visibility.Visible;
            ChannelTableHeader.Visibility = Visibility.Collapsed;
            BatchToggleButton.IsEnabled = false;
        }
    }

    private void OnHeaderMouseLeftButtonDown(object sender, MouseButtonEventArgs e)
    {
        if (e.LeftButton == MouseButtonState.Pressed) DragMove();
    }

    private void OnWindowPreviewKeyDown(object sender, KeyEventArgs e)
    {
        if (e.Key != Key.Escape) return;
        if (Keyboard.FocusedElement is DependencyObject focused && FindAncestor<ComboBox>(focused) is { IsDropDownOpen: true })
            return;
        e.Handled = true;
        OnCloseOrCancelClick(sender, e);
    }

    private async void OnDialogLoaded(object sender, RoutedEventArgs e)
    {
        var workHeight = SystemParameters.WorkArea.Height;
        if (workHeight > 0)
            DialogFrame.Height = Math.Min(640, Math.Max(520, workHeight - 48));

        ImportButton.IsEnabled = false;
        await Task.WhenAll(SubjectPicker.InitializeAsync(workspace, new()), LoadChannelSettingsAsync());
        if (IsVisible) ImportButton.IsEnabled = true;
    }

    private void OnCloseOrCancelClick(object sender, RoutedEventArgs e)
    {
        if (uploadCancellation is null)
        {
            DialogResult = importCompleted;
            return;
        }
        uploadCancellation.Cancel();
        SetStatus("正在取消导入…", NeutralTextBrush, NeutralBgBrush, NeutralBorderBrush);
    }

    private void OnToggleBatchRangeClick(object sender, RoutedEventArgs e)
    {
        BatchErrorText.Text = string.Empty;
        if (BatchRangePanel.Visibility == Visibility.Visible)
        {
            BatchRangePanel.Visibility = Visibility.Collapsed;
            return;
        }

        var firstVoltage = calibrationRows.FirstOrDefault(row => row.CanCalibrate);
        if (firstVoltage is not null && string.IsNullOrWhiteSpace(BatchMinBox.Text) && string.IsNullOrWhiteSpace(BatchMaxBox.Text))
        {
            BatchMinBox.Text = firstVoltage.PhysicalMin;
            BatchMaxBox.Text = firstVoltage.PhysicalMax;
        }
        BatchRangePanel.Visibility = Visibility.Visible;
        BatchMinBox.Focus();
    }

    private void OnCloseBatchRangeClick(object sender, RoutedEventArgs e)
    {
        BatchErrorText.Text = string.Empty;
        BatchRangePanel.Visibility = Visibility.Collapsed;
    }

    private void OnApplyBatchRangeClick(object sender, RoutedEventArgs e)
    {
        if (!double.TryParse(BatchMinBox.Text, NumberStyles.Float, CultureInfo.InvariantCulture, out var min) ||
            !double.TryParse(BatchMaxBox.Text, NumberStyles.Float, CultureInfo.InvariantCulture, out var max) ||
            !double.IsFinite(min) || !double.IsFinite(max) || min >= max)
        {
            BatchErrorText.Text = "请输入有效数字，且最小值须小于最大值。";
            return;
        }

        BatchErrorText.Text = string.Empty;
        var minText = min.ToString("0.################", CultureInfo.InvariantCulture);
        var maxText = max.ToString("0.################", CultureInfo.InvariantCulture);
        foreach (var row in calibrationRows)
        {
            if (row.CanCalibrate)
                row.ApplyRange(minText, maxText);
        }
        UpdateCalibrationSummary();
        BatchRangePanel.Visibility = Visibility.Collapsed;
    }

    private void OnResetAllRangesClick(object sender, RoutedEventArgs e)
    {
        foreach (var row in calibrationRows)
            row.ResetToOriginal();
        UpdateCalibrationSummary();
    }

    private void OnResetRowClick(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: RecordingImportChannelRow row })
        {
            row.ResetToOriginal();
            UpdateCalibrationSummary();
        }
    }

    private void UpdateCalibrationSummary()
    {
        var modifiedCount = calibrationRows.Count(row => row.IsModified);
        var invalidCount = calibrationRows.Count(row => row.HasValidationError);
        var anyResettable = calibrationRows.Any(row => row.CanReset);

        ModifiedCountBadge.Visibility = modifiedCount > 0 ? Visibility.Visible : Visibility.Collapsed;
        ModifiedCountText.Text = $"已修改 {modifiedCount}";
        InvalidCountBadge.Visibility = invalidCount > 0 ? Visibility.Visible : Visibility.Collapsed;
        InvalidCountText.Text = $"格式错误 {invalidCount}";
        ResetAllButton.Visibility = anyResettable ? Visibility.Visible : Visibility.Collapsed;

        if (invalidCount > 0)
        {
            FooterSummaryText.Text = $"有 {invalidCount} 个通道的物理量程格式无效，请修正后再导入。";
            FooterSummaryText.Foreground = ErrorTextBrush;
        }
        else if (modifiedCount > 0)
        {
            FooterSummaryText.Text = $"已调整 {modifiedCount} 个电压通道的导入物理量程，将作为校准覆盖提交。";
            FooterSummaryText.Foreground = ModifiedSummaryBrush;
        }
        else
        {
            FooterSummaryText.Text = "使用文件头默认物理量程校验并导入。";
            FooterSummaryText.Foreground = NeutralTextBrush;
        }
    }

    private async void OnImportClick(object sender, RoutedEventArgs e)
    {
        if (importCompleted)
        {
            DialogResult = true;
            return;
        }

        RecordingSubject selected;
        string? rangeOverridesJson;
        try
        {
            selected = SubjectPicker.Model.Selection;
            rangeOverridesJson = BuildPhysicalRangeOverrides();
        }
        catch (Exception exception)
        {
            SetStatus(exception.Message, ErrorTextBrush, ErrorBgBrush, ErrorBorderBrush);
            return;
        }

        uploadCancellation = new CancellationTokenSource();
        var maxBytes = Math.Max(1L, fileLength);
        UploadProgressBar.Maximum = maxBytes;
        UploadProgressBar.Value = 0;
        ProgressPercentText.Text = "0%";
        ProgressPanel.Visibility = Visibility.Visible;
        ResultCard.Visibility = Visibility.Collapsed;
        SetStatus("正在上传并校验脑电文件…", NeutralTextBrush, NeutralBgBrush, NeutralBorderBrush);
        SetControlsEnabled(false);

        var progress = new Progress<long>(sent =>
        {
            var clamped = Math.Min(sent, maxBytes);
            UploadProgressBar.Value = clamped;
            ProgressPercentText.Text = $"{Math.Clamp((int)Math.Round(clamped * 100d / maxBytes), 0, 100)}%";
        });

        try
        {
            var result = await workspace.ImportRecordingAsync(
                filePath,
                selected.SubjectId,
                selected.SubjectId is null ? selected.Code : null,
                progress,
                uploadCancellation.Token,
                selected.SubjectId is null ? selected.Name : null,
                selected.SubjectId is null ? selected.Sex : null,
                selected.AgeAtRecordingYears,
                rangeOverridesJson, useImportChannelSettings ? JsonSerializer.Serialize(new {
                    DeclareSharedReference = declareSharedReference,
                    ImportSignalRows = calibrationRows.Where(r => r.IsSignal).Select(r => new {
                        RawLabel = r.Channel, DisplayName = r.ScientificLabel, r.ScientificLabel, Role = r.ImportRole, r.ShowInReview })
                }) : null);

            importCompleted = true;
            UploadProgressBar.Value = maxBytes;
            ProgressPercentText.Text = "100%";
            ResultFactsText.Text =
                $"格式：{result.Extension.TrimStart('.').ToUpperInvariant()}   ·   " +
                $"采样率：{result.SamplingRateHz:0.##} Hz   ·   " +
                $"时长：{FormatDuration(result.DurationSeconds)}   ·   " +
                $"通道：{result.Channels.Count}";
            ResultChannelsText.Text = $"通道顺序：{string.Join("、", result.Channels)}";
            ResultCard.Visibility = Visibility.Visible;
            CalibrationPanel.Visibility = Visibility.Collapsed;
            ProgressPanel.Visibility = Visibility.Collapsed;
            SetStatus("文件已通过校验并成功导入项目。", SuccessTextBrush, SuccessBgBrush, SuccessBorderBrush);
            ImportButton.Content = "完成";
            CloseButton.Content = "关闭";
        }
        catch (OperationCanceledException)
        {
            ProgressPanel.Visibility = Visibility.Collapsed;
            SetStatus("导入已取消。", NeutralTextBrush, NeutralBgBrush, NeutralBorderBrush);
        }
        catch (ResearchProjectApiException exception) when (exception.Code == "RECORDING_CALIBRATION_REQUIRED")
        {
            ShowCalibrationInputs(exception.Details);
            ProgressPanel.Visibility = Visibility.Collapsed;
            SetStatus("文件头中有需要修正的量程。请依据设备或数据集资料修改上方量程，再重新导入。", ErrorTextBrush, ErrorBgBrush, ErrorBorderBrush);
        }
        catch (Exception exception)
        {
            ProgressPanel.Visibility = Visibility.Collapsed;
            SetStatus($"导入失败：{exception.Message}", ErrorTextBrush, ErrorBgBrush, ErrorBorderBrush);
        }
        finally
        {
            uploadCancellation.Dispose();
            uploadCancellation = null;
            SetControlsEnabled(!importCompleted);
            ImportButton.IsEnabled = true;
        }
    }

    private void SetControlsEnabled(bool enabled)
    {
        SubjectPicker.IsEnabled = enabled;
        CalibrationPanel.IsEnabled = enabled;
        PreviewChannelsList.IsEnabled = enabled;
        BatchRangePanel.IsEnabled = enabled;
        BatchToggleButton.IsEnabled = enabled && calibrationRows.Any(row => row.CanCalibrate);
        ResetAllButton.IsEnabled = enabled;
        ImportButton.IsEnabled = enabled;
    }

    private void SetStatus(string message, Brush foreground, Brush background, Brush border)
    {
        StatusText.Text = message;
        StatusText.Foreground = foreground;
        StatusBanner.Background = background;
        StatusBanner.BorderBrush = border;
        StatusBanner.Visibility = Visibility.Visible;
    }

    private void ShowCalibrationInputs(JsonElement? details)
    {
        if (details is not { ValueKind: JsonValueKind.Object } value ||
            !value.TryGetProperty("flagged_channels", out var channels) || channels.ValueKind != JsonValueKind.Array)
            return;

        var flagged = channels.EnumerateArray()
            .Select(item => item.GetProperty("channel").GetString())
            .Where(channel => !string.IsNullOrWhiteSpace(channel))
            .ToHashSet(StringComparer.OrdinalIgnoreCase);

        foreach (var row in calibrationRows)
            row.IsFlagged = flagged.Contains(row.Channel);

        CalibrationPanel.Visibility = Visibility.Visible;
        CalibrationNoticeText.Text = "系统发现以下标黄通道的文件头量程无效或超出保守校验范围，请依据设备/数据集说明修正后再重新导入。";
        ImportButton.Content = "使用校准量程重新导入";
        ImportButton.Width = 176;
    }

    private string? BuildPhysicalRangeOverrides()
    {
        if (calibrationRows.Count == 0) return null;
        var overrides = new Dictionary<string, double[]>();
        foreach (var row in calibrationRows)
        {
            if (row.TryBuildOverride(out var minimum, out var maximum, out var error))
            {
                overrides[row.Channel] = [minimum, maximum];
                continue;
            }

            if (!string.IsNullOrEmpty(error))
                throw new InvalidOperationException(error);
        }
        return overrides.Count == 0 ? null : JsonSerializer.Serialize(overrides);
    }

    private static string FormatSize(long bytes) => bytes switch
    {
        >= 1024 * 1024 => $"{bytes / (1024d * 1024d):0.##} MB",
        >= 1024 => $"{bytes / 1024d:0.#} KB",
        _ => $"{bytes} B",
    };

    private static string FormatDuration(double seconds)
    {
        var duration = TimeSpan.FromSeconds(Math.Max(0, seconds));
        return $"{(long)duration.TotalHours:00}:{duration.Minutes:00}:{duration.Seconds:00}";
    }

    private static T? FindAncestor<T>(DependencyObject? current) where T : DependencyObject
    {
        while (current is not null)
        {
            if (current is T match) return match;
            current = VisualTreeHelper.GetParent(current);
        }
        return null;
    }
}
