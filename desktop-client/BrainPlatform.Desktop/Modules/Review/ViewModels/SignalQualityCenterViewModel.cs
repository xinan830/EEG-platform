using System.Text.Json;
using System.Collections.ObjectModel;
using System.Globalization;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed record SignalQualityChannelRow(
    string Channel,
    string Role,
    string RawCoverage,
    string EffectiveCoverage,
    string EffectiveDuration,
    string RawLineNoise,
    string ProcLineNoise,
    string DeltaLineNoise,
    string CommonValidSamples,
    string StatusNote);

public sealed record SignalQualityHeatmapCell(
    string Channel,
    int WindowIndex,
    double StartS,
    double EndS,
    string Label,
    string FlagsText,
    string FillHex,
    string Tooltip);

public sealed class SignalQualityCenterViewModel : ObservableObject, IDisposable
{
    private readonly ISignalQualityClient? client;
    private readonly string recordingId;
    private readonly Func<OfflinePreprocessingConfigPayload?> preprocessingProvider;
    private readonly Func<string?> montageIdProvider;
    private readonly Func<(double StartS, double EndS)> rangeProvider;

    private readonly Func<bool> current;
    private string? snapshot;
    private bool disposed;
    private CancellationTokenSource? activeCts;
    private SignalQualityAssessResponse? response;
    private bool isBusy;
    private string statusText = "就绪。点击“运行质量评估”获取未陷波原始质量与处理后对照。";
    private string conditionBanner = "未评估";
    private string interpretationNotice = "原始指标基于未陷波/未带通信号；50 Hz 陷波、拒收或插值仅反映处理影响。疑似提示不自动剔除。";
    private double selectedHighHz = 50.0;
    private double? selectedNotchHz = 50.0;

    public SignalQualityCenterViewModel(
        ISignalQualityClient? client,
        string recordingId,
        Func<(double StartS, double EndS)> rangeProvider,
        Func<string?> montageIdProvider,
        Func<OfflinePreprocessingConfigPayload?> preprocessingProvider, Func<bool>? current = null)
    {
        this.current = current ?? (() => true);
        this.client = client;
        this.recordingId = recordingId;
        this.rangeProvider = rangeProvider;
        this.montageIdProvider = montageIdProvider;
        this.preprocessingProvider = preprocessingProvider;
    }

    public ObservableCollection<SignalQualityChannelRow> ChannelRows { get; } = [];
    public ObservableCollection<SignalQualityHeatmapCell> HeatmapCells { get; } = [];
    public IReadOnlyList<double> HighHzOptions { get; } = [40.0, 50.0, 70.0];

    public event Action<double>? SeekRequested;

    public SignalQualityAssessResponse? Response => CanExport ? response : null;
    public bool IsBusy { get => isBusy; private set { if (SetProperty(ref isBusy, value)) RaisePropertyChanged(nameof(CanExport)); } }
    public bool CanExport => response is not null && !isBusy && MatchesInputs();
    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public string ConditionBanner { get => conditionBanner; private set => SetProperty(ref conditionBanner, value); }
    public string InterpretationNotice { get => interpretationNotice; private set => SetProperty(ref interpretationNotice, value); }
    public double SelectedHighHz { get => selectedHighHz; set { if (SetProperty(ref selectedHighHz, value)) Invalidate(); } }
    public double? SelectedNotchHz { get => selectedNotchHz; set { if (SetProperty(ref selectedNotchHz, value)) Invalidate(); } }

    private SignalQualityAssessRequest Capture()
    {
        if (disposed || !current()) throw new InvalidOperationException("录音已切换或预处理配置不可用。");
        var (start, end) = rangeProvider();
        if (!double.IsFinite(start) || !double.IsFinite(end) || start < 0 || end <= start)
            throw new InvalidOperationException("评估时间范围无效。");
        return new(start, end, montageIdProvider(), HighHz: selectedHighHz,
            NotchHz: selectedNotchHz, Preprocessing: preprocessingProvider());
    }

    private bool MatchesInputs()
    {
        if (snapshot is null || disposed) return false;
        try { return snapshot == JsonSerializer.Serialize(Capture()); }
        catch (Exception) { return false; } // Invalid montage or preprocessing cannot authorize export.
    }

    public void CheckInputs()
    {
        if (snapshot is not null && !MatchesInputs()) Invalidate();
    }

    private void Invalidate(string message = "输入已改变，请重新评估。")
    {
        var pending = activeCts;
        activeCts = null;
        snapshot = null;
        response = null;
        IsBusy = false;
        HeatmapCells.Clear();
        ChannelRows.Clear();
        ConditionBanner = "未评估";
        StatusText = message;
        RaisePropertyChanged(nameof(Response));
        RaisePropertyChanged(nameof(CanExport));
        pending?.Cancel();
    }

    public void Dispose()
    {
        if (disposed) return;
        disposed = true;
        SeekRequested = null;
        Invalidate("已关闭。");
    }

