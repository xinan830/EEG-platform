using System.Runtime.ExceptionServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Data;
using System.Windows.Input;
using BrainPlatform.Desktop.Shared.Controls.Analysis;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class AnalysisPanelCompositionTests
{
    [Theory]
    [InlineData(320)]
    [InlineData(620)]
    public void Shared_shell_retains_context_commands_and_large_chart_slot(double width) => OnSta(() =>
    {
        var context = new object();
        var chart = new Border();
        var parameter = new TextBlock { Text = "原始通道", Height = 50 };
        var close = new TestCommand();
        var shell = new AnalysisPanelShell
        {
            DataContext = context, Title = "RBP 分析", Parameters = parameter, Content = chart,
            CloseCommand = close,
            StatusText = "参数已改变，等待自动分析。",
        };
        LoadStyles(shell);
        Arrange(shell, width, 640);

        Assert.Same(context, chart.DataContext);
        Assert.Same(context, parameter.DataContext);
        var applyButton = Assert.IsType<Button>(shell.Template.FindName("PART_ApplyButton", shell));
        Assert.Equal(Visibility.Collapsed, applyButton.Visibility);
        Assert.True(chart.ActualHeight > 420, $"Chart height: {chart.ActualHeight}");
        Assert.True(chart.ActualWidth >= width - 28);
        var toggles = 0;
        shell.DockToggleRequested += (_, _) => toggles++;
        var dock = Assert.IsType<Button>(shell.Template.FindName("PART_DockButton", shell));
        dock.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Assert.Equal(1, toggles);
        shell.Template = shell.Template;
        shell.ApplyTemplate();
        dock.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Assert.Equal(2, toggles);
    });

    [Fact]
    public void Dock_host_collapses_and_restores_split_without_replacing_panel_or_context() => OnSta(() =>
    {
        var context = new object();
        var panel = new Border();
        var waveform = new Border();
        var host = new AnalysisDockHost { DataContext = context, Waveform = waveform, Panel = panel, IsPanelOpen = true };
        Arrange(host, 1000, 600);
        var initialWidth = panel.ActualWidth;
        Assert.InRange(initialWidth, 490, 500);
        Assert.Same(context, panel.DataContext);
        host.IsPanelOpen = false;
        Arrange(host, 1000, 600);
        Assert.Equal(Visibility.Collapsed, panel.Visibility);
        Assert.Equal(1000, waveform.ActualWidth);
        host.IsPanelOpen = true;
        Arrange(host, 1000, 600);
        Assert.Equal(initialWidth, panel.ActualWidth);
        Assert.Same(panel, host.Panel);
        Assert.Same(context, panel.DataContext);
    });

    [Fact]
    public void Dock_host_places_panel_below_waveform_and_restores_both_split_directions() => OnSta(() =>
    {
        var panel = new Border();
        var waveform = new Border();
        var host = new AnalysisDockHost
        {
            Waveform = waveform,
            Panel = panel,
            IsPanelBelowWaveform = true,
            IsPanelOpen = true,
        };

        Arrange(host, 800, 700);
        Assert.Equal(800, waveform.ActualWidth);
        Assert.Equal(800, panel.ActualWidth);
        Assert.InRange(waveform.ActualHeight, 340, 350);
        Assert.InRange(panel.ActualHeight, 340, 350);

        host.IsPanelBelowWaveform = false;
        Arrange(host, 800, 700);
        Assert.InRange(waveform.ActualWidth, 390, 400);
        Assert.InRange(panel.ActualWidth, 390, 400);

        host.IsPanelBelowWaveform = true;
        Arrange(host, 800, 700);
        Assert.InRange(waveform.ActualHeight, 340, 350);
        Assert.InRange(panel.ActualHeight, 340, 350);
    });

    [Fact]
    public void Floating_panel_returns_to_same_host_and_preserves_open_binding() => OnSta(() =>
    {
        var state = new OpenState();
        var panel = new Border();
        var host = new AnalysisDockHost { DataContext = state, Waveform = new Border(), Panel = panel };
        host.SetBinding(AnalysisDockHost.IsPanelOpenProperty, new Binding(nameof(OpenState.IsOpen)));
        Arrange(host, 1000, 600);
        try
        {
            host.ToggleDock();
            Assert.True(host.IsFloating);
            Assert.Same(panel, host.Panel);
            Assert.Same(state, panel.DataContext);
            host.ToggleDock();
            Assert.False(host.IsFloating);
            Assert.Same(state, panel.DataContext);
            Assert.NotNull(BindingOperations.GetBinding(host, AnalysisDockHost.IsPanelOpenProperty));
            host.ToggleDock();
            host.IsPanelOpen = false;
            Assert.False(host.IsFloating);
            Assert.Equal(Visibility.Collapsed, panel.Visibility);
        }
        finally { if (host.IsFloating) host.ToggleDock(); }
    });

    [Fact]
    public void Shared_shell_loading_state_replaces_body_with_blank_loading_surface() => OnSta(() =>
    {
        var body = new Border();
        var shell = new AnalysisPanelShell
        {
            Title = "脑电微状态",
            Content = body,
            StatusText = "正在计算脑电微状态…",
            IsCursorResultExpired = true,
            ExpiredBannerText = "结果已过期",
            IsLoading = false,
            LoadingText = string.Empty,
        };
        LoadStyles(shell);
        Arrange(shell, 620, 480);

        var bodyHost = Assert.IsType<ContentPresenter>(shell.Template.FindName("PART_BodyContent", shell));
        var loadingSurface = Assert.IsType<Border>(shell.Template.FindName("PART_LoadingSurface", shell));
        var loadingText = Assert.IsType<TextBlock>(shell.Template.FindName("PART_LoadingText", shell));
        var statusRow = Assert.IsType<Grid>(shell.Template.FindName("PART_StatusRow", shell));
        var expiredBanner = Assert.IsType<Border>(shell.Template.FindName("PART_ExpiredBanner", shell));

        Assert.Equal(Visibility.Visible, bodyHost.Visibility);
        Assert.Equal(Visibility.Collapsed, loadingSurface.Visibility);
        Assert.Equal(Visibility.Visible, statusRow.Visibility);
        Assert.Equal(Visibility.Visible, expiredBanner.Visibility);

        shell.IsLoading = true;
        Arrange(shell, 620, 480);

        Assert.Equal(Visibility.Hidden, bodyHost.Visibility);
        Assert.Equal(Visibility.Visible, loadingSurface.Visibility);
        Assert.Equal(Visibility.Collapsed, statusRow.Visibility);
        Assert.Equal(Visibility.Collapsed, expiredBanner.Visibility);
        Assert.Equal(Visibility.Collapsed, loadingText.Visibility);

        shell.LoadingText = "正在计算脑电微状态…";
        Arrange(shell, 620, 480);
        Assert.Equal(Visibility.Visible, loadingText.Visibility);

        shell.IsLoading = false;
        Arrange(shell, 620, 480);

        Assert.Equal(Visibility.Visible, bodyHost.Visibility);
        Assert.Equal(Visibility.Collapsed, loadingSurface.Visibility);
        Assert.Equal(Visibility.Visible, statusRow.Visibility);
        Assert.Equal(Visibility.Visible, expiredBanner.Visibility);
    });

    private static void LoadStyles(FrameworkElement element)
    {
        foreach (var name in new[] { "ControlStyles", "WorkspaceStyles", "AnalysisStyles" })
            element.Resources.MergedDictionaries.Add(new ResourceDictionary
            {
                Source = new Uri($"/BrainPlatform.Desktop;component/Shared/Styles/{name}.xaml", UriKind.RelativeOrAbsolute),
            });
    }

    private static void Arrange(FrameworkElement element, double width, double height)
    {
        element.Measure(new Size(width, height));
        element.Arrange(new Rect(0, 0, width, height));
        element.UpdateLayout();
    }

    private static void OnSta(Action action)
    {
        Exception? failure = null;
        var thread = new Thread(() => { try { action(); } catch (Exception exception) { failure = exception; } });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        if (failure is not null) ExceptionDispatchInfo.Capture(failure).Throw();
    }

    private sealed class OpenState { public bool IsOpen => true; }
    private sealed class TestCommand : ICommand
    {
        public event EventHandler? CanExecuteChanged { add { } remove { } }
        public bool CanExecute(object? parameter) => true;
        public void Execute(object? parameter) { }
    }
}
