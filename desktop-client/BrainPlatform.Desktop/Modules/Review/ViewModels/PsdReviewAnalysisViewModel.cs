using System.Collections.ObjectModel;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Psd;
using BrainPlatform.Desktop.Shared.Controls.Topomap;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

/// <summary>PSD-only result projection for the Review panel (supports full-run summary and single-window modes).</summary>
public sealed class PsdReviewAnalysisViewModel : ObservableObject
{
    public const string ScopeSummary = "全段汇总";
    public const string ScopeWindow = "当前窗口";

    private readonly PsdPreviewState preview = new();
    private readonly ResearchChannelSelection channelSelection = new();
    private bool updatingChannels;
    private string statusText = "PSD 尚未准备。";
    private string topomapStatus = string.Empty;
    private IReadOnlyList<string> channels = [];
    private string? selectedChannel;
    private string selectedTopomapBandId = "delta";
    private string selectedView = "频谱";
    private string selectedScope = ScopeSummary;
    private TopomapResponse? topomap;
    private string analysisRangeText = "分析范围不可用";
    private string topomapRangeText = "分析范围不可用";
    private PsdRunSummaryResponse? fullRunSummary;
    private WindowPreviewResponse? lastWindowResponse;

    public ObservableCollection<PsdPreviewPoint?> Points => preview.Points;
    public ObservableCollection<TopomapBandDisplayItem> TopomapBands { get; } = [];
    public string ValueUnit => preview.ValueUnit;
    public bool HasResult => preview.HasPreview;
    public IReadOnlyList<string> Channels
    {
        get => channels;
        private set => SetProperty(ref channels, value);
    }
    public IReadOnlyList<PsdTopomapBandOption> TopomapBandOptions { get; } =
    [
        new("", "全部频段"),
        new("delta", "Delta 波"),
        new("theta", "Theta 波"),
        new("alpha", "Alpha 波"),
        new("beta", "Beta 波"),
        new("gamma", "Gamma 波"),
    ];
    public string? SelectedChannel
    {
        get => selectedChannel;
        set
        {
            if (channelSelection.ShouldIgnoreTransientClear(value)) return;
            if (SetProperty(ref selectedChannel, value)) RaisePropertyChanged(nameof(TopomapField));
        }
    }
    public string SelectedTopomapBandId
    {
        get => selectedTopomapBandId;
        set
        {
            if (!TopomapBandOptions.Any(option => option.Id == value)) return;
            if (!SetProperty(ref selectedTopomapBandId, value)) return;
            RaisePropertyChanged(nameof(SelectedTopomapFieldId));
            RaisePropertyChanged(nameof(SelectedTopomapFieldIds));
            RaisePropertyChanged(nameof(IsAllTopomapBandsSelected));
            RaisePropertyChanged(nameof(TopomapField));
        }
    }
    public string SelectedView
    {
        get => selectedView;
        set
        {
            if (!SetProperty(ref selectedView, value)) return;
            RaisePropertyChanged(nameof(IsTopomapSelected));
            RaisePropertyChanged(nameof(IsSpectrumSelected));
            RaisePropertyChanged(nameof(CurrentRangeText));
            RaisePropertyChanged(nameof(StatusText));
        }
    }
    public IReadOnlyList<string> ViewOptions { get; } = ["频谱", "脑电地形图"];
    public IReadOnlyList<string> ScopeOptions { get; } = [ScopeSummary, ScopeWindow];
    public string SelectedScope
    {
        get => selectedScope;
        set
        {
            if (value is not (ScopeSummary or ScopeWindow)) return;
            if (!SetProperty(ref selectedScope, value)) return;
            RaisePropertyChanged(nameof(IsSummaryScopeSelected));
            RaisePropertyChanged(nameof(IsWindowScopeSelected));
            RefreshDisplayedSpectrum();
        }
    }
    public bool IsFullRunSummaryLoaded => fullRunSummary is not null;
    public bool IsSummaryScopeSelected => IsFullRunSummaryLoaded && selectedScope == ScopeSummary;
    public bool IsWindowScopeSelected => !IsSummaryScopeSelected;
    public string? FullRunId => fullRunSummary?.RunId;
    public bool IsTopomapSelected => SelectedView == "脑电地形图";
    public bool IsSpectrumSelected => !IsTopomapSelected;
    public TopomapResponse? Topomap { get => topomap; private set { if (SetProperty(ref topomap, value)) RaisePropertyChanged(nameof(TopomapField)); } }
    public TopomapColorScaleState TopomapColorScales { get; } = new();
    public string? SelectedTopomapFieldId => IsAllTopomapBandsSelected
        ? null
        : $"psd.band-mean-density.{SelectedTopomapBandId}";
    public IReadOnlyList<string> SelectedTopomapFieldIds => IsAllTopomapBandsSelected
        ? TopomapBandOptions.Where(option => !string.IsNullOrEmpty(option.Id))
            .Select(option => $"psd.band-mean-density.{option.Id}").ToArray()
        : SelectedTopomapFieldId is { } fieldId ? [fieldId] : [];
    public bool IsAllTopomapBandsSelected => string.IsNullOrEmpty(SelectedTopomapBandId);
    public TopomapField? TopomapField => SelectedTopomapFieldId is { } fieldId
        ? Topomap?.Fields.FirstOrDefault(item => item.FieldId == fieldId)
        : null;
    public string CurrentRangeText => IsTopomapSelected ? topomapRangeText : analysisRangeText;
    public (double StartSeconds, double EndSeconds)? DisplayedWindowRange
    {
        get
        {
            if (IsTopomapSelected && Topomap is { Status: "ready" } map)
                return ValidRange(map.WindowStartSeconds, map.WindowEndSeconds);
            var range = IsSummaryScopeSelected
                ? fullRunSummary?.ActualRange ?? fullRunSummary?.RequestedRange
                : lastWindowResponse?.WindowStartSeconds is double start && lastWindowResponse.WindowEndSeconds is double end
                    ? new TimeRange(start, end)
                    : null;
            return range is { } value ? ValidRange(value.StartSeconds, value.EndSeconds) : null;
        }
    }

