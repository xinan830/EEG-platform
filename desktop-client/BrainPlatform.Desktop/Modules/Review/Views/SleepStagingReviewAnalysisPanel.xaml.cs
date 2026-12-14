using System.Windows.Controls;
using System.Windows;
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

    private void OnDetectMicrostructure(object sender, System.Windows.RoutedEventArgs e)
    {
        var vm = DataContext as RecordingReviewViewModel
            ?? (DataContext as ReviewAnalysisCardViewModel)?.Owner;
        if (vm is not null)
            _ = vm.DetectSleepMicrostructureAsync();
    }

    private void OnMicrostructureEventClicked(object sender, System.Windows.Input.MouseButtonEventArgs e)
    {
        if (sender is FrameworkElement { DataContext: SleepMicrostructureEventDto item })
        {
            var vm = DataContext as RecordingReviewViewModel
                ?? (DataContext as ReviewAnalysisCardViewModel)?.Owner;
            if (vm is not null) _ = vm.SeekFromSleepMicrostructureAsync(item.PeakSeconds);
        }
    }
}
