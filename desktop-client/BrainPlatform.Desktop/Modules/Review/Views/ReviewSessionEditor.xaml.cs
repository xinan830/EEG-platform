using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Views;

/// <summary>Edits a detached draft. Only Apply publishes to the recording.</summary>
public partial class ReviewSessionEditor : Window
{
    private readonly RecordingReviewViewModel review;
    private bool updating;
    private string[] Selected => Choices.Children.OfType<CheckBox>()
        .Where(c => c.IsChecked == true).Select(c => (string)c.Tag).ToArray();
    private sealed record BandChoice(string Id, string Label);
    private string? BandId => Band.SelectedIndex > 0 ? (string)Band.SelectedValue : null;

    internal ReviewSessionEditor(RecordingReviewViewModel vm, string? seed, double? first, double? last)
    {
        InitializeComponent();
        MaxHeight = Math.Max(MinHeight, SystemParameters.WorkArea.Height);
        MaxWidth = Math.Max(MinWidth, SystemParameters.WorkArea.Width);
        review = vm;
        if (vm.SelectedRecordingEvent is { } item)
        {
            EventRange.Visibility = Visibility.Visible;
            var time = ReviewEventTime.Format(item.StartSample / (double)vm.SamplingRateHz);
            EventRange.Content = item.DurationSamples > 0 ? $"使用选中事件区间 · {time}" : $"以选中事件为中心 · {time}";
        }
        var eventSource = seed == "source_localization" && first.HasValue && last.HasValue;
        var session = eventSource ? null : vm.Session;
        var source = !eventSource && session == null && seed != null && vm.HasAcceptedLinkSource(seed)
            ? vm.CaptureLinkSnapshot(seed) : null;
        var initial = session?.Window ?? source?.Window;
        var end = last ?? initial?.EndSeconds ?? Math.Min(vm.DurationSeconds, Math.Max(30, vm.PositionSeconds));
        var start = first ?? initial?.StartSeconds ?? Math.Max(0, end - 30);
        Start.Text = start.ToString();
        Stop.Text = end.ToString();
        Span.Text = (end - start).ToString("0.######");
        if (session?.Follow == true) Follow.IsChecked = true;
        else FixedMode.IsChecked = true;
        Band.DisplayMemberPath = nameof(BandChoice.Label);
        Band.SelectedValuePath = nameof(BandChoice.Id);
        Band.ItemsSource = new BandChoice[] { new("", "各自设置"), new("delta", "Delta"),
            new("theta", "Theta"), new("alpha", "Alpha"), new("beta", "Beta"), new("gamma", "Gamma") };
        Band.SelectedValue = session?.Band ?? source?.Band?.BandId ?? "";
        if (Band.SelectedIndex < 0) Band.SelectedIndex = 0;
        foreach (var id in ReviewLinkCapabilities.AllTargetPanelIds)
        {
            var box = new CheckBox { Content = vm.BuildTargetRuntimeInfo(id).DisplayName, Tag = id,
                Style = (Style)FindResource("Algorithm"),
                IsChecked = session?.Members.Contains(id) == true || id == seed };
            Choices.Children.Add(box);
            box.Click += (_, _) => UpdatePreview();
        }
        Start.TextChanged += RangeChanged;
        Stop.TextChanged += RangeChanged;
        Span.TextChanged += RangeChanged;
        Band.SelectionChanged += (_, _) => UpdatePreview();
        Follow.Checked += (_, _) => UpdatePreview();
        FixedMode.Checked += (_, _) => UpdatePreview();
        UpdatePreview();
    }

    private void AlgorithmLayoutChanged(object sender, SizeChangedEventArgs e)
    {
        var wide = e.NewSize.Width >= 540;
        Choices.Columns = wide ? 3 : 2;
        ModeHint.Visibility = RangeSummary.Visibility = wide ? Visibility.Visible : Visibility.Collapsed;
    }

    private void BandLayoutChanged(object sender, SizeChangedEventArgs e) =>
        ((UniformGrid)sender).Columns = e.NewSize.Width >= 440 ? 6 : 3;

    private void SelectEverything(object sender, RoutedEventArgs e) => SetSelection(true);
    private void ClearSelection(object sender, RoutedEventArgs e) => SetSelection(false);

    private void SetSelection(bool value)
    {
        foreach (var box in Choices.Children.OfType<CheckBox>()) box.IsChecked = value;
        UpdatePreview();
    }

