using System.Globalization;
using BrainPlatform.Desktop.Modules.Projects.Storage;

namespace BrainPlatform.Desktop.Modules.Projects.ViewModels;

/// <summary>Reactive row view-model for a signal channel in the EDF/BDF import preview table.</summary>
public sealed class RecordingImportChannelRow : ObservableObject
{
    private readonly Action? onStateChanged;
    private string physicalMin;
    private string physicalMax;
    private bool isFlagged;
    private bool isModified;
    private bool hasValidationError;
    private string validationError = string.Empty;

    public RecordingImportChannelRow(EdfBdfImportChannel channel, Action? onStateChanged = null)
    {
        this.onStateChanged = onStateChanged;
        Index = channel.Index + 1;
        Channel = channel.Label;
        Label = string.IsNullOrWhiteSpace(channel.Label) ? "（未命名信号）" : channel.Label;
        IsSignal = !channel.IsAnnotation;
        ScientificLabel = Channel.Trim();
        if (channel.Transducer.Trim().Equals("EEG", StringComparison.OrdinalIgnoreCase) &&
            ScientificLabel.StartsWith("E ", StringComparison.OrdinalIgnoreCase))
            ScientificLabel = ScientificLabel[2..].Trim();
        Role = channel.CanCalibrate && channel.Transducer.Trim().Equals("EEG", StringComparison.OrdinalIgnoreCase)
            ? "eeg" : Channel.Contains("EKG", StringComparison.OrdinalIgnoreCase) || Channel.Contains("ECG", StringComparison.OrdinalIgnoreCase)
            ? "ecg" : channel.Transducer.Trim().Equals("EMG", StringComparison.OrdinalIgnoreCase) ? "emg" : "auto";
        Unit = string.IsNullOrWhiteSpace(channel.Unit) ? "未知" : channel.Unit;
        SourceMin = channel.PhysicalMin;
        SourceMax = channel.PhysicalMax;
        OriginalMin = Format(channel.PhysicalMin);
        OriginalMax = Format(channel.PhysicalMax);
        OriginalRange = $"{OriginalMin} ~ {OriginalMax}";
        physicalMin = OriginalMin;
        physicalMax = OriginalMax;
        CanCalibrate = channel.CanCalibrate && !channel.IsAnnotation;
        SamplingRateText = $"{channel.SamplingRateHz.ToString("0.###", CultureInfo.InvariantCulture)} Hz";
        DigitalRange = $"{channel.DigitalMin} ~ {channel.DigitalMax}";
        CompactDetails = BuildCompactDetails(channel);
        DetailsToolTip = BuildDetailsToolTip(channel);
        ReevaluateState(notify: false);
    }

    public bool IsSignal { get; }
    public string ScientificLabel { get; set; }
    public string Role { get; set; }
    public bool ShowInReview { get; set; } = true;

    public int Index { get; }
    public string Channel { get; }
    public string Label { get; }
    public string Unit { get; }
    public double SourceMin { get; }
    public double SourceMax { get; }
    public string OriginalMin { get; }
    public string OriginalMax { get; }
    public string OriginalRange { get; }
    public string SamplingRateText { get; }
    public string DigitalRange { get; }
    public string CompactDetails { get; }
    public string DetailsToolTip { get; }
    public bool CanCalibrate { get; }

    public string PhysicalMin
    {
        get => physicalMin;
        set
        {
            if (!SetProperty(ref physicalMin, value)) return;
            ReevaluateState(notify: true);
        }
    }

    public string PhysicalMax
    {
        get => physicalMax;
        set
        {
            if (!SetProperty(ref physicalMax, value)) return;
            ReevaluateState(notify: true);
        }
    }

    public bool IsFlagged
    {
        get => isFlagged;
        set
        {
            if (!SetProperty(ref isFlagged, value)) return;
            onStateChanged?.Invoke();
        }
    }

    public bool IsModified
    {
        get => isModified;
        private set => SetProperty(ref isModified, value);
    }

