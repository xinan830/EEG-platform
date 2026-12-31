using System.ComponentModel;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Effects;
using System.Windows.Shapes;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using BrainPlatform.Desktop.Modules.Review.Waveform;

namespace BrainPlatform.Desktop.Modules.Review.Views;

internal sealed class ReviewWaveformOverviewWindow : Window
{
    private const double MinZoom = 1.0;
    private const double MaxZoom = 16.0;
    private const double ZoomStep = 1.5;

    public ReviewWaveformOverviewWindow(RecordingReviewViewModel model, RecordingReviewFrame referenceFrame)
    {
        Title = string.IsNullOrWhiteSpace(model.RecordingName)
            ? $"全段预览 · {referenceFrame.SamplingRateHz} Hz"
            : $"全段预览 · {model.RecordingName}";
        Width = 1120;
        Height = 740;
        MinWidth = 640;
        MinHeight = 400;
        ShowInTaskbar = false;
        Background = Brushes.White;

        var root = new DockPanel();
        var header = new Border
        {
            Background = new SolidColorBrush(Color.FromRgb(0xF8, 0xFA, 0xFC)),
            BorderBrush = new SolidColorBrush(Color.FromRgb(0xE2, 0xE8, 0xF0)),
            BorderThickness = new Thickness(0, 0, 0, 1),
            Padding = new Thickness(16, 10, 16, 10),
        };
        var headerGrid = new Grid();
        headerGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        headerGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

        var leftHeader = new StackPanel();
        var titleRow = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(0, 0, 0, 3) };
        titleRow.Children.Add(new TextBlock
        {
            Text = "全段预览",
            FontSize = 14.5,
            FontWeight = FontWeights.SemiBold,
            Foreground = new SolidColorBrush(Color.FromRgb(0x0F, 0x17, 0x2A)),
            VerticalAlignment = VerticalAlignment.Center,
            Margin = new Thickness(0, 0, 8, 0),
        });
        titleRow.Children.Add(CreateChip($"{referenceFrame.SamplingRateHz} Hz"));
        if (model.DurationSeconds > 0)
            titleRow.Children.Add(CreateChip($"总时长 {model.TimeDisplay.FormatPoint(model.DurationSeconds)}"));
        titleRow.Children.Add(CreateChip($"{referenceFrame.OutputChannelNames.Count} 通道"));
        leftHeader.Children.Add(titleRow);

        var status = new TextBlock
        {
            Text = referenceFrame.HasTemporaryMontage ? "请退出临时波形导联后查看全段预览。" : "正在读取全段波形…",
            FontSize = 11.5,
            Foreground = new SolidColorBrush(Color.FromRgb(0x64, 0x74, 0x8B)),
            TextWrapping = TextWrapping.Wrap,
        };
        leftHeader.Children.Add(status);
        Grid.SetColumn(leftHeader, 0);
        headerGrid.Children.Add(leftHeader);

        var rightControls = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        var zoomOutBtn = CreateCompactButton("−", "缩小时间轴");
        var zoomLabelBtn = CreateCompactButton("1.0×", "点击重置为全段 1.0×", minWidth: 46);
        var zoomInBtn = CreateCompactButton("+", "放大时间轴（也可 Ctrl + 滚轮）");
        var rowShrinkBtn = CreateCompactButton("行−", "缩小通道行高", minWidth: 34);
        var rowGrowBtn = CreateCompactButton("行+", "增大通道行高", minWidth: 34);
        rightControls.Children.Add(CreateControlGroup(zoomOutBtn, zoomLabelBtn, zoomInBtn));
        rightControls.Children.Add(CreateControlGroup(rowShrinkBtn, rowGrowBtn));

