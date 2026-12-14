using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Preprocessing;

/// <summary>Publishes ICA selections only after the backend acknowledges the model-bound decision.</summary>
public sealed partial class ReviewPreprocessingViewModel
{
    public async Task ConfirmIcaSelectionAsync(IReadOnlyList<int> excludedIndices, string? fitFingerprint)
    {
        if (IsBusy || pendingIca is not { CanApplyToContinuous: true } pending ||
            pendingIcaRevision != configurationRevision || string.IsNullOrWhiteSpace(fitFingerprint) ||
            !string.Equals(pending.IcaFitFingerprint, fitFingerprint, StringComparison.Ordinal) ||
            excludedIndices.Any(index => !pending.Components.Any(c => c.ComponentIndex == index)))
            throw new InvalidOperationException("ICA 选择与当前已审查模型不匹配，请重新审查。");

        var client = RequireClient();
        var excluded = excludedIndices.Distinct().OrderBy(i => i).ToArray();
        var operation = BeginInspection();
        StatusMessage = "正在保存 ICA 审查决策，保存成功后才会应用…";
        try
        {
            var response = await client.SaveIcaReviewDecisionAsync(pending.RecordingId,
                new IcaReviewDecisionRequest(fitFingerprint, excluded), operation.Token);
            EnsureInspectionCurrent(operation);
            if (!ReferenceEquals(pendingIca, pending))
                throw new OperationCanceledException("本次 ICA 审查已取消，请重新审查。");
            if (!response.Available || response.IsStale || response.Decision is not { } saved ||
                response.RecordingId != pending.RecordingId || saved.RecordingId != pending.RecordingId ||
                saved.IcaFitFingerprint != fitFingerprint || string.IsNullOrWhiteSpace(saved.ConfirmedAt) ||
                !saved.UserExcludedComponents.OrderBy(i => i).SequenceEqual(excluded))
                throw new InvalidOperationException("后端未确认本次 ICA 选择，请重新审查并保存。");

            PublishConfirmedIca(pending, fitFingerprint, excluded);
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex)
        {
            EnsureInspectionCurrent(operation);
            if (!ReferenceEquals(pendingIca, pending))
                throw new OperationCanceledException("本次 ICA 审查已取消。");
            StatusMessage = $"ICA 决策保存失败，本次选择尚未应用：{ex.Message}";
            throw;
        }
        finally { EndInspection(operation); }
    }

    private void PublishConfirmedIca(IcaInspectionResponse pending, string fitFingerprint, int[] excluded)
    {
        icaFitFingerprint = fitFingerprint;
        if (SelectedEogChannels.Count > 0 || SelectedEcgChannels.Count > 0) InvalidateArtifactInspection();
        confirmedIcaExcluded = excluded;
        icaInvalidatedPendingReview = false;
        removalMethod = "ica_infomax";
        RaisePropertyChanged(nameof(RemovalMethod));
        RaisePropertyChanged(nameof(IcaFitFingerprint));
        RaisePropertyChanged(nameof(ConfirmedIcaExcluded));
        var proxyNote = pending.EogChannelSource switch
        {
            "frontal_eeg_proxy" => "（前额代理回退）",
            "configured_eog_proxy" => "（已配置 EOG 代理）",
            "dedicated_eog" => "（专用 EOG）",
            "explicit_channel" => "（本次指定参考）",
            _ => "",
        };
        var recSummary = ReviewPreprocessingProjection.FormatComponentList(pending.RecommendedExcludeComponents);
        IcaSummaryText = $"已确认剔除 {ReviewPreprocessingProjection.FormatComponentList(excluded)}（系统推荐 {recSummary}）{proxyNote} · 指纹 {fitFingerprint[..Math.Min(8, fitFingerprint.Length)]}";
        StatusMessage = $"ICA 决策已保存（{IcaSummaryText}），后续科学分析将复用该模型与选择。";
        pendingIca = null;
        NotifyConfigAndVisuals();
    }
}
