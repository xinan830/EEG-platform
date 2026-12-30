using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Projects.Api;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    private MontageProfile? temporaryWaveformMontage;
    private string? CommonInputId => montageSelection.AvailableMontages.Count == 0
        ? analysisRecording?.MontageCatalogue?.SingleOrDefault(m => m.Available &&
            m.SnapshotSource == "import_user_confirmation" && !m.IsAcquisitionDefault)?.Id
        : null;
    public bool CanConfirmRawReference => UsesOriginalInput && CommonInputId != null;
    public bool UsesOriginalInput => reviewReader.Manifest.PayloadFormat == "edf-bdf" &&
        montageSelection.AvailableMontages.Count == 0 && catalog.AcquisitionMontageStatus == AcquisitionMontageStatus.MissingSnapshot;
    public string RawInputLabel => CommonReferenceConfirmed ? "原始导联 · 共同参考" : "原始导联";
    public string RawReferenceHint => CanConfirmRawReference
        ? "原始导联未注明共同参考。仅在采集记录证实各 EEG 通道共用同一参考后，勾选「确认共同参考」。"
        : "无法验证共同参考，请检查原始双极通道、标准电极标签和采集参考信息。";

    public IReadOnlyList<HistoricalMontageDescriptor> ImportedInputs =>
        analysisRecording?.MontageCatalogue?.Where(m => m.Available && m.Id.StartsWith("input-", StringComparison.Ordinal)).ToArray() ?? [];
    private MontageProfile? ProjectionFor(HistoricalMontageDescriptor input)
    {
        if (input.SnapshotSource != "import_derived") return null;
        var channels = OnlineMontageSource;
        var definitions = input.Outputs.Select((output, i) =>
        {
            var f = output.Formula ?? throw new InvalidOperationException("分析导联缺少公式。");
            return new DerivedMontageChannel(output.Id, f.Positive,
                Enum.Parse<MontageNegativeKind>(f.NegativeKind, true), f.NegativeLabels, i);
        }).ToArray();
        return new MontageProfile(input.Id, input.Label, "", MontageProfileSource.System, channels.DeviceSignature,
            ChannelConfigurationFingerprint.Create(channels), channels, definitions, 1, recordingStartUtc, recordingStartUtc,
            input.Fingerprint, input.AverageReferenceLabels);
    }

    public HistoricalMontageDescriptor? ImportedSelection
    {
        get => ImportedInputs.FirstOrDefault(m => m.Id == montageSelection.Capture().ConfirmedRawId);
        set
        {
            if (!CommonReferenceConfirmed || value == null || analysisRecording is not { } registered ||
                !ImportedInputs.Any(m => ReferenceEquals(m, value))) return;
            var previous = montageSelection.Capture();
            if (!montageSelection.SelectInput(null, value.Id, ProjectionFor(value))) return;
            UpdateAlgorithmMontageInputs(registered, previous, montageSelection.Capture());
            InvalidateSlots(OpenAnalysisSlots.Where(slot => !slot.IsSpikeNet2Ied).ToArray());
            RaisePropertyChanged(nameof(ImportedSelection));
            RaisePropertyChanged(nameof(CurrentAnalysisMontageDisplayText));
            RefreshAllOpenPanelInspections();
        }
    }

    internal async Task ChangeReferenceAsync(bool enable)
    {
        if (reviewReader is not BackendRecordingAccessSession reader || analysisRecording is not { } registered)
            throw new InvalidOperationException("当前记录不支持参考确认。");
        var state = await reader.ChangeReferenceAsync(enable);
        if (isDisposing) return;
        if (!enable) CommonReferenceConfirmed = false;
        analysisRecording = registered with { MontageCatalogue = [.. state.Catalogue, .. state.Derived.Where(m => m.Available)] };
        RaisePropertyChanged(nameof(ImportedInputs));
        if (enable) CommonReferenceConfirmed = true;
        RaisePropertyChanged(nameof(ImportedSelection));
        await session.RefreshMontageSelectionAsync(playback.PositionSeconds);
    }

    internal async Task ChooseImportedInputAsync(HistoricalMontageDescriptor selected)
    {
        if (ReferenceEquals(selected, ImportedSelection)) return;
        ImportedSelection = selected;
        await session.RefreshMontageSelectionAsync(playback.PositionSeconds);
        RaisePropertyChanged(nameof(CurrentViewingMontage));
    }

    public bool CommonReferenceConfirmed
    {
        get => montageSelection.Capture().ConfirmedRawId != null;
        set
        {
            if (!value)
            {
                if (montageSelection.Capture().ConfirmedRawId is null) return;
                var prev = montageSelection.Capture();
                if (!montageSelection.SelectInput(null, null)) return;
                RaisePropertyChanged(nameof(CommonReferenceConfirmed));
                RaisePropertyChanged(nameof(RawInputLabel));
                RaisePropertyChanged(nameof(CurrentAnalysisMontageDisplayText));
                if (analysisRecording is { } reg)
                    UpdateAlgorithmMontageInputs(reg, prev, montageSelection.Capture());
                InvalidateSlots(OpenAnalysisSlots.Where(slot => !slot.IsSpikeNet2Ied).ToArray());
                RefreshAllOpenPanelInspections();
                return;
            }
            if (!UsesOriginalInput || analysisRecording is not { } registered || CommonInputId is not { } id) return;
            var previous = montageSelection.Capture();
            if (!montageSelection.SelectInput(null, id)) return;
            RaisePropertyChanged(nameof(CommonReferenceConfirmed));
            RaisePropertyChanged(nameof(RawInputLabel));
            RaisePropertyChanged(nameof(CurrentAnalysisMontageDisplayText));
            UpdateAlgorithmMontageInputs(registered, previous, montageSelection.Capture());
            InvalidateSlots(OpenAnalysisSlots.Where(slot => !slot.IsSpikeNet2Ied).ToArray());
            RefreshAllOpenPanelInspections();
        }
    }
    public MontageProfile? TemporaryWaveformMontage => temporaryWaveformMontage;
    public bool IsTemporaryWaveformMontageActive => temporaryWaveformMontage is not null;
    public string TemporaryWaveformMontageBadgeText => temporaryWaveformMontage is { } temp ? $"仅显示：{temp.DisplayName}" : string.Empty;
    public string CurrentAnalysisMontageDisplayText =>
        ImportedSelection?.Label ?? montageSelection.Capture().SelectedMontage?.DisplayName
        ?? AcquisitionMontage?.DisplayName
        ?? RawInputLabel;

    public ChannelConfigurationProfile OnlineMontageSource => catalog.AcquisitionMontage?.ChannelConfigurationSnapshot
        ?? new ChannelConfigurationProfile($"review-{recordingId}", "当前记录通道", string.Empty,
            ChannelConfigurationSource.User, reviewReader.Manifest.DeviceId,
            reviewReader.Manifest.Channels
                .Where(channel => channel.Kind is AcquisitionChannelKind.Reference or AcquisitionChannelKind.Bipolar)
                .Where(channel => !string.IsNullOrWhiteSpace(channel.Label))
                .Select((channel, index) => new ChannelConfigurationEntry(channel.NativeChannelIndex,
                    channel.Kind, channel.Label!, true, index)).ToArray(), recordingStartUtc, recordingStartUtc);

    /// <summary>Stores and selects a full waveform-only profile without changing analysis selection.</summary>
    public async Task SetTemporaryWaveformMontageAsync(MontageProfile profile)
    {
        BrainPlatform.Desktop.Modules.Montages.Domain.TemporaryWaveformMontage.ValidateSources(
            profile, catalog.RawSignalView.ChannelLabels);
        temporaryWaveformMontage = profile;
        RaisePropertyChanged(nameof(TemporaryWaveformMontage));
        RaisePropertyChanged(nameof(IsTemporaryWaveformMontageActive));
        RaisePropertyChanged(nameof(TemporaryWaveformMontageBadgeText));
        RaisePropertyChanged(nameof(CompatibleViewingMontages));
        RaisePropertyChanged(nameof(HasCompatibleViewingMontages));
        await session.SetTemporaryMontageProfileAsync(profile);
        RaisePropertyChanged(nameof(CurrentViewingMontage));
        RefreshAllOpenPanelInspections();
    }

    /// <summary>Exits temporary display-only montage and restores the workspace analysis montage.</summary>
    public async Task ClearTemporaryWaveformMontageAsync()
    {
        if (temporaryWaveformMontage is null) return;
        temporaryWaveformMontage = null;
        RaisePropertyChanged(nameof(TemporaryWaveformMontage));
        RaisePropertyChanged(nameof(IsTemporaryWaveformMontageActive));
        RaisePropertyChanged(nameof(TemporaryWaveformMontageBadgeText));
        RaisePropertyChanged(nameof(CompatibleViewingMontages));
        RaisePropertyChanged(nameof(HasCompatibleViewingMontages));
        await session.SetTemporaryMontageProfileAsync(null);
        Preprocessing?.SetDisplayMontageCompatible(true);
        RaisePropertyChanged(nameof(CurrentViewingMontage));
        RefreshAllOpenPanelInspections();
    }
}
