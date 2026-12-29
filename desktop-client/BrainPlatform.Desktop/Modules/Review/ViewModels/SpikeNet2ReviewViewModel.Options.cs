using System.Globalization;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class SpikeNet2ReviewViewModel
{
    private const string DefaultInputContract = "spikenet2-ied-input-v1";
    private const string FilteredInputContract = "spikenet2-ied-input-v1-bp0.5-70-notch50-v1";
    private const string DefaultCandidateRules = "spikenet2-candidate-v1-uncalibrated";
    private const string SplitPeaksCandidateRules = "spikenet2-peaks-v1";

    public bool IsLowSfreqForFilter => scanGrid is { SourceSfreqHz: > 0 and <= 140 };
    public string LowSfreqFilterNoticeText => IsLowSfreqForFilter
        ? $"当前原始采样率 {scanGrid!.SourceSfreqHz:0.##} Hz（≤ 140 Hz），不支持 0.5–70 Hz 专用滤波。"
        : "";

    public bool IsCurrentRunFiltered => CurrentRun?.ContractVersion == FilteredInputContract;
    public bool HasUnknownContractVersion => CurrentRun is { ContractVersion.Length: > 0 } r
        && r.ContractVersion is not (DefaultInputContract or FilteredInputContract);

    public string AppliedInputConfigText => CurrentRun is not { } r
        ? "未扫描"
        : r.ContractVersion switch
        {
            DefaultInputContract => "原始宽带",
            FilteredInputContract => "专用滤波 0.5–70 Hz + 50 Hz 陷波",
            _ => $"其他输入契约 ({r.ContractVersion})",
        };

    public bool HasPendingFilterChange =>
        HasCompletedRun && !HasUnknownContractVersion && (BandpassNotch != IsCurrentRunFiltered);
    public string PendingFilterNoticeText => HasPendingFilterChange
        ? $"待应用滤波设置已变更（当前结果仍为：{AppliedInputConfigText}），点击右下角「重新扫描」后生效。"
        : "";

    public bool IsCurrentVersionSplitPeaks => CurrentVersion?.RulesVersion == SplitPeaksCandidateRules;
    public bool HasUnknownRulesVersion => CurrentVersion is { RulesVersion.Length: > 0 } v
        && v.RulesVersion is not (DefaultCandidateRules or SplitPeaksCandidateRules);

    public string AppliedMergeBadgeText => CurrentVersion is not { } v
        ? ""
        : v.RulesVersion switch
        {
            DefaultCandidateRules => "按间隔合并",
            SplitPeaksCandidateRules => "局部峰拆分",
            _ => v.RulesVersion,
        };

    public string AppliedCandidateRulesText => CurrentVersion is not { } v
        ? ""
        : $"已生效：{AppliedMergeBadgeText} · 阈值 {v.GenerationThreshold:F2} · 间隔 {v.MergeGapSeconds:0.##} s · 抑制上限 {v.MaxSuppressedChannels}";

    public bool HasPendingCandidateRuleChange
    {
        get
        {
            if (CurrentVersion is not { } v || HasUnknownRulesVersion) return false;
            if (SplitPeaks != IsCurrentVersionSplitPeaks) return true;
            if (!double.TryParse(RebuildThresholdText, NumberStyles.Float, CultureInfo.InvariantCulture, out var thr)
                || Math.Abs(thr - v.GenerationThreshold) > 1e-9) return true;
            if (!double.TryParse(RebuildMergeGapText, NumberStyles.Float, CultureInfo.InvariantCulture, out var gap)
                || Math.Abs(gap - v.MergeGapSeconds) > 1e-9) return true;
            if (!int.TryParse(RebuildMaxSuppressedText, NumberStyles.Integer, CultureInfo.InvariantCulture, out var maxSup)
                || maxSup != v.MaxSuppressedChannels) return true;
            return false;
        }
    }

    public string PendingCandidateRuleNoticeText => HasPendingCandidateRuleChange
        ? "候选规则已修改但尚未应用：请点击「应用参数」生成新版本（右下角「重新扫描」不会保留未应用的拆峰或规则设置）。"
        : "";

    public string RebuildMaxSuppressedText
    {
        get => rebuildMaxSuppressedText;
        set { if (SetProperty(ref rebuildMaxSuppressedText, value)) RaiseOptionStateChanged(); }
    }

    private void ResetDraftOptionsForRecordingSwitch()
    {
        scanStartSecondsText = "";
        scanEndSecondsText = "";
        rebuildThresholdText = "0.50";
        rebuildMergeGapText = "0.50";
        rebuildMaxSuppressedText = "36";
        bandpassNotch = true;
        splitPeaks = true;
        noteDraft = "";
        RaisePropertyChanged(nameof(ScanStartSecondsText));
        RaisePropertyChanged(nameof(ScanEndSecondsText));
        RaisePropertyChanged(nameof(RebuildThresholdText));
        RaisePropertyChanged(nameof(RebuildMergeGapText));
        RaisePropertyChanged(nameof(RebuildMaxSuppressedText));
        RaisePropertyChanged(nameof(BandpassNotch));
        RaisePropertyChanged(nameof(SplitPeaks));
        RaisePropertyChanged(nameof(NoteDraft));
        RaiseOptionStateChanged();
    }

    internal void RaiseOptionStateChanged()
    {
        RaisePropertyChanged(nameof(IsLowSfreqForFilter));
        RaisePropertyChanged(nameof(LowSfreqFilterNoticeText));
        RaisePropertyChanged(nameof(IsCurrentRunFiltered));
        RaisePropertyChanged(nameof(HasUnknownContractVersion));
        RaisePropertyChanged(nameof(AppliedInputConfigText));
        RaisePropertyChanged(nameof(HasPendingFilterChange));
        RaisePropertyChanged(nameof(PendingFilterNoticeText));
        RaisePropertyChanged(nameof(IsCurrentVersionSplitPeaks));
        RaisePropertyChanged(nameof(HasUnknownRulesVersion));
        RaisePropertyChanged(nameof(AppliedMergeBadgeText));
        RaisePropertyChanged(nameof(AppliedCandidateRulesText));
        RaisePropertyChanged(nameof(HasPendingCandidateRuleChange));
        RaisePropertyChanged(nameof(PendingCandidateRuleNoticeText));
    }
}
