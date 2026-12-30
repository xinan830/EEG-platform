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

    public bool CommonReferenceConfirmed
    {
        get => montageSelection.Capture().ConfirmedRawId != null;
        set
        {
            if (!UsesOriginalInput || analysisRecording is not { } registered || CommonInputId is not { } id) return;
            var previous = montageSelection.Capture();
            if (!montageSelection.SelectInput(null, value ? id : null)) return;
            RaisePropertyChanged(nameof(CommonReferenceConfirmed));
            RaisePropertyChanged(nameof(RawInputLabel));
            UpdateAlgorithmMontageInputs(registered, previous, montageSelection.Capture());
            InvalidateSlots(OpenAnalysisSlots.Where(slot => !slot.IsSpikeNet2Ied).ToArray());
        }
    }
    public MontageProfile? TemporaryWaveformMontage => temporaryWaveformMontage;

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
        RaisePropertyChanged(nameof(CompatibleViewingMontages));
        RaisePropertyChanged(nameof(HasCompatibleViewingMontages));
        await session.SetTemporaryMontageProfileAsync(profile);
        RaisePropertyChanged(nameof(CurrentViewingMontage));
    }
}
