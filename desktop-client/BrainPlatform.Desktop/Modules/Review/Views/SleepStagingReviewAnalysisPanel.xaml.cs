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
        HypnogramChart.ViewportChanged += OnHypnogramViewportChanged;
    }

    private void OnHypnogramViewportChanged(bool isZoomed, double? presetMinutes, string rangeText)
    {
        var vm = DataContext as RecordingReviewViewModel
            ?? (DataContext as ReviewAnalysisCardViewModel)?.Owner;
        vm?.SleepStagingAnalysis.UpdateHypnogramViewport(isZoomed, presetMinutes, rangeText);
    }

    private void OnHypnogramZoomClick(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { Tag: string tag }) return;
        if (tag == "full")
        {
            HypnogramChart.SetOverview();
        }
        else if (double.TryParse(tag, out var minutes))
        {
            HypnogramChart.SetZoomMinutes(minutes);
        }
    }

    private void OnHypnogramEpochClicked(double startSeconds)
    {
        var vm = DataContext as RecordingReviewViewModel
            ?? (DataContext as ReviewAnalysisCardViewModel)?.Owner;
        if (vm is not null)
            _ = vm.SeekFromSleepStagingEpochAsync(startSeconds);
    }

    private async void OnReview(object sender, RoutedEventArgs e)
    {
        var vm = DataContext as RecordingReviewViewModel ?? (DataContext as ReviewAnalysisCardViewModel)?.Owner;
        if (vm?.SleepStagingAnalysis.Result is not { } result || sender is not Button { Tag: string action }) return;
        if (action == "load")
        {
            var open = new Microsoft.Win32.OpenFileDialog { Filter = "JSON|*.json" };
            if (open.ShowDialog() != true) return;
            try
            {
                var json = await System.IO.File.ReadAllTextAsync(open.FileName);
                var saved = System.Text.Json.JsonSerializer.Deserialize<SleepStagingResponse>(json);
                if (!ReferenceEquals(result, vm.SleepStagingAnalysis.Result)) return;
                if (saved?.Review is not { Corrections: not null } edit ||
                    edit.OriginalDigest != (result.Review?.OriginalDigest ?? result.StagingDigest))
                    throw new InvalidOperationException("未找到对应当前分期版本的复核记录。");
                await vm.ApplySleepReviewAsync(action, edit);
            }
            catch (Exception ex) { vm.SleepStagingAnalysis.StatusText = $"载入失败 · {ex.Message}"; }
            return;
        }
        if (action != "export")
        {
            await vm.ApplySleepReviewAsync(action);
            return;
        }
        var dialog = new Microsoft.Win32.SaveFileDialog { Filter = "JSON|*.json", FileName = "sleep-review.json" };
        if (dialog.ShowDialog() != true) return;
        try
        {
            await System.IO.File.WriteAllTextAsync(dialog.FileName, System.Text.Json.JsonSerializer.Serialize(result));
        }
        catch (Exception ex) { vm.SleepStagingAnalysis.StatusText = $"保存失败 · {ex.Message}"; }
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
