using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Shapes;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using BrainPlatform.Desktop.Shared.Waveform;

namespace BrainPlatform.Desktop.Modules.Review.Waveform;

public sealed partial class RecordingReviewSciChartCanvas
{
    private ReviewLinkedWindowLayer linkedWindowLayer = null!;
    private ReviewLinkedWindowLayer candidateLayer = null!;
    private ReviewArtifactSegmentLayer artifactSegments = null!;
    private ReviewPreprocessingOverlayLayer preprocessingOverlay = null!;

    private void InitializePreprocessingLayers()
    {
        linkedWindowLayer = new ReviewLinkedWindowLayer(surface, chartHost);
        artifactSegments = new ReviewArtifactSegmentLayer(surface, chartHost);
        preprocessingOverlay = new ReviewPreprocessingOverlayLayer(surface);
        chartHost.Children.Add(linkedWindowLayer.Canvas);
        candidateLayer = new ReviewLinkedWindowLayer(surface, chartHost, candidate: true);
        chartHost.Children.Add(candidateLayer.Canvas);
        chartHost.Children.Add(artifactSegments.Canvas);
    }

    private void SubscribePreprocessing(RecordingReviewViewModel? viewModel)
    {
        if (viewModel is not null)
        {
            viewModel.Preprocessing.VisualStateChanged += OnPreprocessingVisualStateChanged;
            viewModel.SpikeNet2Analysis.PropertyChanged += OnCandidateChanged;
            UpdateCandidateBand();
            viewModel.PropertyChanged += OnLinkedWindowViewModelPropertyChanged;
        }
    }

    private void UnsubscribePreprocessing(RecordingReviewViewModel? viewModel)
    {
        if (viewModel is not null)
        {
            viewModel.Preprocessing.VisualStateChanged -= OnPreprocessingVisualStateChanged;
            viewModel.SpikeNet2Analysis.PropertyChanged -= OnCandidateChanged;
            candidateLayer.Clear();
            viewModel.PropertyChanged -= OnLinkedWindowViewModelPropertyChanged;
        }
    }

    private void OnCandidateChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (e.PropertyName is not (nameof(SpikeNet2ReviewViewModel.SelectedCandidate)
            or nameof(SpikeNet2ReviewViewModel.SelectedWindowScoreRow)))
            return;
        if (Dispatcher.CheckAccess()) UpdateCandidateBand();
        else _ = Dispatcher.InvokeAsync(UpdateCandidateBand);
    }

    private void UpdateCandidateBand()
    {
        var spikeVm = (DataContext as RecordingReviewViewModel)?.SpikeNet2Analysis;
        if (spikeVm?.SelectedCandidate is { } item)
        {
            var (tone, label) = item.ReviewStatus switch
            {
                "confirmed" => (ReviewHighlightTone.CandidateConfirmed, $"[已确认] 癫痫样放电 ({item.PeakScore:F2})"),
                "excluded" => (ReviewHighlightTone.CandidateExcluded, $"[已排除] 候选事件 ({item.PeakScore:F2})"),
                _ => (ReviewHighlightTone.CandidatePending, $"[待复核] AI 候选 ({item.PeakScore:F2})"),
            };
            candidateLayer.Update(new(
                item.SpanStartSeconds,
                item.SpanEndSeconds,
                label,
                "候选窗口覆盖区间",
                false), tone);
            return;
        }
        if (spikeVm?.SelectedWindowScoreRow is { } win)
        {
            candidateLayer.Update(new(
                win.StartSeconds,
                win.EndSeconds,
                $"[AI 窗口] 模型评分 {win.ScoreText}",
                "逐窗评分覆盖区间",
                false), ReviewHighlightTone.CandidateWindow);
            return;
        }
        candidateLayer.Update(null);
    }

    private void OnLinkedWindowViewModelPropertyChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (e.PropertyName != nameof(RecordingReviewViewModel.ActiveLinkedWindowHighlight)) return;
        if (Dispatcher.CheckAccess())
        {
            linkedWindowLayer.Update((sender as RecordingReviewViewModel)?.ActiveLinkedWindowHighlight);
            return;
        }
        _ = Dispatcher.InvokeAsync(() => linkedWindowLayer.Update((sender as RecordingReviewViewModel)?.ActiveLinkedWindowHighlight));
    }

    private void OnPreprocessingVisualStateChanged(object? sender, EventArgs e)
    {
        if (Dispatcher.CheckAccess())
        {
            RefreshPreprocessingVisuals(DataContext as RecordingReviewViewModel);
            return;
        }
        _ = Dispatcher.InvokeAsync(() => RefreshPreprocessingVisuals(DataContext as RecordingReviewViewModel));
    }

    private static StackPanel CreateChannelLabelCell(string channelName, Color traceColor)
    {
        var panel = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            HorizontalAlignment = HorizontalAlignment.Center,
            VerticalAlignment = VerticalAlignment.Center,
            Margin = new Thickness(2, 0, 2, 0),
        };
        panel.Children.Add(new Ellipse
        {
            Width = 6,
            Height = 6,
            Fill = new SolidColorBrush(Color.FromRgb(220, 38, 38)),
            VerticalAlignment = VerticalAlignment.Center,
            Margin = new Thickness(0, 0, 4, 0),
            Visibility = Visibility.Collapsed,
        });
        panel.Children.Add(new TextBlock
        {
            Text = channelName,
            FontSize = 11.5,
            FontWeight = FontWeights.Medium,
            Foreground = new SolidColorBrush(traceColor),
            VerticalAlignment = VerticalAlignment.Center,
            TextAlignment = TextAlignment.Center,
            Margin = new Thickness(0),
        });
        return panel;
    }

    private void RefreshPreprocessingVisuals(RecordingReviewViewModel? viewModel)
    {
        linkedWindowLayer.Update(viewModel?.ActiveLinkedWindowHighlight);
        UpdateCandidateBand();
        artifactSegments.Rebuild(viewModel);
        var plotArea = WaveformPlotLayout.GetPlotArea(surface);
        viewModel?.Preprocessing.UpdatePlotWidth(plotArea.Width);
        preprocessingOverlay.ApplyVisuals(
            viewModel,
            activeLabels,
            renderedFrame?.OutputChannelColors,
            traceSeries.Select(item => item.LineSeries).ToArray(),
            labels,
            plotArea.Height,
            screenScale);
        RefreshSampleMarkers(renderedFrame, viewModel);
    }

    private void UpdateOverlayPositions()
    {
        linkedWindowLayer.UpdatePositions();
        candidateLayer.UpdatePositions();
        artifactSegments.UpdatePositions();
    }

    private void UpdatePreprocessingOnViewportChanged(RecordingReviewViewModel? viewModel)
    {
        UpdateOverlayPositions();
    }

    private void ClearPreprocessingVisuals()
    {
        linkedWindowLayer.Clear();
        candidateLayer.Clear();
        artifactSegments.Clear();
        preprocessingOverlay.Clear();
    }
}
