using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Data;
using System.Windows.Input;
using System.Windows.Interop;
using BrainPlatform.Desktop.Shared.Behaviors;
using BrainPlatform.Desktop.Shared.Controls.Toolbar;

namespace BrainPlatform.Desktop.Modules.Acquisition.Views;

/// <summary>
/// Hosts one immersive acquisition or review surface. A close is never just a UI
/// close: it is confirmed first, then its owner performs the session cleanup.
/// </summary>
public partial class EegSessionWindow : Window
{
    private readonly Window ownerWindow;
    private readonly SessionCloseRequest closeRequest;
    private readonly Func<Task> stopSessionAsync;
    private readonly Action? closed;
    private readonly Func<bool>? isApplicationShuttingDown;
    private bool closeApproved;
    private bool closeInProgress;

    public EegSessionWindow(
        Window owner,
        string title,
        UIElement content,
        SessionCloseRequest closeRequest,
        Func<Task> stopSessionAsync,
        Action? closed = null,
        Func<bool>? isApplicationShuttingDown = null)
    {
        ArgumentNullException.ThrowIfNull(owner);
        ArgumentNullException.ThrowIfNull(content);
        ArgumentNullException.ThrowIfNull(closeRequest);
        ArgumentNullException.ThrowIfNull(stopSessionAsync);

        ownerWindow = owner;
        this.closeRequest = closeRequest;
        this.stopSessionAsync = stopSessionAsync;
        this.closed = closed;
        this.isApplicationShuttingDown = isApplicationShuttingDown;
        InitializeComponent();
        Owner = owner;
        Title = title;
        // Keep the session content's own DataContext for waveform/review
        // bindings. The window overlay uses the shared owner workspace state.
        DataContext = owner.DataContext ?? (content as FrameworkElement)?.DataContext;
        SessionContentHost.Content = content;
        if (content is FrameworkElement page)
        {
            AttachPagePresentation(page);
            page.Loaded += (_, _) => AttachPagePresentation(page);
        }
        Closed += OnSessionClosed;
    }

    internal void AttachPagePresentation(FrameworkElement page)
    {
        if (EegSessionPresentation.GetToolbarController(page) is { } controller)
        {
            CaptionMenuHost.Content = controller.BuildCaptionMenu(() =>
            {
                var dialog = new ToolbarCustomizationDialog(controller) { Owner = this };
                dialog.ShowDialog();
            });
            CaptionSearchBox.Controller = controller;
            CaptionSearchBox.Visibility = Visibility.Visible;
            CaptionSearchColumn.Width = new GridLength(1, GridUnitType.Star);
            CaptionSearchColumn.MaxWidth = 222;
            UpdateResponsiveCaptionLayout();
            return;
        }

        CaptionSearchColumn.Width = GridLength.Auto;
        CaptionSearchColumn.MaxWidth = double.PositiveInfinity;
        if (EegSessionPresentation.GetMenu(page) is { } menu)
        {
            // The caption inherits the owner workspace, but menu commands belong to the page.
            if (menu.Parent is Panel panel) panel.Children.Remove(menu);
            else if (menu.Parent is ContentControl contentControl) contentControl.Content = null;
            else if (menu.Parent is ItemsControl itemsControl) itemsControl.Items.Remove(menu);
            menu.Visibility = Visibility.Visible;
            menu.SetBinding(FrameworkElement.DataContextProperty,
                new Binding(nameof(FrameworkElement.DataContext)) { Source = page });
            CaptionMenuHost.Content = menu;
        }
        UpdateResponsiveCaptionLayout();
    }

    private void OnWindowLoaded(object sender, RoutedEventArgs e) => UpdateResponsiveCaptionLayout();
    private void OnWindowSizeChanged(object sender, SizeChangedEventArgs e) => UpdateResponsiveCaptionLayout(e.NewSize.Width);