    public bool HasValidationError
    {
        get => hasValidationError;
        private set => SetProperty(ref hasValidationError, value);
    }

    public string ValidationError
    {
        get => validationError;
        private set => SetProperty(ref validationError, value);
    }

    public bool CanReset =>
        CanCalibrate && (IsModified || HasValidationError || physicalMin != OriginalMin || physicalMax != OriginalMax);

    public void ResetToOriginal()
    {
        if (!CanCalibrate) return;
        ApplyRange(OriginalMin, OriginalMax);
    }

    public void ApplyRange(string minText, string maxText)
    {
        if (!CanCalibrate) return;
        var minChanged = SetProperty(ref physicalMin, minText, nameof(PhysicalMin));
        var maxChanged = SetProperty(ref physicalMax, maxText, nameof(PhysicalMax));
        if (!minChanged && !maxChanged) return;
        ReevaluateState(notify: true);
    }

    public bool TryBuildOverride(out double minimum, out double maximum, out string? error)
    {
        minimum = 0;
        maximum = 0;
        error = null;
        if (!CanCalibrate) return false;

        if (!TryParseBounds(out minimum, out maximum, out error))
            return false;

        if (minimum == SourceMin && maximum == SourceMax)
        {
            if (IsFlagged)
                error = $"请修正 {Label} 的文件头量程后再导入。";
            return false;
        }

        return true;
    }

    private void ReevaluateState(bool notify)
    {
        if (!CanCalibrate)
        {
            IsModified = false;
            HasValidationError = false;
            ValidationError = string.Empty;
        }
        else if (!TryParseBounds(out var min, out var max, out var error))
        {
            IsModified = false;
            HasValidationError = true;
            ValidationError = error ?? "请输入有效的物理量程。";
        }
        else
        {
            HasValidationError = false;
            ValidationError = string.Empty;
            IsModified = min != SourceMin || max != SourceMax;
        }

        RaisePropertyChanged(nameof(CanReset));
        if (notify)
            onStateChanged?.Invoke();
    }

    private bool TryParseBounds(out double minimum, out double maximum, out string? error)
    {
        maximum = 0;
        if (!double.TryParse(physicalMin, NumberStyles.Float, CultureInfo.InvariantCulture, out minimum) ||
            !double.TryParse(physicalMax, NumberStyles.Float, CultureInfo.InvariantCulture, out maximum) ||
            !double.IsFinite(minimum) || !double.IsFinite(maximum) || minimum >= maximum)
        {
            error = $"{Label} 的物理最小值和最大值必须是有效数字，且最小值小于最大值。";
            return false;
        }

        error = null;
        return true;
    }

    private static string BuildCompactDetails(EdfBdfImportChannel channel)
    {
        var parts = new List<string>(2);
        if (!string.IsNullOrWhiteSpace(channel.Transducer))
            parts.Add(channel.Transducer.Trim());
        if (!string.IsNullOrWhiteSpace(channel.Prefilter))
            parts.Add($"预滤波 {channel.Prefilter.Trim()}");
        return parts.Count > 0 ? string.Join(" · ", parts) : $"{channel.SamplesPerRecord} 样本/记录";
    }

    private string BuildDetailsToolTip(EdfBdfImportChannel channel)
    {
        var transducer = string.IsNullOrWhiteSpace(channel.Transducer) ? "未注明" : channel.Transducer.Trim();
        var prefilter = string.IsNullOrWhiteSpace(channel.Prefilter) ? "无" : channel.Prefilter.Trim();
        return $"样本/记录：{channel.SamplesPerRecord}\n" +
               $"换能器：{transducer}\n" +
               $"文件头预滤波：{prefilter}\n" +
               $"数字范围：{DigitalRange}\n" +
               $"文件头量程：{OriginalRange} {Unit}";
    }

    private static string Format(double value) => value.ToString("0.################", CultureInfo.InvariantCulture);
}
