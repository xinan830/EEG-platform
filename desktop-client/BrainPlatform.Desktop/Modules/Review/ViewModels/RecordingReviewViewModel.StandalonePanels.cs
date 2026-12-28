using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal static bool IsStandalonePanelId(string algorithmId) =>
        ReviewPanelCursorPolicy.IsStandalone(algorithmId);

    internal ReviewAnalysisCardViewModel CreateStandaloneSlot(string algorithmId)
    {
        var coordinator = analysisCoordinators.Values.First();
        return algorithmId switch
        {
            ConnectivityPanelId => new ReviewAnalysisCardViewModel(this, algorithmId, "功能连接", ReviewAnalysisPanelKind.Connectivity, null, coordinator, PositionSeconds),
            SleepStagingPanelId => new ReviewAnalysisCardViewModel(this, algorithmId, "睡眠分期", ReviewAnalysisPanelKind.SleepStaging, null, coordinator, PositionSeconds),
            SpikeNet2IedPanelId => new ReviewAnalysisCardViewModel(this, algorithmId, "AI 癫痫样放电检测", ReviewAnalysisPanelKind.SpikeNet2Ied, null, coordinator, PositionSeconds),
            MicrostatesPanelId => new ReviewAnalysisCardViewModel(this, algorithmId, "脑电微状态", ReviewAnalysisPanelKind.Microstates, null, coordinator, PositionSeconds),
            SpecparamPanelId => new ReviewAnalysisCardViewModel(this, algorithmId, "FOOOF 谱分解", ReviewAnalysisPanelKind.Specparam, null, coordinator, PositionSeconds),
            EntropyPanelId => new ReviewAnalysisCardViewModel(this, algorithmId, "熵值复杂度地图", ReviewAnalysisPanelKind.Entropy, null, coordinator, PositionSeconds),
            PacPanelId => new ReviewAnalysisCardViewModel(this, algorithmId, "PAC 相位耦合", ReviewAnalysisPanelKind.Pac, null, coordinator, PositionSeconds),
            DynamicConnectivityPanelId => new ReviewAnalysisCardViewModel(this, algorithmId, "动态连接状态", ReviewAnalysisPanelKind.DynamicConnectivity, null, coordinator, PositionSeconds),
            EnvelopeCapPanelId => new ReviewAnalysisCardViewModel(this, algorithmId, "包络共激活模式 (CAP)", ReviewAnalysisPanelKind.EnvelopeCap, null, coordinator, PositionSeconds),
            GaussianHmmPanelId => new ReviewAnalysisCardViewModel(this, algorithmId, "Gaussian-HMM", ReviewAnalysisPanelKind.GaussianHmm, null, coordinator, PositionSeconds),
            SourceLocalizationPanelId => new ReviewAnalysisCardViewModel(this, algorithmId, "3D 源定位 (模板)", ReviewAnalysisPanelKind.SourceLocalization, null, coordinator, PositionSeconds),
            _ => throw new InvalidOperationException($"未知独立面板：{algorithmId}"),
        };
    }

    internal bool TryClearStandaloneSlot(ReviewAnalysisCardViewModel slot)
    {
        if (slot.IsConnectivity) { ClearConnectivitySlot(slot); return true; }
        if (slot.IsSleepStaging) { ClearSleepStagingSlot(slot); return true; }
        if (slot.IsSpikeNet2Ied) { ClearSpikeNet2Slot(slot); return true; }
        if (slot.IsMicrostates) { ClearMicrostatesSlot(slot); return true; }
        if (slot.IsSpecparam) { ClearSpecparamSlot(slot); return true; }
        if (slot.IsEntropy) { ClearEntropySlot(slot); return true; }
        if (slot.IsPac) { ClearPacSlot(slot); return true; }
        if (slot.IsDynamicConnectivity) { ClearDynamicConnectivitySlot(slot); return true; }
        if (slot.IsEnvelopeCap) { ClearEnvelopeCapSlot(slot); return true; }
        if (slot.IsGaussianHmm) { ClearGaussianHmmSlot(slot); return true; }
        if (slot.IsSourceLocalization) { ClearSourceLocalizationSlot(slot); return true; }
        return false;
    }

    internal bool TryCancelStandaloneRequest(ReviewAnalysisCardViewModel slot, string? reason = null)
    {
        // Cancellation also revokes the result owned by the panel itself.
        reason ??= "分析输入已失效，等待重新计算。";
        if (slot.IsConnectivity)
        {
            CancelConnectivityRequest(reason);
            ConnectivityAnalysis.Clear(reason);
            return true;
        }
        if (slot.IsMicrostates) { CancelMicrostatesRequest(reason); return true; }
        if (slot.IsSpecparam) { CancelSpecparamRequest(reason); return true; }
        if (slot.IsEntropy) { CancelEntropyRequest(reason); return true; }
        if (slot.IsPac) { CancelPacRequest(reason); return true; }
        if (slot.IsDynamicConnectivity) { CancelDynamicConnectivityRequest(reason); return true; }
        if (slot.IsEnvelopeCap) { CancelEnvelopeCapRequest(reason); return true; }
        if (slot.IsGaussianHmm) { CancelGaussianHmmRequest(reason); return true; }
        if (slot.IsSourceLocalization) { CancelSourceLocalizationRequest(reason); return true; }
        return false;
    }

    internal Task<bool> TryRefreshStandaloneSlotAsync(ReviewAnalysisCardViewModel slot, CancellationToken token = default)
    {
        if (slot.IsSleepStaging) return RunTrueAsync(RefreshSleepStagingSlotAsync(slot, externalToken: token));
        if (slot.IsSpikeNet2Ied) return RunTrueAsync(RefreshSpikeNet2SlotAsync(slot, externalToken: token));
        if (slot.SupportsWindowCursorControl) return RunTrueAsync(RefreshWindowedSlotForCursorAsync(slot, token: token));
        return Task.FromResult(false);
    }

    private static async Task<bool> RunTrueAsync(Task task)
    {
        await task;
        return true;
    }
}
