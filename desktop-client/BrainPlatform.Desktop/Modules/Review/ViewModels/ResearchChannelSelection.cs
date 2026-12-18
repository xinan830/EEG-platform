using System.Collections.ObjectModel;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

/// <summary>Coordinates selected-channel state with result-driven option refreshes.</summary>
internal sealed class ResearchChannelSelection
{
    private bool isRefreshing;

    public bool IsRefreshing => isRefreshing;

    // Opt in only for a display channel, never for channels requested for computation.
    public static string? MatchDisplayElectrode(IReadOnlyList<string> options, string? previous)
    {
        if (string.IsNullOrWhiteSpace(previous)) return previous;
        var exact = options.FirstOrDefault(x => string.Equals(x, previous, StringComparison.OrdinalIgnoreCase));
        if (exact is not null) return exact;

        static string Electrode(string name) =>
            name.Length > 4 && (name.EndsWith("-REF", StringComparison.OrdinalIgnoreCase) ||
                               name.EndsWith("-AVG", StringComparison.OrdinalIgnoreCase))
                ? name[..^4] : name;

        var electrode = Electrode(previous);
        var matches = options.Where(x => !string.IsNullOrWhiteSpace(x) &&
            string.Equals(Electrode(x), electrode, StringComparison.OrdinalIgnoreCase)).Take(2).ToArray();
        return matches.Length == 1 ? matches[0] : previous;
    }

    public bool ShouldIgnoreTransientClear(string? value) =>
        isRefreshing && string.IsNullOrWhiteSpace(value);

    public string? ReplaceOptions(
        ObservableCollection<string> options,
        IEnumerable<string> channelNames,
        string? selectedChannel,
        string? preferredInitialChannel = null) =>
        ReplaceOptions(
            channelNames,
            selectedChannel,
            refreshedOptions => Reconcile(options, refreshedOptions),
            preferredInitialChannel);

    public string? ReplaceOptions(
        IEnumerable<string> channelNames,
        string? selectedChannel,
        Action<IReadOnlyList<string>> replaceOptions,
        string? preferredInitialChannel = null)
    {
        var desired = channelNames
            .Where(name => !string.IsNullOrWhiteSpace(name))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToArray();
        var target = desired;
        if (!string.IsNullOrWhiteSpace(selectedChannel)
            && !desired.Contains(selectedChannel, StringComparer.OrdinalIgnoreCase))
            target = [.. desired, selectedChannel];

        isRefreshing = true;
        try
        {
            replaceOptions(target);

            if (!string.IsNullOrWhiteSpace(selectedChannel)) return selectedChannel;
            return desired.FirstOrDefault(channel => string.Equals(
                channel, preferredInitialChannel, StringComparison.OrdinalIgnoreCase))
                ?? desired.FirstOrDefault();
        }
        finally
        {
            isRefreshing = false;
        }
    }

    public void Clear(ObservableCollection<string> options)
    {
        isRefreshing = true;
        try { options.Clear(); }
        finally { isRefreshing = false; }
    }

    private static void Reconcile(
        ObservableCollection<string> options,
        IReadOnlyList<string> desired)
    {
        for (var index = options.Count - 1; index >= 0; index--)
        {
            var existing = options[index];
            if (!desired.Contains(existing, StringComparer.OrdinalIgnoreCase))
                options.RemoveAt(index);
        }

        for (var targetIndex = 0; targetIndex < desired.Count; targetIndex++)
        {
            var channel = desired[targetIndex];
            var currentIndex = IndexOf(options, channel);
            if (currentIndex < 0) options.Insert(targetIndex, channel);
            else if (currentIndex != targetIndex) options.Move(currentIndex, targetIndex);
        }
    }

    private static int IndexOf(IReadOnlyList<string> channels, string channel)
    {
        for (var index = 0; index < channels.Count; index++)
            if (string.Equals(channels[index], channel, StringComparison.OrdinalIgnoreCase)) return index;
        return -1;
    }
}