        var keepOpenCheck = new CheckBox
        {
            Content = "跳转后保持打开",
            IsChecked = false,
            VerticalAlignment = VerticalAlignment.Center,
            FontSize = 12,
            Foreground = new SolidColorBrush(Color.FromRgb(0x33, 0x41, 0x55)),
            Margin = new Thickness(10, 0, 0, 0),
            Cursor = Cursors.Hand,
        };
        if (System.Windows.Application.Current?.TryFindResource("ModernCheckBoxStyle") is Style checkStyle)
            keepOpenCheck.Style = checkStyle;
        rightControls.Children.Add(keepOpenCheck);
        Grid.SetColumn(rightControls, 1);
        headerGrid.Children.Add(rightControls);
        header.Child = headerGrid;
        DockPanel.SetDock(header, Dock.Top);
        root.Children.Add(header);

        var contentHost = new Grid { Background = Brushes.White };
        root.Children.Add(contentHost);
        Content = root;

        zoomOutBtn.IsEnabled = zoomLabelBtn.IsEnabled = zoomInBtn.IsEnabled = false;
        rowShrinkBtn.IsEnabled = rowGrowBtn.IsEnabled = false;
        if (referenceFrame.HasTemporaryMontage) return;

        var (loadingOverlay, loadingBarFill, loadingTrack, loadingPercent, loadingText) = CreateLoadingCard(
            string.IsNullOrWhiteSpace(model.RecordingName) ? "当前记录" : model.RecordingName,
            $"{referenceFrame.SamplingRateHz} Hz  ·  {referenceFrame.OutputChannelNames.Count} 通道");
        contentHost.Children.Add(loadingOverlay);

        void UpdateLoadingProgress(double value)
        {
            var clamped = Math.Clamp(value, 0, 1);
            var trackWidth = loadingTrack.ActualWidth > 0 ? loadingTrack.ActualWidth : 324;
            loadingBarFill.Width = Math.Max(trackWidth * 0.06, trackWidth * clamped);
            loadingPercent.Text = $"{clamped:P0}";
            loadingText.Text = clamped >= 0.99 ? "正在渲染全段底图…" : "正在读取并生成多通道概览…";
            status.Text = $"正在准备全段预览  {clamped:P0}";
        }

        ReviewWaveformOverviewRuler? ruler = null;
        ReviewWaveformOverviewPlot? plot = null;
        ScrollBar? horizontalBar = null;
        double fullStart = 0, fullEnd = 1, viewStart = 0, zoomFactor = 1, rowHeight = 30;
        var updatingBar = false;

        void SyncNavigation()
        {
            var start = model.ViewportStartSeconds;
            var end = start + model.VisibleDurationSeconds;
            var pos = model.PositionSeconds;
            ruler?.UpdateNavigationState(start, end, pos);
            plot?.UpdateNavigationState(start, end, pos);
        }

        void ApplyView(double nextZoom, double anchorSeconds)
        {
            var fullDuration = fullEnd - fullStart;
            if (fullDuration <= 0 || plot is null || ruler is null || horizontalBar is null) return;
            nextZoom = Math.Clamp(nextZoom, MinZoom, MaxZoom);
            var oldDuration = fullDuration / zoomFactor;
            var newDuration = fullDuration / nextZoom;
            var anchorFraction = oldDuration > 0 ? Math.Clamp((anchorSeconds - viewStart) / oldDuration, 0, 1) : 0.5;
            zoomFactor = nextZoom;
            viewStart = Math.Clamp(anchorSeconds - anchorFraction * newDuration, fullStart, Math.Max(fullStart, fullEnd - newDuration));
            var viewEnd = Math.Min(fullEnd, viewStart + newDuration);

            zoomLabelBtn.Content = $"{zoomFactor:0.0}×";
            zoomOutBtn.IsEnabled = zoomFactor > MinZoom + 0.01;
            zoomInBtn.IsEnabled = zoomFactor < MaxZoom - 0.01;
            ruler.UpdateViewRange(viewStart, viewEnd);
            plot.SetViewRange(viewStart, viewEnd);

            updatingBar = true;
            horizontalBar.Minimum = fullStart;
            horizontalBar.Maximum = Math.Max(fullStart, fullEnd - newDuration);
            horizontalBar.ViewportSize = newDuration;
            horizontalBar.SmallChange = newDuration * 0.1;
            horizontalBar.LargeChange = newDuration * 0.5;
            horizontalBar.Value = viewStart;
            horizontalBar.Visibility = zoomFactor > 1.001 ? Visibility.Visible : Visibility.Collapsed;
            updatingBar = false;
        }