    private void ToggleDetails(object sender, RoutedEventArgs e)
    {
        var open = DetailPanel.Visibility != Visibility.Visible;
        ShowDetails(open);
        if (open) Dispatcher.InvokeAsync(() => DetailPanel.BringIntoView(),
            System.Windows.Threading.DispatcherPriority.Loaded);
    }

    private void ShowDetails(bool open)
    {
        DetailPanel.Visibility = open ? Visibility.Visible : Visibility.Collapsed;
        Details.Content = open ? "收起明细" : "执行明细";
    }

    private void UseEvent(object sender, RoutedEventArgs e)
    {
        if (review.SelectedRecordingEvent is not { } item) return;
        double.TryParse(Span.Text, out var span);
        try
        {
            var window = ReviewWindowResolver.FromEvent(item.StartSample, item.DurationSamples, span,
                review.DurationSeconds, review.SamplingRateHz);
            updating = true;
            Start.Text = window.StartSeconds.ToString();
            Stop.Text = window.EndSeconds.ToString();
            Span.Text = window.DurationSeconds.ToString("0.######");
            FixedMode.IsChecked = true;
            UpdatePreview();
        }
        catch (ArgumentException error) { Error.Text = error.Message; }
        finally { updating = false; }
    }

    private void RangeChanged(object sender, TextChangedEventArgs e)
    {
        if (updating) return;
        updating = true;
        try
        {
            if (double.TryParse(Stop.Text, out var end))
            {
                if (sender == Span && double.TryParse(Span.Text, out var span))
                {
                    Start.Text = Math.Max(0, end - span).ToString();
                    Stop.Text = Math.Max(end, span).ToString();
                }
                else if (sender != Span && double.TryParse(Start.Text, out var start))
                    Span.Text = (end - start).ToString("0.######");
            }
        }
        finally { updating = false; }
        UpdatePreview();
    }

    private void UpdatePreview()
    {
        Confirm.IsEnabled = false;
        var selected = Selected;
        Count.Text = $"已选 {selected.Length} / {Choices.Children.Count}";
        Clear.IsEnabled = selected.Length > 0;
        SelectAll.IsEnabled = selected.Length < Choices.Children.Count;
        Details.Visibility = Visibility.Collapsed;
        ModeHint.Text = Follow.IsChecked == true ? "以游标为终点向前回看" : "移动游标时保持区间不变";
        Preview.Text = Error.Text = Status.Text = RangeSummary.Text = Inputs.Text = "";
        try
        {
            if (!double.TryParse(Span.Text, out var span) || !double.IsFinite(span) || span <= 0 ||
                !double.TryParse(Start.Text, out var start) || !double.TryParse(Stop.Text, out var stop))
                throw new ArgumentException("请填写有效的起点、终点和时长。");
            var snap = review.SessionSnapshot(start, stop, BandId);
            Inputs.Text = $"参考 {snap.SelectedReference}   ·   {snap.EffectiveChannels.Count} 个候选通道   ·   沿用录音预处理设置";
            if (selected.Length == 0)
            {
                ShowDetails(false);
                Status.Text = "请选择参与联动的算法";
                return;
            }
            var plans = review.SessionPreview(snap, selected);
            var ready = plans.Count(p => p.CanApply && p.EffectiveWindow != null);
            var blocked = plans.Length - ready;
            Details.Visibility = Visibility.Visible;
            Preview.Text = string.Join("\n", plans.OrderBy(p => p.CanApply).Select(p =>
                p.TargetDisplayName + " · " + (p.BlockingReason ?? p.SummaryLine)));
            Confirm.IsEnabled = ready > 0;
            Status.Text = $"{ready} 项可执行";
            RangeSummary.Text = $" ·   {snap.Window.StartSeconds:0.######}–{snap.Window.EndSeconds:0.######} 秒";
            if (blocked > 0) Error.Text = $"{blocked} 项无法执行，请查看执行明细。";
        }
        catch (Exception ex) { ShowDetails(false); Error.Text = ex.Message; }
    }

    private void Apply(object sender, RoutedEventArgs e)
    {
        UpdatePreview();
        if (!Confirm.IsEnabled) return;
        var task = review.ApplySessionAsync(double.Parse(Start.Text), double.Parse(Stop.Text),
            Follow.IsChecked == true, Selected, BandId);
        if (task.IsFaulted) { Error.Text = task.Exception!.GetBaseException().Message; return; }
        DialogResult = true;
        Observe(task);
    }

    private static async void Observe(Task task)
    {
        try { await task; }
        catch (OperationCanceledException) { }
        catch (Exception error) { MessageBox.Show(error.Message, "联动分析"); }
    }
}