    internal bool IsUpdatingChannels => updatingChannels || channelSelection.IsRefreshing;
    public void SetChannels(IEnumerable<string> value)
    {
        var options = value.ToArray();
        var nextSelection = channelSelection.ReplaceOptions(
            options,
            ResearchChannelSelection.MatchDisplayElectrode(options, SelectedChannel),
            options => Channels = options);
        if (!string.Equals(SelectedChannel, nextSelection, StringComparison.Ordinal))
        {
            updatingChannels = true;
            try { SelectedChannel = nextSelection; }
            finally { updatingChannels = false; }
        }
    }
    public string StatusText
    {
        get => IsTopomapSelected ? topomapStatus : statusText;
        private set => SetProperty(ref statusText, value);
    }

    public void ApplyFullRunSummary(PsdRunSummaryResponse summary)
    {
        ArgumentNullException.ThrowIfNull(summary);
        fullRunSummary = summary;
        if (summary.ChannelOrder.Count > 0 && !Channels.SequenceEqual(summary.ChannelOrder, StringComparer.OrdinalIgnoreCase))
            SetChannels(summary.ChannelOrder);
        RaisePropertyChanged(nameof(IsFullRunSummaryLoaded));
        RaisePropertyChanged(nameof(IsSummaryScopeSelected));
        RaisePropertyChanged(nameof(IsWindowScopeSelected));
        if (selectedScope == ScopeSummary)
            ProjectFullRunSummary();
    }

    public void RefreshDisplayedSpectrum()
    {
        // A result-driven selection change must not reproject the previous montage.
        if (IsUpdatingChannels) return;
        if (IsSummaryScopeSelected)
        {
            ProjectFullRunSummary();
            return;
        }
        if (lastWindowResponse is not null)
            ProjectWindow(lastWindowResponse);
    }

    public void Apply(WindowPreviewResponse? response)
    {
        if (response is null)
        {
            fullRunSummary = null;
            lastWindowResponse = null;
            preview.Clear();
            analysisRangeText = "分析范围不可用";
            StatusText = "PSD 尚未准备。";
            RaisePropertyChanged(nameof(IsFullRunSummaryLoaded));
            RaisePropertyChanged(nameof(IsSummaryScopeSelected));
            RaisePropertyChanged(nameof(IsWindowScopeSelected));
            RaisePropertyChanged(nameof(CurrentRangeText));
            RaiseResultChanged();
            return;
        }

        lastWindowResponse = response;
        if (IsSummaryScopeSelected)
            return;

        ProjectWindow(response);
    }