        void PanBy(double deltaSeconds)
        {
            var viewDuration = (fullEnd - fullStart) / zoomFactor;
            var next = Math.Clamp(viewStart + deltaSeconds, fullStart, Math.Max(fullStart, fullEnd - viewDuration));
            viewStart = next;
            ApplyView(zoomFactor, viewStart + viewDuration / 2);
        }

        zoomOutBtn.Click += (_, _) => ApplyView(zoomFactor / ZoomStep, viewStart + (fullEnd - fullStart) / zoomFactor / 2);
        zoomInBtn.Click += (_, _) => ApplyView(zoomFactor * ZoomStep, viewStart + (fullEnd - fullStart) / zoomFactor / 2);
        zoomLabelBtn.Click += (_, _) => ApplyView(1.0, fullStart);
        rowShrinkBtn.Click += (_, _) =>
        {
            rowHeight = Math.Max(24, rowHeight - 6);
            plot?.SetRowHeight(rowHeight);
            rowShrinkBtn.IsEnabled = rowHeight > 24;
            rowGrowBtn.IsEnabled = rowHeight < 64;
        };
        rowGrowBtn.Click += (_, _) =>
        {
            rowHeight = Math.Min(64, rowHeight + 6);
            plot?.SetRowHeight(rowHeight);
            rowShrinkBtn.IsEnabled = rowHeight > 24;
            rowGrowBtn.IsEnabled = rowHeight < 64;
        };

        ContentRendered += Load;
        model.PropertyChanged += OnSourceChanged;
        Closed += (_, _) => model.PropertyChanged -= OnSourceChanged;

        void OnSourceChanged(object? sender, PropertyChangedEventArgs args)
        {
            if (args.PropertyName == nameof(RecordingReviewViewModel.CurrentFrame) &&
                (model.CurrentFrame?.DisplaySourceIdentity != referenceFrame.DisplaySourceIdentity ||
                 model.CurrentFrame?.SourceRevision != referenceFrame.SourceRevision ||
                 model.CurrentFrame?.SamplingRateHz != referenceFrame.SamplingRateHz))
            {
                Close();
                return;
            }
            if (args.PropertyName is nameof(RecordingReviewViewModel.PositionSeconds)
                or nameof(RecordingReviewViewModel.ViewportStartSeconds)
                or nameof(RecordingReviewViewModel.VisibleDurationSeconds))
                SyncNavigation();
        }

