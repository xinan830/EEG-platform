using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

public sealed record SyncWorkbenchPanelConfig(
    [property: JsonPropertyName("panel_id")] string PanelId,
    [property: JsonPropertyName("display_mode")] string DisplayMode,
    [property: JsonPropertyName("follow_scope")] LinkFieldScope FollowScope,
    [property: JsonPropertyName("is_locked")] bool IsLocked = false,
    [property: JsonPropertyName("window_span_s")] double? WindowSpanS = null,
    [property: JsonPropertyName("band_id")] string? BandId = null,
    [property: JsonPropertyName("follow_source_panel_id")] string? FollowSourcePanelId = null,
    [property: JsonPropertyName("follow_cursor")] bool? FollowCursor = null,
    [property: JsonPropertyName("psd_scope")] string? PsdScope = null,
    [property: JsonPropertyName("focus_channel")] string? FocusChannel = null,
    [property: JsonPropertyName("custom_low_hz")] double? CustomLowHz = null,
    [property: JsonPropertyName("custom_high_hz")] double? CustomHighHz = null)
{
    [JsonPropertyName("session_independent_band"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public bool? SessionIndependentBand { get; init; }

    [JsonPropertyName("specparam_fit_range"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? SpecparamFitRange { get; init; }
}

/// <summary>Versioned layout storing ONLY panel list, display settings, and transferable parameters (no raw data, paths, subject IDs, ICA, or results).</summary>
public sealed record SyncWorkbenchLayout(
    [property: JsonPropertyName("schema_version")] string SchemaVersion,
    [property: JsonPropertyName("layout_id")] string LayoutId,
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("time_source_panel_id")] string TimeSourcePanelId,
    [property: JsonPropertyName("optional_band_id")] string? OptionalBandId,
    [property: JsonPropertyName("panels")] IReadOnlyList<SyncWorkbenchPanelConfig> Panels)
{
    [JsonPropertyName("session_v1_follow")]
    public bool? SessionFollow { get; init; }

    public const string CurrentSchemaVersion = "sync-workbench-layout-v1";

    private static readonly string[] ForbiddenTokens =
    [
        "c:\\", "d:\\", "/users/", "storage/", "ica_decision", "source_sha256",
        "subject_id", "recording_id", "raw_eeg", "edf", "bdf", "patient_name",
    ];

    public static SyncWorkbenchLayout CreateDefaultFourPanelPreset() => new(
        SchemaVersion: CurrentSchemaVersion,
        LayoutId: "preset-four-panel-sync-v1",
        Name: "四联同步工作台（PSD · 功率地形图 · 模板源定位 · 静态连接）",
        TimeSourcePanelId: "psd",
        OptionalBandId: "alpha",
        Panels:
        [
            new("psd", "spectrum", LinkFieldScope.None, IsLocked: true, WindowSpanS: 20.0, BandId: "alpha", PsdScope: "window"),
            new("rbp", "power_topomap", LinkFieldScope.TimeWindow | LinkFieldScope.FrequencyBand, IsLocked: false, WindowSpanS: 20.0, BandId: "alpha"),
            new("source_localization", "template_3d_rms", LinkFieldScope.TimeWindow | LinkFieldScope.FrequencyBand, IsLocked: false, WindowSpanS: 20.0, BandId: "alpha"),
            new("connectivity", "static_matrix", LinkFieldScope.TimeWindow | LinkFieldScope.FrequencyBand, IsLocked: false, WindowSpanS: 20.0, BandId: "alpha"),
        ]);

    public (bool IsValid, string? Reason) ValidateSafe()
    {
        if (!string.Equals(SchemaVersion, CurrentSchemaVersion, StringComparison.Ordinal))
            return (false, $"不支持的布局版本：{SchemaVersion}（当前 {CurrentSchemaVersion}）");
        if (string.IsNullOrWhiteSpace(LayoutId) || string.IsNullOrWhiteSpace(Name))
            return (false, "布局标识或名称为空。");
        if (Panels is null || Panels.Count == 0)
            return (false, "布局未包含任何分析面板。");
        if (Panels.Any(p => p is null) || Panels.Select(p => p.PanelId).Distinct().Count() != Panels.Count ||
            !Panels.Any(p => p.PanelId == TimeSourcePanelId))
            return (false, "布局来源缺失或面板重复。");
        foreach (var p in Panels)
        {
            if (p.IsLocked && p.WindowSpanS is null || p.PsdScope is not (null or "window" or "summary"))
                return (false, "布局缺失锁定窗时长或 PSD 显示范围无效。");
            if (p.FocusChannel is { } ch && (string.IsNullOrWhiteSpace(ch) || ch.Length > 128 ||
                ch.Any(c => char.IsControl(c) || c is '/' or '\\' or ':')))
                return (false, "布局焦点导联名称无效。");
            if (p.BandId == "custom" && (p.PanelId is not ("source_localization" or "psd" or "rbp") ||
                p.CustomLowHz is not double low || p.CustomHighHz is not double high ||
                (p.PanelId != "source_localization" && !ViewModels.ReviewBandRange.Valid(low, high)) ||
                !double.IsFinite(low) || !double.IsFinite(high) || low >= high))
                return (false, "自定义频段缺少有效上下界，请重新设置。");
            if ((p.FollowScope & ~LinkFieldScope.All) != 0 ||
                p.WindowSpanS is double span && (!double.IsFinite(span) || span <= 0))
                return (false, "无效跟随范围或时间跨度。");
            if (string.IsNullOrWhiteSpace(p.PanelId) || !ReviewLinkCapabilities.IsLinkablePanel(p.PanelId))
                return (false, $"布局包含不支持同步的面板：{p.PanelId}");
        }
        if (InDependencyOrder().Count != Panels.Count)
            return (false, "布局的持续跟随关系存在循环或缺少来源面板。");
        return (true, null);
    }

    // Older single-source layouts have no per-panel source field.
    internal string? ParentOf(SyncWorkbenchPanelConfig panel) =>
        panel.FollowScope == LinkFieldScope.None ? null : panel.FollowSourcePanelId ?? TimeSourcePanelId;

    internal IReadOnlyList<SyncWorkbenchPanelConfig> InDependencyOrder()
    {
        var ordered = new List<SyncWorkbenchPanelConfig>();
        var ready = new HashSet<string>(StringComparer.Ordinal);
        var pending = Panels.OrderByDescending(p => p.PanelId == TimeSourcePanelId).ToList();
        while (pending.Count > 0)
        {
            var i = pending.FindIndex(p => ParentOf(p) is not { } parent || ready.Contains(parent));
            if (i < 0) break;
            ordered.Add(pending[i]);
            ready.Add(pending[i].PanelId);
            pending.RemoveAt(i);
        }
        return ordered;
    }

    public static bool ContainsForbiddenPayload(string json)
    {
        var lower = json.ToLowerInvariant();
        return ForbiddenTokens.Any(tok => lower.Contains(tok, StringComparison.Ordinal));
    }
}