    private void ProjectFullRunSummary()
    {
        preview.Clear();
        if (fullRunSummary is not { } summary)
        {
            analysisRangeText = "分析范围不可用";
            StatusText = "PSD 尚未准备。";
            RaisePropertyChanged(nameof(CurrentRangeText));
            RaiseResultChanged();
            return;
        }

        var range = summary.ActualRange ?? summary.RequestedRange;
        var baseRange = FormatRange(range?.StartSeconds, range?.EndSeconds);
        analysisRangeText = summary.TotalWindows > 0
            ? $"全段汇总 {baseRange}（{summary.ValidWindows}/{summary.TotalWindows} 有效窗）"
            : $"全段汇总 {baseRange}";
        RaisePropertyChanged(nameof(CurrentRangeText));

        if (summary.Status != "available")
        {
            StatusText = "PSD 全段汇总没有可用窗口结果。";
            RaiseResultChanged();
            return;
        }

        try
        {
            var channelIndex = ResolveDisplayIndex(summary.ChannelOrder);
            ProjectMatrix(
                summary.Axes, summary.AxisUnits,
                summary.Arrays, summary.ArrayUnits,
                channelIndex);
            var channelName = summary.ChannelOrder[channelIndex];
            var channelValid = summary.ValidWindowsByChannel.TryGetValue(channelName, out var count) ? count : summary.ValidWindows;
            StatusText = preview.HasPreview
                ? string.Empty
                : $"通道 {channelName} 在当前录音中没有可用的 PSD 窗口（{channelValid}/{summary.TotalWindows}）。";
        }
        catch (InvalidOperationException exception)
        {
            preview.Clear();
            StatusText = $"PSD 全段汇总无法展示：{exception.Message}";
        }
        RaiseResultChanged();
    }

    private void ProjectWindow(WindowPreviewResponse response)
    {
        preview.Clear();
        analysisRangeText = FormatRange(response);
        RaisePropertyChanged(nameof(CurrentRangeText));

        if (response.Status != "available")
        {
            StatusText = $"{response.Status} · {string.Join("、", response.ReasonCodes)} · {FormatRange(response)}";
            RaiseResultChanged();
            return;
        }

        try
        {
            if (response.DynamicResponse is { } dynamic)
            {
                PsdWindowPresenter.Apply(preview, dynamic, ResolveDisplayIndex(ReadChannels(dynamic)));
            }
            else
            {
                ProjectSavedWindow(response, ResolveDisplayIndex(response.ChannelOrder ?? Channels));
            }
            StatusText = preview.HasPreview
                ? string.Empty
                : "当前 PSD 窗口没有可显示的有限频谱值。";
        }
        catch (InvalidOperationException exception)
        {
            preview.Clear();
            StatusText = $"PSD 结果无法展示：{exception.Message}";
        }
        RaiseResultChanged();
    }

    private int ResolveDisplayIndex(IReadOnlyList<string> order)
    {
        if (order.Count == 0) throw new InvalidOperationException("PSD 结果缺少有序通道列表。");
        if (SelectedChannel is null || !Channels.SequenceEqual(order, StringComparer.OrdinalIgnoreCase))
            SetChannels(order);
        for (var i = 0; i < order.Count; i++)
            if (string.Equals(order[i], SelectedChannel, StringComparison.OrdinalIgnoreCase)) return i;
        throw new InvalidOperationException("显示通道不属于当前 PSD 结果。");
    }

    private void ProjectSavedWindow(WindowPreviewResponse response, int channelIndex)
    {
        if (response.Axes is null || response.Arrays is null || response.AxisMetadata is null || response.ArrayMetadata is null)
            throw new InvalidOperationException("PSD 全量窗口结果缺少轴或功率矩阵。");
        var axes = new Dictionary<string, JsonElement>(StringComparer.Ordinal);
        foreach (var (name, meta) in response.AxisMetadata)
        {
            var arrayKey = meta.ValueKind == JsonValueKind.Object &&
                meta.TryGetProperty("array_key", out var keyEl) && keyEl.ValueKind == JsonValueKind.String
                ? keyEl.GetString() : null;
            if (arrayKey is not null && response.Axes.TryGetValue(arrayKey, out var value))
                axes[name] = value;
            else if (response.Axes.TryGetValue(name, out var direct))
                axes[name] = direct;
        }
        var axisUnits = response.AxisMetadata.ToDictionary(
            item => item.Key,
            item => item.Value.ValueKind == JsonValueKind.Object && item.Value.TryGetProperty("unit", out var u) && u.ValueKind == JsonValueKind.String
                ? u.GetString() ?? "" : "");
        var arrayUnits = response.ArrayMetadata.ToDictionary(
            item => item.Key,
            item => item.Value.ValueKind == JsonValueKind.Object && item.Value.TryGetProperty("unit", out var u) && u.ValueKind == JsonValueKind.String
                ? u.GetString() ?? "" : "");
        ProjectMatrix(axes, axisUnits, response.Arrays, arrayUnits, channelIndex);
    }

