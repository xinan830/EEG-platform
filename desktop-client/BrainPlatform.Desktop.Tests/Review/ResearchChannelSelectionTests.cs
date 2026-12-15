using System.Collections.ObjectModel;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class ResearchChannelSelectionTests
{
    [Fact]
    public void ReplacingOptions_IgnoresTransientTwoWayClearAndKeepsSelectedChannel()
    {
        var selection = new ResearchChannelSelection();
        var options = new ObservableCollection<string>(["F3", "O1"]);
        var selected = "O1";
        var transientClearWasIgnored = false;
        options.CollectionChanged += (_, _) =>
        {
            if (selection.ShouldIgnoreTransientClear(null))
            {
                transientClearWasIgnored = true;
                return;
            }
            selected = null!;
        };

        selected = selection.ReplaceOptions(options, ["O1", "F3", "C3"], selected)!;

        Assert.True(transientClearWasIgnored);
        Assert.Equal("O1", selected);
        Assert.Equal(["O1", "F3", "C3"], options);
        Assert.False(selection.IsRefreshing);
    }

    [Fact]
    public void ReplacingOptions_RetainsUnavailableSelectionWithoutFallingBackToFirstOption()
    {
        var selection = new ResearchChannelSelection();
        var options = new ObservableCollection<string>(["O1", "F3"]);

        var selected = selection.ReplaceOptions(options, ["F3", "C3"], "O1");

        Assert.Equal("O1", selected);
        Assert.Equal(["F3", "C3", "O1"], options);
    }

    [Fact]
    public void ReplacingOptions_UsesPreferredChannelOnlyForInitialSelection()
    {
        var selection = new ResearchChannelSelection();
        var options = new ObservableCollection<string>();

        var selected = selection.ReplaceOptions(options, ["O1", "F3"], null, "F3");

        Assert.Equal("F3", selected);
        Assert.Equal(["O1", "F3"], options);
    }
}
