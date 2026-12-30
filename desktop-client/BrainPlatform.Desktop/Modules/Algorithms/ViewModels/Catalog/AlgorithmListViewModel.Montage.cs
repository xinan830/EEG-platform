using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Montages.Domain;

namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Catalog;

public sealed partial class AlgorithmListViewModel
{
    public bool HasSwitchableMontageProfiles => MontageProfiles.Count > 0;

    private void InitializeAlgorithmMontageSelection(string recordingId)
    {
        ClearAlgorithmMontageSelection();
        var profiles = MontageProfiles.Where(profile => profile.Available).ToArray();
        var acquisition = profiles.FirstOrDefault(profile => profile.IsAcquisitionDefault ||
            profile.SnapshotSource == "import_reference_declaration");
        montageSelection = new WorkspaceMontageSelection<HistoricalMontageDescriptor>(
            recordingId, acquisition, profiles);
        montageSelection.SelectionChanged += OnAlgorithmMontageSelectionChanged;
        ApplyAlgorithmMontageSelection(null, montageSelection.Capture());
        RaisePropertyChanged(nameof(MontageSelection));
        RaisePropertyChanged(nameof(SelectedMontageProfile));
        RaisePropertyChanged(nameof(HasSwitchableMontageProfiles));
        RaisePropertyChanged(nameof(AnalysisMontageText));
        RaisePropertyChanged(nameof(AnalysisMontageDetailsText));
    }

    private void ClearAlgorithmMontageSelection()
    {
        if (montageSelection is null)
            return;

        InvalidateAlgorithmConfiguration();
        montageSelection.SelectionChanged -= OnAlgorithmMontageSelectionChanged;
        montageSelection = null;
        RaisePropertyChanged(nameof(MontageSelection));
        RaisePropertyChanged(nameof(SelectedMontageProfile));
        RaisePropertyChanged(nameof(AnalysisMontageText));
        RaisePropertyChanged(nameof(AnalysisMontageDetailsText));
    }

    private void OnAlgorithmMontageSelectionChanged(
        object? sender,
        WorkspaceMontageSelectionChangedEventArgs<HistoricalMontageDescriptor> args)
    {
        if (!ReferenceEquals(sender, montageSelection) || disposed)
            return;

        ApplyAlgorithmMontageSelection(args.Previous, args.Current);
        RaisePropertyChanged(nameof(SelectedMontageProfile));
        RaisePropertyChanged(nameof(AnalysisMontageText));
        RaisePropertyChanged(nameof(AnalysisMontageDetailsText));
        ScheduleAutomaticRun();
    }

    private void ApplyAlgorithmMontageSelection(
        WorkspaceMontageSelectionSnapshot<HistoricalMontageDescriptor>? previous,
        WorkspaceMontageSelectionSnapshot<HistoricalMontageDescriptor> current)
    {
        var previousProfile = previous?.SelectedMontage;
        var currentProfile = current.SelectedMontage;
        var previousRole = previousProfile?.Outputs.FirstOrDefault(output =>
            string.Equals(output.Id, SelectedChannel, StringComparison.OrdinalIgnoreCase))?.Role
            ?? SelectedChannel;
        var previousSecondaryRole = previousProfile?.Outputs.FirstOrDefault(output =>
            string.Equals(output.Id, SelectedF4Channel, StringComparison.OrdinalIgnoreCase))?.Role
            ?? SelectedF4Channel;

        if (currentProfile is null)
        {
            RegisteredChannels.Clear();
            if (RegisteredRecording is { } rec && montageSelection?.AvailableMontages.Count == 0)
            {
                var rawChannels = (rec.AnalysisChannels is { Count: > 0 } ? rec.AnalysisChannels : rec.Channels)
                    .Where(ch => !string.IsNullOrWhiteSpace(ch))
                    .Distinct(StringComparer.OrdinalIgnoreCase);
                foreach (var ch in rawChannels)
                    RegisteredChannels.Add(ch);
                SelectedChannel = RegisteredChannels.FirstOrDefault() ?? string.Empty;
                SelectedF4Channel = RegisteredChannels.Count > 1 ? RegisteredChannels[1] : string.Empty;
            }
            else
            {
                SelectedChannel = string.Empty;
                SelectedF4Channel = string.Empty;
            }
            RaisePropertyChanged(nameof(RegisteredChannels));
            RaisePropertyChanged(nameof(HasRegisteredChannels));
            return;
        }

        RegisteredChannels.Clear();
        foreach (var output in currentProfile.Outputs
                     .Where(output => output.Available)
                     .Select(output => output.Id)
                     .Where(id => !string.IsNullOrWhiteSpace(id))
                     .Distinct(StringComparer.OrdinalIgnoreCase))
            RegisteredChannels.Add(output);

        var mapped = currentProfile.Outputs.FirstOrDefault(output =>
            output.Available && string.Equals(output.Role, previousRole, StringComparison.OrdinalIgnoreCase))?.Id;
        SelectedChannel = previous is null
            ? mapped ?? RegisteredChannels.FirstOrDefault() ?? string.Empty
            : mapped ?? string.Empty;

        if (!string.IsNullOrWhiteSpace(previousSecondaryRole))
        {
            var mappedSecondary = currentProfile.Outputs.FirstOrDefault(output =>
                output.Available && string.Equals(output.Role, previousSecondaryRole, StringComparison.OrdinalIgnoreCase))?.Id;
            SelectedF4Channel = mappedSecondary ?? string.Empty;
        }

        RaisePropertyChanged(nameof(RegisteredChannels));
        RaisePropertyChanged(nameof(HasRegisteredChannels));
    }

    private void InvalidateAlgorithmConfiguration()
    {
        FitInvalidated?.Invoke();
        configurationRevision++;
        runCoordinator.SupersedeForeground(configurationRevision);
        automaticRunPending = false;
        automaticRunDebounceTimer.Stop();
        InvalidateBackgroundFullRunDisplay();
        if (IsOnDemandAnalysis)
            ClearWindowAnalysis();
    }
}
