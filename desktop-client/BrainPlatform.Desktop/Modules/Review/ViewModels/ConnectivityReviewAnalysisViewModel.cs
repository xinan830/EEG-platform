using System.Collections.ObjectModel;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Shared.Controls.Topomap;
using BrainPlatform.Desktop.Shared.Time;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record ConnectivityOption(string Id, string Label);

public sealed record ConnectivityWindowOption(double Seconds, string Label);

public sealed record ConnectivityHubRow(
    int Rank,
    string Channel,
    string MeanStrengthText,
    string WeightedDegreeText,
    string StrongestPartnerText,
    double StrengthRatio,
    string RankBadgeBackground,
    string RankBadgeForeground,
    string ToolTipText);

public sealed class ConnectivityReviewAnalysisViewModel : ObservableObject
{
    private ConnectivityWindowResponse? lastResponse;
    private string selectedMetric = "wpli";
    private string selectedBand = "alpha";
    private double selectedWindowSeconds = 30d;
    private string selectedView = "3D 玻璃脑";
    private double threshold = 0.30d;
    private IReadOnlyList<string> electrodeLabels = Array.Empty<string>();
    private IReadOnlyList<string> matrixChannels = Array.Empty<string>();
    private IReadOnlyList<IReadOnlyList<double>>? currentMatrix;
    private Topomap3DConnectomePayload? connectomePayload;
    private string summaryText = "选择或移动游标以计算当前窗口功能连接。";
    private string currentRangeText = string.Empty;
    private string statusText = "等待计算当前窗口功能连接…";
    private string metricDisplayLabel = "去偏平方 wPLI";
    private bool hasData;
    private string bandBadgeText = "未加载";
    private string channelAndEpochText = "等待窗口数据";
    private string excludedChannelsWarningText = string.Empty;
    private string meanStrengthText = "--";
    private string maxStrengthText = "--";
    private string visibleEdgeCountText = "0 / 0 条连边";

    public IReadOnlyList<ConnectivityOption> MetricOptions { get; } =
    [
        new("wpli", "去偏平方 wPLI"),
        new("coherence", "Coherence (平方相干)"),
        new("plv", "PLV (锁相值)"),
    ];

    public IReadOnlyList<ConnectivityOption> BandOptions { get; } =
    [
        new("delta", "Delta 1–4 Hz"),
        new("theta", "Theta 4–8 Hz"),
        new("alpha", "Alpha 8–13 Hz"),
        new("beta", "Beta 13–30 Hz"),
        new("gamma", "Gamma 30–50 Hz"),
    ];

    public IReadOnlyList<ConnectivityWindowOption> WindowDurationOptions { get; } =
    [
        new(10d, "10 秒窗"),
        new(20d, "20 秒窗"),
        new(30d, "30 秒窗"),
    ];

    public IReadOnlyList<string> ViewOptions { get; } = ["3D 玻璃脑", "连接矩阵"];

    public ObservableCollection<ConnectivityHubRow> HubRows { get; } = [];

    public string SelectedMetric
    {
        get => selectedMetric;
        set => SetProperty(ref selectedMetric, string.IsNullOrWhiteSpace(value) ? "wpli" : value);
    }

    public string SelectedBand
    {
        get => selectedBand;
        set => SetProperty(ref selectedBand, string.IsNullOrWhiteSpace(value) ? "alpha" : value);
    }

    public double SelectedWindowSeconds
    {
        get => selectedWindowSeconds;
        set => SetProperty(ref selectedWindowSeconds, Math.Clamp(value, 2d, 300d));
    }

    public string SelectedView
    {
        get => selectedView;
        set
        {
            if (SetProperty(ref selectedView, string.IsNullOrWhiteSpace(value) ? "3D 玻璃脑" : value))
            {
                RaisePropertyChanged(nameof(Is3DGlassBrainSelected));
                RaisePropertyChanged(nameof(IsMatrixSelected));
            }
        }
    }

    public bool Is3DGlassBrainSelected
    {
        get => string.Equals(SelectedView, "3D 玻璃脑", StringComparison.Ordinal);
        set { if (value) SelectedView = "3D 玻璃脑"; }
    }

    public bool IsMatrixSelected
    {
        get => !Is3DGlassBrainSelected;
        set { if (value) SelectedView = "连接矩阵"; }
    }

    public double Threshold
    {
        get => threshold;
        set
        {
            var clamped = Math.Clamp(Math.Round(value, 2), 0.05d, 0.95d);
            if (SetProperty(ref threshold, clamped))
            {
                RaisePropertyChanged(nameof(ThresholdText));
                RebuildConnectomePayload();
            }
        }
    }

    public string ThresholdText => threshold.ToString("0.00");
    public bool HasData { get => hasData; private set => SetProperty(ref hasData, value); }
    public string BandBadgeText { get => bandBadgeText; private set => SetProperty(ref bandBadgeText, value); }
    public string ChannelAndEpochText { get => channelAndEpochText; private set => SetProperty(ref channelAndEpochText, value); }
    public string ExcludedChannelsWarningText { get => excludedChannelsWarningText; private set => SetProperty(ref excludedChannelsWarningText, value); }
    public string MeanStrengthText { get => meanStrengthText; private set => SetProperty(ref meanStrengthText, value); }
    public string MaxStrengthText { get => maxStrengthText; private set => SetProperty(ref maxStrengthText, value); }
    public string VisibleEdgeCountText { get => visibleEdgeCountText; private set => SetProperty(ref visibleEdgeCountText, value); }

