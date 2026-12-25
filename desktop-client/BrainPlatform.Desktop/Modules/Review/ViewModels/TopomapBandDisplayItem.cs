using System.Collections.ObjectModel;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed class TopomapBandDisplayItem(TopomapField band) : ObservableObject
{
    private TopomapField band = band;

    public TopomapField Field
    {
        get => band;
        set => SetProperty(ref band, value);
    }

    // Preserve bound items when PSD or RBP changes window or band selection.
    internal static void Synchronize(ObservableCollection<TopomapBandDisplayItem> items, IReadOnlyList<TopomapField> fields)
    {
        for (var index = 0; index < fields.Count; index++)
        {
            if (index < items.Count)
                items[index].Field = fields[index];
            else
                items.Add(new TopomapBandDisplayItem(fields[index]));
        }
        while (items.Count > fields.Count)
            items.RemoveAt(items.Count - 1);
    }
}
