using System.Collections.Frozen;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    private MontageProfile? temporaryWaveformMontage;
    public bool UsesOriginalInput => reviewReader.Manifest.PayloadFormat == "edf-bdf" &&
        montageSelection.AvailableMontages.Count == 0 && catalog.AcquisitionMontageStatus == AcquisitionMontageStatus.MissingSnapshot;
    public string RawInputLabel => "原始导联";
    public string RawReferenceHint => "当前录音缺少共同参考依据。若采集记录证实使用同一参考，请在项目录音的「更多选项 → 通道与参考」中确认并重新打开回溯。";

    public IReadOnlyList<HistoricalMontageDescriptor> ImportedInputs =>
        analysisRecording?.MontageCatalogue?.Where(m => m.Available && m.Id.StartsWith("input-", StringComparison.Ordinal)).ToArray() ?? [];
    public bool HasImportedInputs => UsesOriginalInput && ImportedInputs.Count != 0;

    private void InitializeImportedInput()
    {
        if (HasImportedInputs && montageSelection.Capture().ConfirmedRawId is null &&
            ImportedInputs.FirstOrDefault(m => m.SnapshotSource == "import_reference_declaration") is { } original)
            SelectImportedInput(original);
        RaisePropertyChanged(nameof(ImportedInputs));
        RaisePropertyChanged(nameof(HasImportedInputs));
        RaisePropertyChanged(nameof(HasCompatibleViewingMontages));
        RaisePropertyChanged(nameof(ImportedSelection));
    }

    private bool SelectImportedInput(HistoricalMontageDescriptor input)
    {
        IReadOnlyDictionary<int, string>? captions = null;
        if (input.SnapshotSource == "import_reference_declaration")
        {
            var electrodes = input.Outputs
                .Where(output => output.Available && output.Formula is { NegativeLabels.Count: 0 } formula &&
                    string.Equals(formula.NegativeKind, "originalhardwarereference", StringComparison.OrdinalIgnoreCase))
                .Select(output => output.Formula!.Positive)
                .ToHashSet(StringComparer.OrdinalIgnoreCase);
            captions = reviewReader.Manifest.Channels
                .Where(channel => channel.Label != null && electrodes.Contains(channel.Label))
                .ToFrozenDictionary(channel => channel.StreamIndex, channel => channel.Label!.Contains('-')
                    ? channel.Label!
                    : MontageDisplay.CreateName(channel.Label!, MontageNegativeKind.OriginalHardwareReference, null));
        }
        return montageSelection.SelectInput(null, input.Id, ProjectionFor(input), captions);
    }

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
            if (!HasImportedInputs || value == null || analysisRecording is not { } registered ||
                ImportedInputs.FirstOrDefault(m => m.Id == value.Id) is not { } input) return;
            var previous = montageSelection.Capture();
            if (!SelectImportedInput(input)) return;
            UpdateAlgorithmMontageInputs(registered, previous, montageSelection.Capture());
            InvalidateSlots(OpenAnalysisSlots.Where(slot => !slot.IsSpikeNet2Ied).ToArray());
            RaisePropertyChanged(nameof(ImportedSelection));
            RaisePropertyChanged(nameof(CurrentAnalysisMontageDisplayText));
            RefreshAllOpenPanelInspections();
        }
    }

    internal async Task ChooseImportedInputAsync(HistoricalMontageDescriptor selected)
    {
        if (ReferenceEquals(selected, ImportedSelection)) return;
        ImportedSelection = selected;
        await session.RefreshMontageSelectionAsync(playback.PositionSeconds);
        RaisePropertyChanged(nameof(CurrentViewingMontage));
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