    private void ProjectMatrix(
        IReadOnlyDictionary<string, JsonElement> axes,
        IReadOnlyDictionary<string, string> axisUnits,
        IReadOnlyDictionary<string, JsonElement> arrays,
        IReadOnlyDictionary<string, string> arrayUnits,
        int channelIndex)
    {
        if (!axes.TryGetValue("frequency_hz", out var frequencies) ||
            !arrays.TryGetValue("psd", out var values) ||
            frequencies.ValueKind != JsonValueKind.Array || values.ValueKind != JsonValueKind.Array ||
            channelIndex < 0 || channelIndex >= values.GetArrayLength() ||
            values[channelIndex].ValueKind != JsonValueKind.Array ||
            frequencies.GetArrayLength() != values[channelIndex].GetArrayLength() ||
            !arrayUnits.TryGetValue("psd", out var unit) || unit is not ("V^2/Hz" or "uV^2/Hz"))
            throw new InvalidOperationException("PSD 数组、轴或单位不符合展示契约。");
        if (axisUnits.GetValueOrDefault("frequency_hz") != "Hz")
            throw new InvalidOperationException("PSD 频率轴必须显式声明 Hz。");
        preview.FrequencyUnit = "Hz";
        preview.ValueUnit = "µV²/Hz";
        PsdPointProjection.Apply(preview, frequencies.EnumerateArray().ToArray(),
            values[channelIndex].EnumerateArray().ToArray(), unit == "V^2/Hz");
    }

    public void ApplyTopomap(TopomapResponse response)
    {
        var receivedFieldIds = response.Fields.Select(field => field.FieldId).ToArray();
        if (!receivedFieldIds.SequenceEqual(SelectedTopomapFieldIds, StringComparer.Ordinal) ||
            response.Fields.Any(field => field.Unit != "V^2/Hz"))
            throw new InvalidOperationException("PSD 地形图返回的字段必须与当前选择的频带及功率谱密度单位（V²/Hz）一致。");
        Topomap = response;
        SetTopomapStatus(string.Empty);
        UpdateTopomapBands(response.Fields);
        topomapRangeText = FormatRange(response.WindowStartSeconds, response.WindowEndSeconds);
        RaisePropertyChanged(nameof(TopomapField));
        RaisePropertyChanged(nameof(CurrentRangeText));
    }

    public void ClearTopomap()
    {
        SetTopomapStatus(string.Empty);
        TopomapColorScales.Reset();
        UpdateTopomapBands([]);
        Topomap = null;
        topomapRangeText = "分析范围不可用";
        RaisePropertyChanged(nameof(CurrentRangeText));
    }

    private void UpdateTopomapBands(IReadOnlyList<TopomapField> fields)
    {
        for (var index = 0; index < fields.Count; index++)
        {
            if (index < TopomapBands.Count)
                TopomapBands[index].Field = fields[index];
            else
                TopomapBands.Add(new TopomapBandDisplayItem(fields[index]));
        }
        while (TopomapBands.Count > fields.Count)
            TopomapBands.RemoveAt(TopomapBands.Count - 1);
    }
    public void SetTopomapStatus(string value) => SetProperty(ref topomapStatus, value, nameof(StatusText));

    private static (double StartSeconds, double EndSeconds)? ValidRange(double startSeconds, double endSeconds) =>
        double.IsFinite(startSeconds) && double.IsFinite(endSeconds) && startSeconds >= 0.0d && endSeconds > startSeconds
            ? (startSeconds, endSeconds)
            : null;

    private static IReadOnlyList<string> ReadChannels(DynamicWindowResponse response)
    {
        var json = response.ScientificConfigurationJson;
        if (string.IsNullOrWhiteSpace(json)) return [];
        using var document = System.Text.Json.JsonDocument.Parse(json);
        if (document.RootElement.TryGetProperty("config", out var config) &&
            config.ValueKind == System.Text.Json.JsonValueKind.Object &&
            config.TryGetProperty("channels", out var channels) &&
            channels.ValueKind == System.Text.Json.JsonValueKind.Array)
            return channels.EnumerateArray().Where(item => item.ValueKind == System.Text.Json.JsonValueKind.String).Select(item => item.GetString()!).ToArray();
        return [];
    }

    private void RaiseResultChanged()
    {
        RaisePropertyChanged(nameof(HasResult));
        RaisePropertyChanged(nameof(ValueUnit));
        RaisePropertyChanged(nameof(Points));
    }

    private static string FormatRange(WindowPreviewResponse response)
    {
        var start = response.WindowStartSeconds ?? response.DynamicResponse?.Range?.StartSeconds;
        var end = response.WindowEndSeconds ?? response.DynamicResponse?.Range?.EndSeconds;
        return FormatRange(start, end);
    }

    private static string FormatRange(double? start, double? end) =>
        start is double from && end is double to && double.IsFinite(from) && double.IsFinite(to) && to >= from
            ? $"{from:0.###}–{to:0.###} s"
            : "分析范围不可用";
}

public sealed record PsdTopomapBandOption(string Id, string Label);