    internal void UpdateResponsiveCaptionLayout(double? overrideWidth = null)
    {
        var width = overrideWidth ?? (ActualWidth > 0 ? ActualWidth : Width);
        TemplateBadgeText.Visibility = width >= 1340 ? Visibility.Visible : Visibility.Collapsed;
        TitleBreadcrumbPanel.Visibility = width >= 1140 ? Visibility.Visible : Visibility.Collapsed;
    }

    private void OnWindowPreviewKeyDown(object sender, KeyEventArgs e)
    {
        if (e.Key == Key.K && Keyboard.Modifiers == ModifierKeys.Control && CaptionSearchBox.Visibility == Visibility.Visible)
        {
            CaptionSearchBox.FocusSearch();
            e.Handled = true;
        }
    }

    protected override void OnSourceInitialized(EventArgs e)
    {
        base.OnSourceInitialized(e);
        const int windowCornerPreference = 33;
        var roundCorners = 2;
        // DWM clips the whole HWND and handles maximized corners; older Windows ignores this preference.
        _ = DwmSetWindowAttribute(new WindowInteropHelper(this).Handle,
            windowCornerPreference, ref roundCorners, sizeof(int));
    }

    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr window, int attribute, ref int value, int size);

    private void OnMinimizeClick(object sender, RoutedEventArgs e) => SystemCommands.MinimizeWindow(this);
    private void OnMaximizeClick(object sender, RoutedEventArgs e)
    {
        if (WindowState == WindowState.Maximized) SystemCommands.RestoreWindow(this);
        else SystemCommands.MaximizeWindow(this);
    }
    private void OnCaptionCloseClick(object sender, RoutedEventArgs e) => Close();

    /// <summary>For an explicit in-page completion after the runtime has already stopped.</summary>
    public void CloseCompletedSession()
    {
        closeApproved = true;
        Close();
    }

    private void OnClosing(object? sender, CancelEventArgs e)
    {
        if (closeApproved)
        {
            return;
        }

        e.Cancel = true;
        if (closeInProgress)
        {
            return;
        }

        // Closing is still on WPF's teardown stack here. Even after cancelling it,
        // ShowDialog/Close are illegal until this event has returned to Dispatcher.
        closeInProgress = true;
        Dispatcher.BeginInvoke(() => _ = ConfirmStopAndCloseAsync());
    }

    private async Task ConfirmStopAndCloseAsync()
    {
        if (!SessionCloseConfirmationDialog.Confirm(this, closeRequest))
        {
            closeInProgress = false;
            return;
        }

        IsEnabled = false;
        try
        {
            await stopSessionAsync();
            closeApproved = true;
            Close();
        }
        catch (Exception exception)
        {
            if (DataContext is DesktopWorkspaceViewModel workspace)
            {
                workspace.Notifications.PublishError($"无法关闭会话：{exception.Message}");
            }
            else
            {
                // This path is only a construction-time fallback, when the shared
                // notification state is unavailable.
                MessageBox.Show(this, exception.Message, "无法关闭会话", MessageBoxButton.OK, MessageBoxImage.Error);
            }
            IsEnabled = true;
            closeInProgress = false;
        }
    }

    private void OnSessionClosed(object? sender, EventArgs e)
    {
        closed?.Invoke();

        if (isApplicationShuttingDown?.Invoke() == true)
        {
            return;
        }

        // The session window is owned by the main platform window. Restore the
        // owner explicitly so closing a maximized session cannot leave the
        // platform minimized or hidden behind other windows.
        if (!ownerWindow.Dispatcher.HasShutdownStarted && !ownerWindow.Dispatcher.HasShutdownFinished)
        {
            ownerWindow.Dispatcher.BeginInvoke(() =>
            {
                if (ownerWindow.IsLoaded)
                {
                    if (ownerWindow.WindowState == WindowState.Minimized)
                    {
                        ownerWindow.WindowState = WindowState.Normal;
                    }

                    if (ownerWindow.Visibility != Visibility.Visible)
                    {
                        ownerWindow.Show();
                    }

                    ownerWindow.Activate();
                }
            });
        }
    }
}
