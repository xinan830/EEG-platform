using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class SleepStagingReviewAnalysisViewModel
{
    private bool isReviewDrawerOpen;
    private string microstructureFilter = "all";
    private bool isHypnogramZoomed;
    private string activeZoomMode = "full";
    private string hypnogramViewportText = string.Empty;

    public bool IsHypnogramZoomed
    {
        get => isHypnogramZoomed;
        private set => SetProperty(ref isHypnogramZoomed, value);
    }

    public string HypnogramViewportText
    {
        get => hypnogramViewportText;
        private set => SetProperty(ref hypnogramViewportText, value);
    }

    public string ActiveZoomMode
    {
        get => activeZoomMode;
        private set
        {
            if (SetProperty(ref activeZoomMode, value))
            {
                RaisePropertyChanged(nameof(IsZoomFull));
                RaisePropertyChanged(nameof(IsZoom60m));
                RaisePropertyChanged(nameof(IsZoom30m));
                RaisePropertyChanged(nameof(IsZoom10m));
                RaisePropertyChanged(nameof(IsZoom5m));
            }
        }
    }

    public bool IsZoomFull => activeZoomMode == "full";
    public bool IsZoom60m => activeZoomMode == "60";
    public bool IsZoom30m => activeZoomMode == "30";
    public bool IsZoom10m => activeZoomMode == "10";
    public bool IsZoom5m => activeZoomMode == "5";

    public void UpdateHypnogramViewport(bool zoomed, double? presetMinutes, string rangeText)
    {
        IsHypnogramZoomed = zoomed;
        HypnogramViewportText = zoomed ? rangeText : string.Empty;
        ActiveZoomMode = !zoomed
            ? "full"
            : presetMinutes switch
            {
                60 => "60",
                30 => "30",
                10 => "10",
                5 => "5",
                _ => "custom",
            };
    }

    public bool IsReviewDrawerOpen
    {
        get => isReviewDrawerOpen;
        set => SetProperty(ref isReviewDrawerOpen, value);
    }

    public string MicrostructureFilter
    {
        get => microstructureFilter;
        set
        {
            if (SetProperty(ref microstructureFilter, value))
            {
                RaisePropertyChanged(nameof(IsFilterAll));
                RaisePropertyChanged(nameof(IsFilterSpindle));
                RaisePropertyChanged(nameof(IsFilterSlowWave));
                RaisePropertyChanged(nameof(FilteredMicrostructureEvents));
                RaisePropertyChanged(nameof(HasFilteredMicrostructureEvents));
            }
        }
    }

    public bool IsFilterAll
    {
        get => microstructureFilter == "all";
        set { if (value) MicrostructureFilter = "all"; }
    }

    public bool IsFilterSpindle
    {
        get => microstructureFilter == "spindle";
        set { if (value) MicrostructureFilter = "spindle"; }
    }

    public bool IsFilterSlowWave
    {
        get => microstructureFilter == "slow_wave";
        set { if (value) MicrostructureFilter = "slow_wave"; }
    }

    public IReadOnlyList<SleepMicrostructureEventDto> FilteredMicrostructureEvents =>
        microstructureFilter switch
        {
            "spindle" => MicrostructureEvents.Where(e => e.Kind == "spindle").ToArray(),
            "slow_wave" => MicrostructureEvents.Where(e => e.Kind == "slow_wave").ToArray(),
            _ => MicrostructureEvents,
        };

    public bool HasMicrostructureData => MicrostructureSummaries.Count > 0 || MicrostructureEvents.Count > 0;
    public bool HasFilteredMicrostructureEvents => FilteredMicrostructureEvents.Count > 0;

    public int? ReviewStartEpoch => currentResponse?.Review?.FirstEpoch;
    public int? ReviewEndExclusive => currentResponse?.Review?.EndExclusive;
    public double SleepEfficiencyRatio => Statistics is { } s ? Math.Clamp(s.SleepEfficiencyPct / 100.0, 0.0, 1.0) : 0.0;

    public string MicrostructureCompactBadgeText => currentMicrostructure is { } m
        ? $"纺锤波 {m.Events.Count(e => e.Kind == "spindle")} · 慢波 {m.Events.Count(e => e.Kind == "slow_wave")}"
        : "待检测";

    private void OnMicrostructureChanged()
    {
        RaisePropertyChanged(nameof(FilteredMicrostructureEvents));
        RaisePropertyChanged(nameof(HasMicrostructureData));
        RaisePropertyChanged(nameof(HasFilteredMicrostructureEvents));
        RaisePropertyChanged(nameof(MicrostructureCompactBadgeText));
    }

    private void OnReviewRangeChanged()
    {
        RaisePropertyChanged(nameof(ReviewStartEpoch));
        RaisePropertyChanged(nameof(ReviewEndExclusive));
        RaisePropertyChanged(nameof(SleepEfficiencyRatio));
    }

    private static string FormatModalityMode(string? mode) => mode switch
    {
        "eeg_eog_emg" => "三通道分期 (EEG + EOG + 下颌EMG)",
        "eeg_eog_proxy_emg" => "EEG + EOG代理 + 下颌EMG",
        "eeg_eog" => "EEG + 专用EOG (无下颌EMG)",
        "eeg_eog_proxy" => "EEG + EOG代理 (无下颌EMG)",
        "eeg_emg" => "EEG + 下颌EMG (无EOG)",
        "eeg_only" => "纯 EEG 模式 (无EOG/EMG)",
        _ => "未就绪",
    };

    private static string FormatShortModalityMode(string? mode) => mode switch
    {
        "eeg_eog_emg" => "三通道分期",
        "eeg_eog_proxy_emg" => "EEG + 眼电代理 + 肌电",
        "eeg_eog" => "EEG + 专用眼电",
        "eeg_eog_proxy" => "EEG + 眼电代理",
        "eeg_emg" => "EEG + 下颌肌电",
        "eeg_only" => "纯 EEG",
        _ => "未就绪",
    };
}
