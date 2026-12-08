using System.Windows.Controls;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class SleepStagingReviewAnalysisPanel : UserControl
{
    public SleepStagingReviewAnalysisPanel()
    {
        InitializeComponent();
        HypnogramChart.EpochClicked += OnHypnogramEpochClicked;
    }

    private void OnHypnogramEpochClicked(double startSeconds)
    {
        var vm = DataContext as RecordingReviewViewModel
            ?? (DataContext as ReviewAnalysisCardViewModel)?.Owner;
        if (vm is not null)
            _ = vm.SeekFromSleepStagingEpochAsync(startSeconds);
    }
}
