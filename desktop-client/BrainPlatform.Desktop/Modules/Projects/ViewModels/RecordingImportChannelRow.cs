using System.Globalization;
using BrainPlatform.Desktop.Modules.Projects.Storage;

namespace BrainPlatform.Desktop.Modules.Projects.ViewModels;

/// <summary>Reactive row view-model for a signal channel in the EDF/BDF import preview table.</summary>
public sealed class RecordingImportChannelRow : ObservableObject
{
    private readonly Action? onStateChanged;
    private string scientificLabel = string.Empty;
    private string role = "auto";
    private bool showInReview = true;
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
        role = channel.CanCalibrate && channel.Transducer.Trim().Equals("EEG", StringComparison.OrdinalIgnoreCase)
            ? "eeg" : Channel.Contains("EKG", StringComparison.OrdinalIgnoreCase) || Channel.Contains("ECG", StringComparison.OrdinalIgnoreCase)
            ? "ecg" : channel.Transducer.Trim().Equals("EMG", StringComparison.OrdinalIgnoreCase) ? "emg" : "auto";
        if (role is "ecg" or "emg" or "dedicated_eog")
        {
            scientificLabel = "未指定";
            showInReview = false;
        }
        else
        {
            scientificLabel = Channel.Trim();
            if (channel.Transducer.Trim().Equals("EEG", StringComparison.OrdinalIgnoreCase) &&
                scientificLabel.StartsWith("E ", StringComparison.OrdinalIgnoreCase))
                scientificLabel = scientificLabel[2..].Trim();
            else if (scientificLabel.StartsWith("EEG ", StringComparison.OrdinalIgnoreCase))
                scientificLabel = scientificLabel[4..].Trim();
        }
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

    public string ScientificLabel
    {
        get => scientificLabel;
        set
        {
            if (!SetProperty(ref scientificLabel, value)) return;
            RaisePropertyChanged(nameof(RawMontageLabel));
            onStateChanged?.Invoke();
        }
    }

    public string Role
    {
        get => role;
        set
        {
            if (!SetProperty(ref role, value)) return;
            RaisePropertyChanged(nameof(RawMontageLabel));
            onStateChanged?.Invoke();
        }
    }

    public bool ShowInReview
    {
        get => showInReview;
        set
        {
            if (!SetProperty(ref showInReview, value)) return;
            onStateChanged?.Invoke();
        }
    }

    public bool IsOriginalBipolar => TrySplitBipolar(StripModalityPrefix(Channel), out _, out _);

    public string RawMontageLabel => ComputeRawMontageLabel();

    public bool TryValidateElectrode(out string? error)
    {
        var edited = (scientificLabel ?? string.Empty).Trim();
        var isAux = role is "ecg" or "emg" or "dedicated_eog" or "unconfirmed";
        if (isAux && (string.IsNullOrWhiteSpace(edited) || edited == "未指定"))
        {
            error = null;
            return true;
        }
        if (string.IsNullOrWhiteSpace(edited) || edited == "未指定")
        {
            error = $"请填写 {Label} 的电极名称。";
            return false;
        }
        if (IsGroundToken(edited))
        {
            error = $"{Label} 不能将 GND 作为电极或参考。";
            return false;
        }
        if (IsOriginalBipolar && !TrySplitBipolar(edited, out var pos, out var neg))
        {
            error = $"{Label} 为原始双极通道，请以「正端 / 负端」形式填写（或保留 {StripModalityPrefix(Channel)}），不能改为单端电极。";
            return false;
        }
        if (TrySplitBipolar(edited, out var p, out var n) && (string.Equals(p, n, StringComparison.OrdinalIgnoreCase) || IsGroundToken(p) || IsGroundToken(n)))
        {
            error = $"{Label} 的双极正负端必须不同且不能为 GND。";
            return false;
        }
        error = null;
        return true;
    }

    private string ComputeRawMontageLabel()
    {
        if (role is "ecg" or "emg" or "dedicated_eog") return "原始信号";
        var cleaned = StripModalityPrefix(Channel);
        if (TrySplitBipolar(cleaned, out var bp, out var bn)) return $"{bp}-{bn} · 双极";
        var dash = cleaned.IndexOf('-');
        if (dash > 0 && dash < cleaned.Length - 1)
        {
            var left = cleaned[..dash].Trim();
            var right = cleaned[(dash + 1)..].Trim();
            var rightUpper = right.ToUpperInvariant();
            if (rightUpper == "LE") return $"{left}-LE · 参考待核实";
            if (rightUpper is "GND" or "GROUND") return $"{left} · GND 不能作参考";
            if (rightUpper is "REF" or "AVG" or "CAR" or "A1" or "A2" or "M1" or "M2") return $"{left} · 标签提示 {right}";
        }
        if (role == "unconfirmed") return "原始信号";
        var display = string.IsNullOrWhiteSpace(scientificLabel) || scientificLabel == "未指定" ? cleaned : scientificLabel.Trim();
        return string.IsNullOrWhiteSpace(display) ? "原始信号" : $"{display} · 参考未知";
    }

    private static string StripModalityPrefix(string label)
    {
        var text = (label ?? string.Empty).Trim();
        if (text.StartsWith("EEG ", StringComparison.OrdinalIgnoreCase)) return text[4..].Trim();
        if (text.StartsWith("E ", StringComparison.OrdinalIgnoreCase)) return text[2..].Trim();
        return text;
    }

    private static bool IsGroundToken(string token)
    {
        var upper = token.Trim().ToUpperInvariant();
        return upper is "GND" or "GROUND";
    }

    private static bool TrySplitBipolar(string text, out string positive, out string negative)
    {
        positive = string.Empty;
        negative = string.Empty;
        foreach (var sep in new[] { '/', '-' })
        {
            var idx = text.IndexOf(sep);
            if (idx <= 0 || idx >= text.Length - 1) continue;
            var left = text[..idx].Trim();
            var right = text[(idx + 1)..].Trim();
            var rightUpper = right.ToUpperInvariant();
            if (string.IsNullOrWhiteSpace(left) || string.IsNullOrWhiteSpace(right)) continue;
            if (rightUpper is "REF" or "AVG" or "CAR" or "LE" or "A1" or "A2" or "M1" or "M2" or "GND" or "GROUND") continue;
            positive = left;
            negative = right;
            return true;
        }
        return false;
    }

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