    public async Task AssessAsync(CancellationToken cancellationToken = default)
    {
        if (disposed) return;
        Invalidate("正在计算原始与处理后质量指标…");
        if (client is null)
        {
            StatusText = "当前未连接后端质量评估服务。";
            return;
        }
        using var cts = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        activeCts = cts;
        IsBusy = true;
        try
        {
            var request = Capture();
            snapshot = JsonSerializer.Serialize(request);
            var result = await client.AssessSignalQualityAsync(recordingId, request, cts.Token);
            if (!ReferenceEquals(activeCts, cts)) return;
            cts.Token.ThrowIfCancellationRequested();
            if (!MatchesInputs()) { Invalidate(); return; }
            if (result.RecordingId != recordingId) throw new InvalidOperationException("返回录音与请求不一致。");
            ApplyResponse(result);
            response = result;
        }
        catch (Exception ex)
        {
            if (ReferenceEquals(activeCts, cts))
                Invalidate(ex is OperationCanceledException ? "质量评估已取消。" : $"质量评估失败：{ex.Message}");
        }
        finally
        {
            if (ReferenceEquals(activeCts, cts))
            {
                activeCts = null;
                IsBusy = false;
                RaisePropertyChanged(nameof(Response));
            }
        }
    }

    public void SelectCell(SignalQualityHeatmapCell cell)
    {
        CheckInputs();
        if (CanExport && HeatmapCells.Any(c => ReferenceEquals(c, cell))) SeekRequested?.Invoke(cell.StartS);
    }

    private void ApplyResponse(SignalQualityAssessResponse result)
    {
        InterpretationNotice = result.InterpretationNotice;
        ConditionBanner = string.Create(
            CultureInfo.InvariantCulture,
            $"匿名键 {result.RecordingKey} | 绝对窗 [{result.EffectiveStartS:F2}, {result.EffectiveEndS:F2}) s | {result.SfreqHz:F0} Hz | {result.ChannelNames.Count} 导 | 阈值 {result.ThresholdVersion}");
        ChannelRows.Clear();
        HeatmapCells.Clear();
        foreach (var ch in result.Channels)
        {
            var note = BuildChannelNote(ch);
            ChannelRows.Add(new SignalQualityChannelRow(
                ch.Channel, ch.Role,
                $"{ch.RawCoverageRatio * 100.0:F1}%",
                $"{ch.EffectiveCoverageRatio * 100.0:F1}%",
                $"{ch.EffectiveDurationS:F2} s",
                ch.RawLineNoiseDb is double rDb ? $"{rDb:F2} dB" : ch.RawLineNoiseReason ?? "—",
                ch.ProcessedLineNoiseDb is double pDb ? $"{pDb:F2} dB" : ch.ProcessedLineNoiseReason ?? "—",
                ch.LineNoiseDeltaDb is double dDb ? $"{dDb:+0.00;-0.00;0.00} dB" : "—",
                ch.CommonValidSamples.ToString(CultureInfo.InvariantCulture),
                note));
            foreach (var w in ch.Windows)
            {
                var flags = w.Flags.Count > 0 ? string.Join(",", w.Flags) : "ok";
                var fill = w.MissingRatio > 0 || w.Flatline ? "#DC2626"
                    : w.Flags.Contains("rejected_segment") ? "#EA580C"
                    : w.Flags.Contains("line_noise_50hz") || w.Flags.Contains("ptp_anomaly") ? "#F59E0B"
                    : "#10B981";
                var label = w.Flags.Count == 0 ? "OK" : w.Flags[0].Length > 6 ? w.Flags[0][..6] : w.Flags[0];
                HeatmapCells.Add(new SignalQualityHeatmapCell(
                    ch.Channel, w.WindowIndex, w.StartS, w.EndS, label, flags, fill,
                    $"{ch.Channel} [{w.StartS:F2}, {w.EndS:F2}) s\n覆盖率: {w.CoverageRatio * 100:F1}%\n缺失: {w.MissingRatio * 100:F1}%\n原始工频: {(w.RawLineNoiseDb?.ToString("F2", CultureInfo.InvariantCulture) ?? w.RawLineNoiseReason ?? "—")} dB\n点击跳转到波形位置"));
            }
        }
        StatusText = $"完成：{result.Channels.Count} 通道，点击右侧热图格可跳转至原始波形绝对时间。";
    }

    private static string BuildChannelNote(SignalQualityChannelSummaryDto ch)
    {
        var parts = new List<string>();
        foreach (var (label, hint) in new[] { ("肌电", ch.Emg), ("眼电", ch.Eog), ("桥接", ch.Bridging) })
        {
            if (hint?.Flagged == true) parts.Add($"疑似{label}");
            else if (hint?.UnavailableReason is { Length: > 0 } reason) parts.Add($"{label}不可评估：{reason}");
        }
        if (ch.Eog?.Note?.Contains("缺少独立 EOG") == true) parts.Add("缺少独立 EOG，仅作提示");
        if (ch.IsExcludedAfterPreprocessing) parts.Add("处理后已排除");
        if (ch.IsInterpolated) parts.Add("已插值（非原始测量）");
        if (ch.RejectedDurationS > 0) parts.Add($"拒收 {ch.RejectedDurationS:F2}s");
        if (ch.MissingSamples > 0) parts.Add($"缺失 {ch.MissingSamples} 点");
        if (ch.FlatlineRatio is > 0) parts.Add($"平直 {ch.FlatlineRatio * 100:F1}%");
        return parts.Count > 0 ? string.Join(" · ", parts) : "正常";
    }
}
