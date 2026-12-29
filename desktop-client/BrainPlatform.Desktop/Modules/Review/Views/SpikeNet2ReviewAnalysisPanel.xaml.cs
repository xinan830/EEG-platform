using System.Windows;
using System.Windows.Controls;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class SpikeNet2ReviewAnalysisPanel : UserControl
{
    public SpikeNet2ReviewAnalysisPanel()
    {
        InitializeComponent();
        ScoreChart.SeekRequested += OnScoreChartSeekRequested;
        ScoreChart.ViewportChanged += OnScoreChartViewportChanged;
    }

    private SpikeNet2ReviewViewModel? ResolveViewModel() =>
        (DataContext as ReviewAnalysisCardViewModel)?.SpikeNet2Analysis;

    private void OnScoreChartSeekRequested(double seconds) =>
        ResolveViewModel()?.SeekToTimeRequested?.Invoke(seconds);

    private void OnScoreChartViewportChanged(bool isZoomed, string rangeLabel)
    {
        ZoomStatusPanel.Visibility = isZoomed ? Visibility.Visible : Visibility.Collapsed;
        ZoomRangeText.Text = rangeLabel;
    }

    private void OnResetZoomClick(object sender, RoutedEventArgs e) =>
        ScoreChart.ResetZoom();


    private void OnSettingsButtonClick(object sender, RoutedEventArgs e)
    {
        var vm = ResolveViewModel();
        if (vm is null) return;
        var dialog = new SpikeNet2SettingsDialog(vm) { Owner = Window.GetWindow(this) };
        dialog.ShowDialog();
    }

    private void OnViewCandidateClick(object sender, RoutedEventArgs e)
    {
        if (ResolveViewModel() is { } vm && sender is FrameworkElement { DataContext: SpikeNet2CandidateEventDto item })
            vm.ViewCandidate(item);
    }

    private async void OnConfirmCandidateClick(object sender, RoutedEventArgs e)
    {
        if (ResolveViewModel() is { } vm && sender is FrameworkElement { DataContext: SpikeNet2CandidateEventDto item })
            await vm.ReviewCandidateAsync(item, "confirmed");
    }

    private async void OnExcludeCandidateClick(object sender, RoutedEventArgs e)
    {
        if (ResolveViewModel() is { } vm && sender is FrameworkElement { DataContext: SpikeNet2CandidateEventDto item })
            await vm.ReviewCandidateAsync(item, "excluded");
    }

    private async void OnResetCandidateClick(object sender, RoutedEventArgs e)
    {
        if (ResolveViewModel() is { } vm && sender is FrameworkElement { DataContext: SpikeNet2CandidateEventDto item })
            await vm.ReviewCandidateAsync(item, "pending");
    }

    private void OnRowMoreActionsClick(object sender, RoutedEventArgs e)
    {
        var vm = ResolveViewModel();
        if (vm is null || sender is not FrameworkElement { DataContext: SpikeNet2CandidateEventDto item } anchor) return;

        var menu = new ContextMenu();
        var markerItem = new MenuItem { Header = "写入波形标注" };
        markerItem.Click += async (_, _) => await vm.WriteMarkerForCandidateAsync(item);
        var noteItem = new MenuItem { Header = "编辑备注…" };
        noteItem.Click += async (_, _) => await EditNoteAsync(vm, item);
        var sourceItem = new MenuItem { Header = "联动 3D 源定位" };
        sourceItem.Click += (_, _) => vm.OpenSourceForCandidate(item);

        menu.Items.Add(markerItem);
        menu.Items.Add(noteItem);
        menu.Items.Add(new Separator());
        menu.Items.Add(sourceItem);
        menu.PlacementTarget = anchor;
        menu.IsOpen = true;
    }

    private async Task EditNoteAsync(SpikeNet2ReviewViewModel vm, SpikeNet2CandidateEventDto item)
    {
        var box = new TextBox { Text = item.Note ?? string.Empty, MinHeight = 28, Margin = new Thickness(0, 6, 0, 12), VerticalContentAlignment = VerticalAlignment.Center };
        var ok = new Button { Content = "保存", IsDefault = true, Width = 68, Height = 28, Margin = new Thickness(0, 0, 6, 0) };
        var cancel = new Button { Content = "取消", IsCancel = true, Width = 68, Height = 28 };
        var panel = new StackPanel { Margin = new Thickness(16) };
        panel.Children.Add(new TextBlock { Text = "事件备注", FontSize = 12.5, FontWeight = FontWeights.SemiBold });
        panel.Children.Add(box);
        var buttons = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
        buttons.Children.Add(ok);
        buttons.Children.Add(cancel);
        panel.Children.Add(buttons);

        var dialog = new Window
        {
            Title = "编辑备注",
            Width = 340,
            SizeToContent = SizeToContent.Height,
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
            ResizeMode = ResizeMode.NoResize,
            Owner = Window.GetWindow(this),
            Content = panel,
        };
        ok.Click += (_, _) => { dialog.DialogResult = true; dialog.Close(); };
        if (dialog.ShowDialog() == true)
            await vm.SaveNoteForCandidateAsync(item, box.Text);
    }
}
