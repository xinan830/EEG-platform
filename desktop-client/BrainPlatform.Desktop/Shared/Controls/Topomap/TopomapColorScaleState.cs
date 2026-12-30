using System.ComponentModel;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Shared.Controls.Topomap;

public sealed class TopomapColorScaleState : INotifyPropertyChanged
{
    private readonly Dictionary<(string FieldId, string Unit), (double Minimum, double Maximum)> latestBounds = [];
    private readonly Dictionary<(string FieldId, string Unit), (double Minimum, double Maximum)> lockedBounds = [];
    private bool isLocked;

    public event PropertyChangedEventHandler? PropertyChanged;
    public event EventHandler? ScaleChanged;

    public bool IsLocked
    {
        get => isLocked;
        set
        {
            var changed = false;
            lock (latestBounds)
            {
                if (isLocked == value) return;
                isLocked = value;
                lockedBounds.Clear();
                if (isLocked)
                {
                    foreach (var entry in latestBounds)
                        lockedBounds[entry.Key] = entry.Value;
                }
                changed = true;
            }
            if (!changed) return;
            PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(IsLocked)));
            ScaleChanged?.Invoke(this, EventArgs.Empty);
        }
    }

    public static void Rebind(TopomapColorScaleState? previous, TopomapColorScaleState? next, EventHandler handler)
    {
        if (ReferenceEquals(previous, next)) return;
        if (previous is not null) previous.ScaleChanged -= handler;
        if (next is not null) next.ScaleChanged += handler;
    }

    public (double Minimum, double Maximum)? GetBounds(TopomapField band)
    {
        if (band.Unit == "ratio") return (0, 1);
        if (band.Unit is not ("uV^2" or "V^2/Hz")) return null;

        lock (latestBounds)
        {
            if (!isLocked) return null;
            return lockedBounds.TryGetValue((band.FieldId, band.Unit), out var bounds) ? bounds : null;
        }
    }

    public void Remember(TopomapField band, double minimum, double maximum)
    {
        if (band.Unit is not ("uV^2" or "V^2/Hz") || !double.IsFinite(minimum) || !double.IsFinite(maximum)) return;
        lock (latestBounds)
            latestBounds[(band.FieldId, band.Unit)] = (minimum, maximum);
    }

    public void Reset()
    {
        var hadAny = false;
        lock (latestBounds)
        {
            hadAny = latestBounds.Count > 0 || lockedBounds.Count > 0;
            latestBounds.Clear();
            lockedBounds.Clear();
        }
        if (hadAny)
            ScaleChanged?.Invoke(this, EventArgs.Empty);
    }
}
