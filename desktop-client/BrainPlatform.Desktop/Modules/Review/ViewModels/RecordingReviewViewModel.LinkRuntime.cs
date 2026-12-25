using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    internal ReviewLinkTargetRuntimeInfo BuildTargetRuntimeInfo(string targetPanelId)
    {
        var slot = GetOpenSlot(targetPanelId);
        var montage = analysisRecording is not null ? ResolveRequiredAnalysisMontage(analysisRecording) : null;
        var allOutputs = montage?.Outputs.Where(o => o.Available).Select(o => o.Label).ToArray() ?? [];
        var outputIds = montage?.Outputs.Where(o => o.Available).Select(o => o.Id).ToArray() ?? [];
        var cortical = montage?.Outputs.Where(AnalysisMontageEligibility.IsCorticalCandidate)
            .Select(o => o.Label).ToArray() ?? [];
        var excluded = allOutputs.Except(cortical, StringComparer.OrdinalIgnoreCase).ToArray();
        var locked = LinkCoordinator.GetTargetState(targetPanelId)?.LockedWindow;
        var fit = targetPanelId == SpecparamPanelId ? SpecparamAnalysis.ResolveSelectedFreqBounds() : default;

        ReviewLinkTargetRuntimeInfo info = targetPanelId switch
        {
            "source_localization" => new(
                targetPanelId, "3D 源定位 (模板)", slot is not null, SourceLocalizationAnalysis.HasData,
                DurationSeconds, Preprocessing.AreScientificInputsBlocked,
                Preprocessing.HasUnsavedChannelIdentities ? "通道身份尚未保存，源定位已暂停。" : Preprocessing.ReferenceStatusText,
                allOutputs, cortical, excluded,
                SourceLocalizationAnalysis.LatestResponse?.StartSeconds ?? locked?.StartSeconds,
                SourceLocalizationAnalysis.LatestResponse?.EndSeconds ?? locked?.EndSeconds,
                SourceLocalizationAnalysis.SelectedBandId,
                SourceLocalizationAnalysis.LatestResponse?.Provenance?.LowHz,
                SourceLocalizationAnalysis.LatestResponse?.Provenance?.HighHz,
                null, slot?.AppliedResultDigest,
                SourceLocalizationGateAvailable: SourceLocalizationAnalysis.GateStatus?.Available ?? !SourceLocalizationAnalysis.IsGateBlocked,
                SourceLocalizationGateReason: SourceLocalizationAnalysis.GateReasonText),
            "psd" => new(targetPanelId, "PSD 功率谱", slot is not null, PsdAnalysis.HasResult, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText, PsdAnalysis.Channels.Count > 0 ? PsdAnalysis.Channels : allOutputs, cortical, excluded,
                slot?.CurrentWindow?.Window is { } pw && samplingRateHz > 0 ? pw.StartSample / samplingRateHz : locked?.StartSeconds,
                slot?.CurrentWindow?.Window is { } pw2 && samplingRateHz > 0 ? pw2.EndSample / samplingRateHz : locked?.EndSeconds,
                PsdAnalysis.SelectedTopomapBandId, null, null, PsdAnalysis.SelectedChannel,
                slot?.AppliedResultDigest),
            "rbp" => new(targetPanelId, "RBP 相对带功率", slot is not null, RbpAnalysis.HasResult, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText, RbpParameters.Channels.Count > 0 ? RbpParameters.Channels : outputIds, cortical, excluded,
                slot?.CurrentWindow?.Window is { } rw && samplingRateHz > 0 ? rw.StartSample / samplingRateHz : locked?.StartSeconds,
                slot?.CurrentWindow?.Window is { } rw2 && samplingRateHz > 0 ? rw2.EndSample / samplingRateHz : locked?.EndSeconds,
                RbpAnalysis.SelectedTopomapBandId, null, null, RbpParameters.Channel,
                slot?.AppliedResultDigest),
            "stft" => new(targetPanelId, "STFT 时频图", slot is not null, StftAnalysis.HasResult, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText, StftParameters.Channels.Count > 0 ? StftParameters.Channels : outputIds, cortical, excluded,
                locked?.StartSeconds, locked?.EndSeconds, null, 1.0d, 50.0d, StftParameters.Channel,
                slot?.AppliedResultDigest),
            "specparam" => new(targetPanelId, "FOOOF 谱分解", slot is not null, SpecparamAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                SpecparamAnalysis.AvailableChannels.Count > 0 ? SpecparamAnalysis.AvailableChannels : cortical, cortical, excluded,
                locked?.StartSeconds, locked?.EndSeconds,
                SpecparamAnalysis.SelectedFreqRangeId, fit.MinHz, fit.MaxHz, SpecparamAnalysis.SelectedChannel,
                slot?.AppliedResultDigest),
            "connectivity" => new(targetPanelId, "静态功能连接", slot is not null, ConnectivityAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                allOutputs, cortical, excluded, locked?.StartSeconds, locked?.EndSeconds,
                ConnectivityAnalysis.SelectedBand, null, null, null, slot?.AppliedResultDigest),
            "dynamic_connectivity" => new(targetPanelId, "动态连接状态", slot is not null, DynamicConnectivityAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                allOutputs, cortical, excluded, locked?.StartSeconds, locked?.EndSeconds,
                DynamicConnectivityAnalysis.SelectedBand, null, null, null, slot?.AppliedResultDigest,
                DynamicConnectivityAnalysis.SelectedWindowSeconds, DynamicConnectivityAnalysis.SelectedStepSeconds),
            "envelope_cap" => new(targetPanelId, "包络共激活 (CAP)", slot is not null, EnvelopeCapAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                allOutputs, cortical, excluded, locked?.StartSeconds, locked?.EndSeconds,
                EnvelopeCapAnalysis.SelectedBand, null, null, null, slot?.AppliedResultDigest),
            "gaussian_hmm" => new(targetPanelId, "Gaussian-HMM", slot is not null, GaussianHmmAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                allOutputs, cortical, excluded, locked?.StartSeconds, locked?.EndSeconds,
                GaussianHmmAnalysis.SelectedBand, null, null, null, slot?.AppliedResultDigest),
            "entropy" => new(targetPanelId, "熵值复杂度地图", slot is not null, EntropyAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                EntropyAnalysis.AvailableChannels.Count > 0 ? EntropyAnalysis.AvailableChannels : cortical, cortical, excluded,
                locked?.StartSeconds, locked?.EndSeconds,
                null, 1.0d, 40.0d, EntropyAnalysis.SelectedChannel, slot?.AppliedResultDigest),
            "microstates" => new(targetPanelId, "脑电微状态", slot is not null, MicrostatesAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                allOutputs, cortical, excluded, locked?.StartSeconds, locked?.EndSeconds,
                MicrostatesAnalysis.SelectedBandpass, null, null, null, slot?.AppliedResultDigest),
            "pac" => new(targetPanelId, "PAC 相位耦合", slot is not null, PacAnalysis.HasData, DurationSeconds,
                Preprocessing.AreScientificInputsBlocked, Preprocessing.ReferenceStatusText,
                PacAnalysis.AvailableChannels.Count > 0 ? PacAnalysis.AvailableChannels : cortical, cortical, excluded,
                locked?.StartSeconds, locked?.EndSeconds,
                null, null, null, PacAnalysis.SelectedChannel, slot?.AppliedResultDigest),
            _ => new(targetPanelId, targetPanelId, slot is not null, false, DurationSeconds, false, null, allOutputs, cortical, excluded, null, null, null, null, null, null, null),
        };
        if (!info.IsScientificInputBlocked && AnalysisMontageEligibility.BlockReason(targetPanelId, montage) is { } reason)
            return info with { IsScientificInputBlocked = true, ScientificBlockReason = reason, HasExistingResult = false, LastInputDigest = null };
        return slot is { IsStale: false } && (!slot.SupportsWindowCursorControl || HasCurrentWindowInputs(slot)) ? info : info with { HasExistingResult = false, LastInputDigest = null };
    }

}
