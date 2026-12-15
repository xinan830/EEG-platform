using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal static bool IsStandalonePanelId(string algorithmId) =>
        algorithmId is ConnectivityPanelId or SleepStagingPanelId or MicrostatesPanelId or SpecparamPanelId or EntropyPanelId or PacPanelId or DynamicConnectivityPanelId or EnvelopeCapPanelId or GaussianHmmPanelId or SourceLocalizationPanelId;

    internal ReviewAnalysisCardViewModel CreateStandaloneSlot(string algorithmId)
    {
        var coordinator = analysisCoordinators.Values.First();
        return algorithmId switch
        {
            ConnectivityPanelId => new ReviewAnalysisCardViewModel(this, algorithmId, "功能连接", ReviewAnalysisPanelKind.Connectivity, null, coordinator, PositionSeconds),
            SleepStagingPanelId => new ReviewAnalysisCardViewModel(this, algorithmId, "睡眠分期", ReviewAnalysisPanelKind.SleepStaging, null, coordinator, PositionSeconds),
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

    internal bool TryCancelStandaloneRequest(ReviewAnalysisCardViewModel slot)
    {
        if (slot.IsConnectivity) { CancelConnectivityRequest(); return true; }
        if (slot.IsMicrostates) { CancelMicrostatesRequest(); return true; }
        if (slot.IsSpecparam) { CancelSpecparamRequest(); return true; }
        if (slot.IsEntropy) { CancelEntropyRequest(); return true; }
        if (slot.IsPac) { CancelPacRequest(); return true; }
        if (slot.IsDynamicConnectivity) { CancelDynamicConnectivityRequest(); return true; }
        if (slot.IsEnvelopeCap) { CancelEnvelopeCapRequest(); return true; }
        if (slot.IsGaussianHmm) { CancelGaussianHmmRequest(); return true; }
        if (slot.IsSourceLocalization) { CancelSourceLocalizationRequest(); return true; }
        return false;
    }

    internal Task<bool> TryRefreshStandaloneSlotAsync(ReviewAnalysisCardViewModel slot, CancellationToken token = default)
    {
        if (slot.IsConnectivity) return RunTrueAsync(RefreshConnectivitySlotAsync(slot, externalToken: token));
        if (slot.IsSleepStaging) return RunTrueAsync(RefreshSleepStagingSlotAsync(slot, externalToken: token));
        if (slot.IsMicrostates) return RunTrueAsync(RefreshMicrostatesSlotAsync(slot, externalToken: token));
        if (slot.IsSpecparam) return RunTrueAsync(RefreshSpecparamSlotAsync(slot, externalToken: token));
        if (slot.IsEntropy) return RunTrueAsync(RefreshEntropySlotAsync(slot, externalToken: token));
        if (slot.IsPac) return RunTrueAsync(RefreshPacSlotAsync(slot, externalToken: token));
        if (slot.IsDynamicConnectivity) return RunTrueAsync(RefreshDynamicConnectivitySlotAsync(slot, externalToken: token));
        if (slot.IsEnvelopeCap) return RunTrueAsync(RefreshEnvelopeCapSlotAsync(slot, externalToken: token));
        if (slot.IsGaussianHmm) return RunTrueAsync(RefreshGaussianHmmSlotAsync(slot, externalToken: token));
        if (slot.IsSourceLocalization) return RunTrueAsync(RefreshSourceLocalizationSlotAsync(slot, externalToken: token));
        return Task.FromResult(false);
    }

    private static async Task<bool> RunTrueAsync(Task task)
    {
        await task;
        return true;
    }
}
