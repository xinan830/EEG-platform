using System.ComponentModel;
using System.Net;
using System.Text.Json;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Montages.Domain;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Views.SourceLocalization;
using BrainPlatform.Desktop.Shared.Controls.Topomap;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal const string SourceLocalizationPanelId = "source_localization";

    private sealed record PendingSourceLocalizationRefresh(
        ReviewAnalysisCardViewModel Slot,
        bool Debounce,
        bool ForceRefresh,
        CancellationToken ExternalToken);

    private CancellationTokenSource? sourceLocCancellation;
    private long sourceLocRevision;
    private PendingSourceLocalizationRefresh? sourceLocPendingRefresh;
    private string? lastSourceLocRequestKey;
    private string? lastFsaverageCortexJson;

    public SourceLocalizationReviewViewModel SourceLocalizationAnalysis { get; } = new();
    public ICommand OpenSourceLocalizationAnalysisCommand { get; private set; } = null!;
    public ICommand RunSourceLocalizationAnalysisCommand { get; private set; } = null!;
    public bool IsSourceLocalizationAnalysisPanelOpen => ActiveAnalysisPanelKind == ReviewAnalysisPanelKind.SourceLocalization;

    private void InitializeSourceLocalizationAnalysis()
    {
        OpenSourceLocalizationAnalysisCommand =
            new AsyncRelayCommand(() => OpenAnalysisAsync(SourceLocalizationPanelId), ReportCommandError);
        RunSourceLocalizationAnalysisCommand = new AsyncRelayCommand(async () =>
        {
            if (GetOpenSlot(SourceLocalizationPanelId) is { } slot && !slot.IsClosed)
                await RefreshSourceLocalizationSlotAsync(slot, debounce: false, forceRefresh: true);
        }, ReportCommandError);
        SourceLocalizationAnalysis.PropertyChanged += OnSourceLocalizationPropertyChanged;
    }

    private void OnSourceLocalizationPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (LinkCoordinator.IsProgrammaticSyncActive) return;
        if (GetOpenSlot(SourceLocalizationPanelId) is not { } slot || slot.IsClosed) return;
        if (e.PropertyName == nameof(SourceLocalizationReviewViewModel.SelectedBandId) || (SourceLocalizationAnalysis.IsCustomBandSelected &&
            e.PropertyName is nameof(SourceLocalizationReviewViewModel.CustomLowHzText) or nameof(SourceLocalizationReviewViewModel.CustomHighHzText)))
            ReleaseEditedLink(slot);
        if (SourceLocalizationAnalysis.IsCustomBandSelected &&
            e.PropertyName is nameof(SourceLocalizationReviewViewModel.CustomLowHzText) or nameof(SourceLocalizationReviewViewModel.CustomHighHzText))
        {
            CancelSourceLocalizationRequest();
            slot.ClearComputedWindowRange();
            SourceLocalizationAnalysis.MarkStale("自定义频段已变化，请重新计算。");
            return;
        }
        if (e.PropertyName is nameof(SourceLocalizationReviewViewModel.SelectedIntervalSeconds) or
            nameof(SourceLocalizationReviewViewModel.SelectedMaxTimePoints) or
            nameof(SourceLocalizationReviewViewModel.SelectedSnr) or
            nameof(SourceLocalizationReviewViewModel.SelectedBandId))
        {
            if (SourceLocalizationAnalysis.IsCustomBandSelected &&
                !SourceLocalizationAnalysis.TryGetRequestedBand(out _, out _, out _, out var err))
            {
                CancelSourceLocalizationRequest();
                slot.ClearComputedWindowRange();
                SourceLocalizationAnalysis.MarkStale(err);
                return;
            }
            SourceLocalizationAnalysis.MarkStale("参数已变更，等待重新估计…");
            _ = RefreshSourceLocalizationSlotAsync(slot, debounce: true);
        }
    }

    private void ClearSourceLocalizationSlot(ReviewAnalysisCardViewModel slot)
    {
        CancelSourceLocalizationRequest();
        lastSourceLocRequestKey = null;
        if (ReferenceEquals(sourceLocPendingRefresh?.Slot, slot)) sourceLocPendingRefresh = null;
        SourceLocalizationAnalysis.Clear("3D 源定位面板已关闭。");
        slot.ClearComputedWindowRange();
        slot.AnalysisPreparationText = string.Empty;
    }

    private void CancelSourceLocalizationRequest(string? pendingMessage = null)
    {
        Interlocked.Increment(ref sourceLocRevision);
        if (SourceLocalizationAnalysis.HasData)
            SourceLocalizationAnalysis.MarkStale(pendingMessage ?? "分析输入已失效，等待重新检查…");
        sourceLocCancellation?.Cancel();
        sourceLocPendingRefresh = null;
        if (!string.IsNullOrEmpty(pendingMessage))
            SourceLocalizationAnalysis.SetLoadingStatus(pendingMessage);
    }

    internal async Task RefreshSourceLocalizationSlotAsync(
        ReviewAnalysisCardViewModel slot,
        bool debounce = false,
        bool forceRefresh = false,
        CancellationToken externalToken = default)
    {
        if (slot.IsClosed || slot.AlgorithmId != SourceLocalizationPanelId || isTimelineDragging) return;

        var previousWindow = slot.CompletedWindow;
        slot.ClearComputedWindowRange();
        if (analysisAlgorithmClient is not ISourceLocalizationClient client)
        {
            SourceLocalizationAnalysis.Clear("当前客户端未配置源定位服务。");
            slot.AnalysisPreparationText = "当前客户端未配置源定位服务。";
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (Preprocessing.AreScientificInputsBlocked)
        {
            CancelSourceLocalizationRequest();
            var blocked = Preprocessing.HasUnsavedChannelIdentities ? "通道身份尚未保存，源定位已暂停。" : Preprocessing.ReferenceStatusText;
            SourceLocalizationAnalysis.Clear(blocked);
            slot.AnalysisPreparationText = blocked;
            RaiseActiveSlotPreparationIfSame(slot);
            return;
        }

        if (sourceLocCancellation is not null)
        {
            var mergedForce = forceRefresh || (sourceLocPendingRefresh?.ForceRefresh ?? false);
            var mergedDebounce = debounce && !(forceRefresh || (sourceLocPendingRefresh is { Debounce: false }));
            sourceLocPendingRefresh = new(slot, mergedDebounce, mergedForce, externalToken);
            Interlocked.Increment(ref sourceLocRevision);
            if (SourceLocalizationAnalysis.HasData)
                SourceLocalizationAnalysis.MarkStale("参数或输入已变更，正在重新检查…");
            sourceLocCancellation.Cancel();
            return;
        }

        var canReuseCurrentResult = SourceLocalizationAnalysis.HasData && !SourceLocalizationAnalysis.IsStale;
        CancelSourceLocalizationRequest("正在核验模板源定位门禁…");
        var revision = Volatile.Read(ref sourceLocRevision);
        var cts = CancellationTokenSource.CreateLinkedTokenSource(analysisLifetime.Token, externalToken);
        sourceLocCancellation = cts;
        var token = cts.Token;

        try
        {
            if (debounce) await Task.Delay(180, token);
            token.ThrowIfCancellationRequested();

            var gate = await client.GetSourceLocalizationStatusAsync(forceRefresh, token);
            if (token.IsCancellationRequested || revision != Volatile.Read(ref sourceLocRevision) || slot.IsClosed) return;
            if (!gate.Available)
            {
                SourceLocalizationAnalysis.ApplyGateStatus(gate);
                slot.AnalysisPreparationText = $"门禁未开放（{gate.Code}）";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            slot.AnalysisPreparationText = "正在计算模板 sLORETA…";
            RaiseActiveSlotPreparationIfSame(slot);

            var recorded = analysisRecording ?? await EnsureRegisteredAnalysisRecordingAsync(slot.Coordinator, token);
            token.ThrowIfCancellationRequested();

            var montage = ResolveRequiredAnalysisMontage(recorded);
            if (montage is null || string.IsNullOrWhiteSpace(montage.Id))
            {
                SourceLocalizationAnalysis.Clear("未绑定可验证的分析导联快照，禁止源定位求解。");
                slot.AnalysisPreparationText = "缺少导联快照";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            var (startSeconds, endSeconds, _) = BeginCenteredWindow(slot);
            var channelNames = montage.Outputs.Where(o => o.Available).Select(o => o.Label).Where(n => !string.IsNullOrWhiteSpace(n)).ToArray();
            var selectedRef = ResolveStructuredRecordingReference(montage);

            if (!SourceLocalizationAnalysis.TryGetRequestedBand(out var bandId, out var lowHz, out var highHz, out var bandErr))
            {
                SourceLocalizationAnalysis.Clear(bandErr);
                slot.AnalysisPreparationText = "频段参数无效";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            var request = new SourceLocalizationRequest(
                StartSeconds: startSeconds,
                EndSeconds: endSeconds,
                MontageId: montage.Id,
                SelectedReference: selectedRef,
                ChannelNames: channelNames,
                Method: "sLORETA",
                MaxTimePoints: SourceLocalizationAnalysis.SelectedMaxTimePoints,
                Snr: SourceLocalizationAnalysis.SelectedSnr,
                TargetSfreqHz: 250.0d,
                FrequencyBand: bandId,
                LowHz: lowHz,
                HighHz: highHz,
                NotchHz: 50.0d,
                SummaryMode: "rms",
                Preprocessing: Preprocessing.BuildPayload(allowArtifactRemoval: true));

            var reqKey = $"{recorded.Id}|{gate.ModelVersion}|{gate.ManifestSha256}|{JsonSerializer.Serialize(request)}";
            if (!forceRefresh && previousWindow is not null && canReuseCurrentResult && string.Equals(reqKey, lastSourceLocRequestKey, StringComparison.Ordinal))
            {
                SourceLocalizationAnalysis.MarkCurrent();
                slot.SetComputedWindowRange(previousWindow.StartSeconds, previousWindow.EndSeconds, PositionSeconds);
                slot.AnalysisPreparationText = "模板源定位就绪";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }

            if (SourceLocalizationAnalysis.HasData)
                SourceLocalizationAnalysis.MarkStale("正在计算模板 sLORETA…");

            var response = await client.AnalyzeSourceLocalizationAsync(recorded.Id, request, token);
            if (token.IsCancellationRequested || revision != Volatile.Read(ref sourceLocRevision) || slot.IsClosed) return;

            SourceSurfaceGeometry? surface = SourceLocalizationAnalysis.SurfaceGeometry;
            if (surface is null || string.IsNullOrWhiteSpace(lastFsaverageCortexJson))
            {
                var cortexJson = await Topomap3DModelProvider.GetCortexModelJsonAsync("fsaverage", token);
                lastFsaverageCortexJson = cortexJson;
                surface = SourceSurfaceCompatibility.ParseFromCortexJson(cortexJson);
            }
            if (token.IsCancellationRequested || revision != Volatile.Read(ref sourceLocRevision) || slot.IsClosed) return;

            if (response.Available &&
                (!string.Equals(response.Provenance?.ModelVersion, gate.ModelVersion, StringComparison.Ordinal) ||
                 string.IsNullOrWhiteSpace(gate.ManifestSha256) ||
                 !string.Equals(response.Provenance?.AssetManifestSha256, gate.ManifestSha256, StringComparison.OrdinalIgnoreCase) ||
                 response.StartSeconds != request.StartSeconds || response.EndSeconds != request.EndSeconds))
            {
                SourceLocalizationAnalysis.Clear("源定位结果的模型版本、资产摘要或时间窗与当前请求不一致。");
                slot.AnalysisPreparationText = "源定位不可用";
                RaiseActiveSlotPreparationIfSame(slot);
                return;
            }
            lastSourceLocRequestKey = reqKey;
            SourceLocalizationAnalysis.Individual.Bind(analysisAlgorithmClient as IIndividualSourceClient, request, response);
            SourceLocalizationAnalysis.ApplyResponse(response, surface, recorded.Id, montage.Id, lastFsaverageCortexJson);
            slot.IsStale = false;
            if (SourceLocalizationAnalysis.HasData)
                RememberLinkResult(SourceLocalizationPanelId, slot, response.StartSeconds, response.EndSeconds);
            else
                slot.ClearComputedWindowRange();
            slot.AnalysisPreparationText = SourceLocalizationAnalysis.HasData
                ? "模板源定位就绪"
                : $"不可用（{(string.IsNullOrWhiteSpace(SourceLocalizationAnalysis.CompatibilityError) ? response.Code : "SURFACE_INCOMPATIBLE")}）";
            RaiseActiveSlotPreparationIfSame(slot);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (AlgorithmApiException ex) when (ex.StatusCode == HttpStatusCode.Conflict)
        {
            if (revision == Volatile.Read(ref sourceLocRevision) && !slot.IsClosed)
            {
                SourceLocalizationAnalysis.Clear($"模板源定位不可用：{ex.Message}");
                slot.AnalysisPreparationText = $"不可用（{ex.Code}）";
                RaiseActiveSlotPreparationIfSame(slot);
                try
                {
                    var refreshedGate = await client.GetSourceLocalizationStatusAsync(forceRefresh: true, token);
                    if (!token.IsCancellationRequested && revision == Volatile.Read(ref sourceLocRevision) && !slot.IsClosed && !refreshedGate.Available)
                        SourceLocalizationAnalysis.ApplyGateStatus(refreshedGate);
                }
                catch { /* Keep primary 409 error notice if refresh fails */ }
            }
        }
        catch (Exception ex)
        {
            if (revision == Volatile.Read(ref sourceLocRevision) && !slot.IsClosed)
            {
                SourceLocalizationAnalysis.Clear($"模板源定位不可用：{ex.Message}");
                slot.AnalysisPreparationText = "源定位不可用";
                RaiseActiveSlotPreparationIfSame(slot);
            }
        }
        finally
        {
            if (ReferenceEquals(sourceLocCancellation, cts)) sourceLocCancellation = null;
            cts.Dispose();
            if (sourceLocPendingRefresh is { Slot.IsClosed: false } pending && !analysisLifetime.IsCancellationRequested)
            {
                sourceLocPendingRefresh = null;
                _ = RefreshSourceLocalizationSlotAsync(
                    pending.Slot, pending.Debounce, pending.ForceRefresh, pending.ExternalToken);
            }
        }
    }

    private string ResolveStructuredRecordingReference(HistoricalMontageDescriptor montage)
    {
        var selectedProfile = montageSelection.Capture().SelectedMontage;
        if (selectedProfile is not null &&
            (string.Equals(selectedProfile.Id, montage.Id, StringComparison.Ordinal) ||
             string.Equals(selectedProfile.Id, montage.SourceProfileId, StringComparison.Ordinal)))
        {
            var eegChannels = selectedProfile.DerivedChannels;
            if (eegChannels.Count > 0)
            {
                var kinds = eegChannels.Select(c => c.NegativeKind).Distinct().ToArray();
                if (kinds.Length == 1)
                {
                    if (kinds[0] == MontageNegativeKind.OriginalHardwareReference)
                        return "REF";
                    if (kinds[0] == MontageNegativeKind.Mean)
                    {
                        var firstNegs = eegChannels[0].NegativeLabels;
                        var isStandard19Avg = firstNegs.Count == 19 && firstNegs.All(l => Standard19CorticalKeys.Contains(l.Trim()));
                        return isStandard19Avg ? "AVG" : $"MEAN({string.Join(",", firstNegs)})";
                    }
                    if (kinds[0] == MontageNegativeKind.Channel)
                    {
                        var neg = eegChannels[0].NegativeLabels.FirstOrDefault();
                        if (!string.IsNullOrWhiteSpace(neg))
                            return $"REF({neg})";
                    }
                }
            }
        }

        if (montage.IsAcquisitionDefault) return "REF";
        var availableLabels = montage.Outputs.Where(o => o.Available).Select(o => o.Label).ToArray();
        if (availableLabels.Length > 0 && availableLabels.All(l => l.EndsWith("-AVG", StringComparison.OrdinalIgnoreCase)))
            return "AVG";
        if (availableLabels.Length > 0 && availableLabels.All(l => l.EndsWith("-REF", StringComparison.OrdinalIgnoreCase)))
            return "REF";
        return montage.Label;
    }

    private static readonly HashSet<string> Standard19CorticalKeys = new(StringComparer.OrdinalIgnoreCase)
    {
        "Fp1", "Fp2", "F7", "F3", "Fz", "F4", "F8",
        "T3", "C3", "Cz", "C4", "T4",
        "T5", "P3", "Pz", "P4", "T6",
        "O1", "O2", "T7", "T8", "P7", "P8",
    };
}