    public IReadOnlyList<string> ElectrodeLabels { get => electrodeLabels; private set => SetProperty(ref electrodeLabels, value); }
    public IReadOnlyList<string> MatrixChannels { get => matrixChannels; private set => SetProperty(ref matrixChannels, value); }
    public IReadOnlyList<IReadOnlyList<double>>? CurrentMatrix { get => currentMatrix; private set => SetProperty(ref currentMatrix, value); }
    public Topomap3DConnectomePayload? ConnectomePayload { get => connectomePayload; private set => SetProperty(ref connectomePayload, value); }
    public string SummaryText { get => summaryText; private set => SetProperty(ref summaryText, value); }
    public string CurrentRangeText { get => currentRangeText; private set => SetProperty(ref currentRangeText, value); }
    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public string MetricDisplayLabel { get => metricDisplayLabel; private set => SetProperty(ref metricDisplayLabel, value); }

    public void ApplyResponse(ConnectivityWindowResponse response, RecordingTimeDisplayContext? timeDisplay = null)
    {
        ArgumentNullException.ThrowIfNull(response);
        lastResponse = response;
        HasData = true;
        ElectrodeLabels = response.Channels;
        MatrixChannels = response.Channels;
        CurrentMatrix = response.Matrix;
        MetricDisplayLabel = response.MetricLabel;
        BandBadgeText = response.BandLabel;
        ChannelAndEpochText = $"{response.Channels.Count} 导 · 分段 {response.CleanEpochCount}/{response.EpochCount} × {response.EpochSeconds:0.##} 秒";
        ExcludedChannelsWarningText = response.ExcludedUnusableChannels is { Count: > 0 } excluded
            ? $"已排除：{string.Join("、", excluded)}"
            : string.Empty;
        MeanStrengthText = response.MeanStrength.ToString("0.000");
        MaxStrengthText = response.MaxStrength.ToString("0.000");

        HubRows.Clear();
        var topMean = response.Hubs.Count > 0 ? Math.Max(1e-9d, response.Hubs[0].MeanStrength) : 1d;
        for (var i = 0; i < Math.Min(5, response.Hubs.Count); i++)
        {
            var h = response.Hubs[i];
            var rank = i + 1;
            var (badgeBg, badgeFg) = rank switch
            {
                1 => ("#FEF3C7", "#B45309"),
                2 => ("#DBEAFE", "#1D4ED8"),
                3 => ("#DCFCE7", "#15803D"),
                _ => ("#F1F5F9", "#475569"),
            };
            var ratio = h.MeanStrength > 0d ? Math.Clamp(h.MeanStrength / topMean, 0.06d, 1d) : 0d;
            var partnerText = h.StrongestPartner is null ? "无有效搭档" : $"{h.StrongestPartner} ({h.StrongestWeight:0.000})";
            var tip = $"{h.Channel} · 平均强度 {h.MeanStrength:0.000} · 加权度 {h.WeightedDegree:0.00} · 最强搭档：{partnerText}";
            HubRows.Add(new ConnectivityHubRow(
                rank, h.Channel, h.MeanStrength.ToString("0.000"), h.WeightedDegree.ToString("0.00"),
                partnerText, ratio, badgeBg, badgeFg, tip));
        }

        CurrentRangeText = timeDisplay is not null
            ? timeDisplay.FormatRange(response.ActualStartSeconds, response.ActualEndSeconds)
            : $"{response.ActualStartSeconds:0.0}–{response.ActualEndSeconds:0.0} s";
        var unused = response.RequestedStartSeconds + response.RequestedWindowSeconds - response.ActualEndSeconds;
        if (unused > 1e-6)
            CurrentRangeText += $"（实际计算，末尾 {unused:0.###} s 未参与）";
        SummaryText = $"{response.BandLabel} · {ChannelAndEpochText} · 均值 {MeanStrengthText} · 峰值 {MaxStrengthText}";
        if (!string.IsNullOrEmpty(ExcludedChannelsWarningText))
            SummaryText += $" · {ExcludedChannelsWarningText}";
        StatusText = string.Empty;
        RebuildConnectomePayload();
    }

    public void SetLoadingStatus(string message) => StatusText = message;

    public void Clear(string message)
    {
        lastResponse = null;
        HasData = false;
        ElectrodeLabels = Array.Empty<string>();
        MatrixChannels = Array.Empty<string>();
        CurrentMatrix = null;
        ConnectomePayload = null;
        HubRows.Clear();
        BandBadgeText = "未加载";
        ChannelAndEpochText = "等待窗口数据";
        ExcludedChannelsWarningText = string.Empty;
        MeanStrengthText = "--";
        MaxStrengthText = "--";
        VisibleEdgeCountText = "0 / 0 条连边";
        SummaryText = "暂无可用功能连接数据。";
        CurrentRangeText = string.Empty;
        StatusText = message;
    }

    private void RebuildConnectomePayload()
    {
        if (lastResponse is null)
        {
            ConnectomePayload = null;
            VisibleEdgeCountText = "0 / 0 条连边";
            return;
        }
        var shown = lastResponse.Edges.Count(e => e.Weight >= threshold);
        VisibleEdgeCountText = $"{shown} / {lastResponse.Edges.Count} 条连边";
        var edges = lastResponse.Edges
            .Select(e => new Topomap3DConnectomeEdge(e.Source, e.Target, e.Weight))
            .ToArray();
        ConnectomePayload = new Topomap3DConnectomePayload(
            lastResponse.MetricLabel, threshold, edges, lastResponse.Channels);
    }
}