        async void Load(object? sender, EventArgs args)
        {
            ContentRendered -= Load;
            using var load = new CancellationTokenSource();
            void Cancel(object? _, EventArgs __) => load.Cancel();
            Closed += Cancel;
            var preparing = true;
            try
            {
                UpdateLoadingProgress(0);
                var progress = new Progress<double>(value =>
                {
                    if (preparing && !load.IsCancellationRequested) UpdateLoadingProgress(value);
                });
                var frame = await Task.Run(() => model.BuildWaveformOverviewAsync(referenceFrame, progress, load.Token), load.Token);
                preparing = false;
                contentHost.Children.Remove(loadingOverlay);
                if (load.IsCancellationRequested) return;
                if (frame is null)
                {
                    status.Text = "全段预览暂无可用数据。";
                    return;
                }

                fullStart = frame.WindowStartSeconds;
                fullEnd = frame.WindowEndSeconds;
                viewStart = fullStart;
                status.Text = "单击或拖动定位，松开跳转 · Ctrl+滚轮缩放时间 · Shift+滚轮平移";

                var host = new DockPanel();
                ruler = new ReviewWaveformOverviewRuler(fullStart, fullEnd, model.TimeDisplay.FormatPoint);
                DockPanel.SetDock(ruler, Dock.Top);
                host.Children.Add(ruler);

                horizontalBar = new ScrollBar
                {
                    Orientation = Orientation.Horizontal,
                    Visibility = Visibility.Collapsed,
                    Height = 14,
                };
                horizontalBar.ValueChanged += (_, e) =>
                {
                    if (updatingBar || plot is null || ruler is null) return;
                    var viewDuration = (fullEnd - fullStart) / zoomFactor;
                    viewStart = e.NewValue;
                    ruler.UpdateViewRange(viewStart, Math.Min(fullEnd, viewStart + viewDuration));
                    plot.SetViewRange(viewStart, Math.Min(fullEnd, viewStart + viewDuration));
                };
                DockPanel.SetDock(horizontalBar, Dock.Bottom);
                host.Children.Add(horizontalBar);

                plot = new ReviewWaveformOverviewPlot(frame,
                    referenceFrame.WaveformLabels ?? frame.OutputChannelNames, model.TimeDisplay.FormatPoint);
                plot.PlotBoundsChanged += (_, bounds) => ruler.UpdatePlotBounds(bounds.Left, bounds.Width);
                plot.HoverSecondsChanged += (_, seconds) => ruler.SetHoverSeconds(seconds);
                plot.ZoomRequested += (_, req) => ApplyView(req.Delta > 0 ? zoomFactor * ZoomStep : zoomFactor / ZoomStep, req.AnchorSeconds);
                plot.PanRequested += (_, delta) => PanBy((delta > 0 ? -1 : 1) * (fullEnd - fullStart) / zoomFactor * 0.2);
                plot.PositionCommitted += async (_, seconds) =>
                {
                    if (keepOpenCheck.IsChecked != true) Close();
                    try { await model.NavigateFromTrackClickAsync(seconds); }
                    catch (Exception exception)
                    {
                        DesktopLog.Error($"review_overview_navigation_failed recording_id={referenceFrame.RecordingSessionId:N}", exception);
                    }
                };
                host.Children.Add(new ScrollViewer
                {
                    Content = plot,
                    VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                    HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
                });
                contentHost.Children.Add(host);

                zoomLabelBtn.IsEnabled = zoomInBtn.IsEnabled = rowShrinkBtn.IsEnabled = rowGrowBtn.IsEnabled = true;
                ApplyView(1.0, fullStart);
                SyncNavigation();
            }
            catch (OperationCanceledException) when (load.IsCancellationRequested) { }
            catch (Exception exception)
            {
                contentHost.Children.Remove(loadingOverlay);
                DesktopLog.Error($"review_waveform_overview_failed recording_id={referenceFrame.RecordingSessionId:N}", exception);
                if (!load.IsCancellationRequested)
                    status.Text = "全段预览读取失败，请重新打开重试。";
            }
            finally
            {
                preparing = false;
                Closed -= Cancel;
            }
        }
    }

    private static (Border Overlay, Border Fill, Border Track, TextBlock Percent, TextBlock Subtitle) CreateLoadingCard(string name, string meta)
    {
        var fill = new Border
        {
            Background = new SolidColorBrush(Color.FromRgb(0x25, 0x63, 0xEB)),
            CornerRadius = new CornerRadius(4),
            HorizontalAlignment = HorizontalAlignment.Left,
            Width = 20,
        };
        var track = new Border
        {
            Height = 8,
            CornerRadius = new CornerRadius(4),
            Background = new SolidColorBrush(Color.FromRgb(0xE2, 0xE8, 0xF0)),
            Margin = new Thickness(0, 14, 0, 8),
            Child = fill,
        };
        var subtitle = new TextBlock { Text = "正在读取并生成多通道概览…", FontSize = 12, Foreground = new SolidColorBrush(Color.FromRgb(0x64, 0x74, 0x8B)) };
        var percent = new TextBlock { Text = "0%", FontSize = 12, FontWeight = FontWeights.SemiBold, FontFamily = new FontFamily("Consolas, Segoe UI"), Foreground = new SolidColorBrush(Color.FromRgb(0x1D, 0x4E, 0xD8)) };
        var row = new DockPanel();
        DockPanel.SetDock(percent, Dock.Right);
        row.Children.Add(percent);
        row.Children.Add(subtitle);

        var icon = new Border
        {
            Width = 42, Height = 42, CornerRadius = new CornerRadius(21),
            Background = new SolidColorBrush(Color.FromRgb(0xEF, 0xF6, 0xFF)),
            HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 0, 0, 12),
            Child = new Path
            {
                Data = Geometry.Parse("M 2,12 H 6 L 8.5,5 L 12,19 L 15,8 L 17.5,12 H 22"),
                Stroke = new SolidColorBrush(Color.FromRgb(0x25, 0x63, 0xEB)),
                StrokeThickness = 2, Width = 20, Height = 20, Stretch = Stretch.Uniform,
                StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round, StrokeLineJoin = PenLineJoin.Round,
                HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center,
            },
        };
        var panel = new StackPanel();
        panel.Children.Add(icon);
        panel.Children.Add(new TextBlock { Text = "正在准备全段预览", FontSize = 15, FontWeight = FontWeights.SemiBold, Foreground = new SolidColorBrush(Color.FromRgb(0x0F, 0x17, 0x2A)), HorizontalAlignment = HorizontalAlignment.Center });
        panel.Children.Add(new TextBlock { Text = $"{name}  ·  {meta}", FontSize = 11.5, Foreground = new SolidColorBrush(Color.FromRgb(0x64, 0x74, 0x8B)), HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 4, 0, 0), TextTrimming = TextTrimming.CharacterEllipsis });
        panel.Children.Add(track);
        panel.Children.Add(row);

        var card = new Border
        {
            Width = 380, CornerRadius = new CornerRadius(12), Background = Brushes.White,
            BorderBrush = new SolidColorBrush(Color.FromRgb(0xE2, 0xE8, 0xF0)), BorderThickness = new Thickness(1),
            Padding = new Thickness(28, 24, 28, 22), HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center,
            Effect = new DropShadowEffect { BlurRadius = 20, ShadowDepth = 4, Direction = 270, Opacity = 0.08, Color = Color.FromRgb(0x0F, 0x17, 0x2A) },
            Child = panel,
        };
        return (new Border { Background = new SolidColorBrush(Color.FromRgb(0xFA, 0xFC, 0xFF)), Child = card }, fill, track, percent, subtitle);
    }

    private static Border CreateControlGroup(params Button[] buttons)
    {
        var panel = new StackPanel { Orientation = Orientation.Horizontal };
        foreach (var btn in buttons) panel.Children.Add(btn);
        return new Border
        {
            Background = Brushes.White, BorderBrush = new SolidColorBrush(Color.FromRgb(0xCB, 0xD5, 0xE1)),
            BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(6), Margin = new Thickness(0, 0, 6, 0),
            Padding = new Thickness(1), Child = panel,
        };
    }

    private static Button CreateCompactButton(string content, string tooltip, double minWidth = 26) => new()
    {
        Content = content, ToolTip = tooltip, MinWidth = minWidth, Height = 24, Padding = new Thickness(6, 0, 6, 0),
        FontSize = 11.5, FontWeight = FontWeights.Medium, Background = Brushes.Transparent, BorderThickness = new Thickness(0),
        Foreground = new SolidColorBrush(Color.FromRgb(0x33, 0x41, 0x55)), Cursor = Cursors.Hand,
    };

    private static Border CreateChip(string text) => new()
    {
        Background = new SolidColorBrush(Color.FromRgb(0xEF, 0xF6, 0xFF)),
        BorderBrush = new SolidColorBrush(Color.FromRgb(0xBF, 0xDB, 0xFE)),
        BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(5),
        Padding = new Thickness(6, 1, 6, 1), Margin = new Thickness(0, 0, 6, 0), VerticalAlignment = VerticalAlignment.Center,
        Child = new TextBlock { Text = text, FontSize = 10.5, FontWeight = FontWeights.Medium, Foreground = new SolidColorBrush(Color.FromRgb(0x1D, 0x4E, 0xD8)) },
    };
}
