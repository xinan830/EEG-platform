using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Media3D;

namespace BrainPlatform.Desktop.Shared.Controls.Toolbar;

public partial class SessionCommandSearchBox : UserControl
{
    private static readonly SolidColorBrush InactiveBgBrush = FreezeBrush(Color.FromRgb(0xF1, 0xF5, 0xF9));
    private static readonly SolidColorBrush InactiveBorderBrush = FreezeBrush(Color.FromRgb(0xE2, 0xE8, 0xF0));
    private static readonly SolidColorBrush ActiveBgBrush = Brushes.White;
    private static readonly SolidColorBrush ActiveBorderBrush = FreezeBrush(Color.FromRgb(0x3B, 0x82, 0xF6));

    public static readonly DependencyProperty ControllerProperty = DependencyProperty.Register(
        nameof(Controller), typeof(SessionToolbarController), typeof(SessionCommandSearchBox),
        new PropertyMetadata(null, OnControllerChanged));

    private Window? attachedWindow;
    private bool suppressTextChanged;

    public SessionCommandSearchBox()
    {
        InitializeComponent();
        Loaded += (_, _) => AttachHostWindow();
        Unloaded += (_, _) => DetachHostWindow();
    }

    public SessionToolbarController? Controller
    {
        get => (SessionToolbarController?)GetValue(ControllerProperty);
        set => SetValue(ControllerProperty, value);
    }

    public void FocusSearch()
    {
        QueryBox.Focus();
        QueryBox.SelectAll();
        OpenPopup();
    }

    private static void OnControllerChanged(DependencyObject d, DependencyPropertyChangedEventArgs e)
    {
        var box = (SessionCommandSearchBox)d;
        box.ResultsList.ItemsSource = (e.NewValue as SessionToolbarController)?.SearchResults;
        box.ClosePopup();
    }

    private void AttachHostWindow()
    {
        var window = Window.GetWindow(this);
        if (window is null || ReferenceEquals(window, attachedWindow)) return;
        DetachHostWindow();
        attachedWindow = window;
        attachedWindow.Deactivated += OnHostWindowDeactivatedOrMoved;
        attachedWindow.LocationChanged += OnHostWindowDeactivatedOrMoved;
        attachedWindow.SizeChanged += OnHostWindowSizeChanged;
        attachedWindow.AddHandler(UIElement.PreviewMouseDownEvent,
            new MouseButtonEventHandler(OnHostWindowPreviewMouseDown), handledEventsToo: true);
    }

    private void DetachHostWindow()
    {
        if (attachedWindow is null) return;
        attachedWindow.Deactivated -= OnHostWindowDeactivatedOrMoved;
        attachedWindow.LocationChanged -= OnHostWindowDeactivatedOrMoved;
        attachedWindow.SizeChanged -= OnHostWindowSizeChanged;
        attachedWindow.RemoveHandler(UIElement.PreviewMouseDownEvent,
            new MouseButtonEventHandler(OnHostWindowPreviewMouseDown));
        attachedWindow = null;
    }

    private void OnHostWindowDeactivatedOrMoved(object? sender, EventArgs e) => ClosePopup();

    private void OnHostWindowSizeChanged(object sender, SizeChangedEventArgs e) => ClosePopup();

    private void OnHostWindowPreviewMouseDown(object sender, MouseButtonEventArgs e)
    {
        if (!ResultsPopup.IsOpen) return;
        if (e.OriginalSource is DependencyObject source &&
            (IsDescendantOf(source, this) || IsDescendantOf(source, ResultsPopup.Child)))
            return;
        ClosePopup();
    }

    private void OnSearchPillPreviewMouseDown(object sender, MouseButtonEventArgs e)
    {
        if (!QueryBox.IsKeyboardFocused) QueryBox.Focus();
        OpenPopup();
        if (e.OriginalSource is DependencyObject source && !IsDescendantOf(source, QueryBox))
            e.Handled = true;
    }

    private void OnQueryGotFocus(object sender, RoutedEventArgs e)
    {
        UpdatePillVisual(active: true);
        OpenPopup();
    }

    private void OnQueryLostFocus(object sender, KeyboardFocusChangedEventArgs e)
    {
        UpdatePillVisual(active: false);
        if (!IsKeyboardFocusWithin && !(ResultsPopup.Child?.IsKeyboardFocusWithin ?? false))
            ClosePopup();
    }

    private void OnQueryTextChanged(object sender, TextChangedEventArgs e)
    {
        var text = QueryBox.Text ?? string.Empty;
        PlaceholderText.Visibility = string.IsNullOrEmpty(text) ? Visibility.Visible : Visibility.Collapsed;
        if (suppressTextChanged) return;
        Controller?.UpdateSearch(text);
        if (QueryBox.IsKeyboardFocused || ResultsPopup.IsOpen) OpenPopup();
    }

    private void OnQueryPreviewKeyDown(object sender, KeyEventArgs e)
    {
        if (e.Key == Key.Down)
        {
            OpenPopup();
            if (ResultsList.Items.Count > 0)
            {
                ResultsList.SelectedIndex = Math.Min(ResultsList.Items.Count - 1, Math.Max(0, ResultsList.SelectedIndex + 1));
                ResultsList.ScrollIntoView(ResultsList.SelectedItem);
            }
            e.Handled = true;
        }
        else if (e.Key == Key.Up)
        {
            if (ResultsList.Items.Count > 0)
            {
                ResultsList.SelectedIndex = Math.Max(0, ResultsList.SelectedIndex - 1);
                ResultsList.ScrollIntoView(ResultsList.SelectedItem);
            }
            e.Handled = true;
        }
        else if (e.Key == Key.Enter)
        {
            ExecuteSelectedOrFirst();
            e.Handled = true;
        }
        else if (e.Key == Key.Escape)
        {
            CloseAndClear(clearFocus: true);
            e.Handled = true;
        }
    }

    private void OnResultsPreviewMouseUp(object sender, MouseButtonEventArgs e)
    {
        var item = FindAncestor<ListBoxItem>(e.OriginalSource as DependencyObject);
        if (item?.DataContext is not SessionToolItem tool || !tool.IsEnabled) return;
        ExecuteItem(tool);
        e.Handled = true;
    }

    private void OpenPopup()
    {
        if (Controller is null) return;
        AttachHostWindow();
        Controller.UpdateSearch(QueryBox.Text);
        var hasResults = ResultsList.Items.Count > 0;
        ResultsList.Visibility = hasResults ? Visibility.Visible : Visibility.Collapsed;
        EmptyStateText.Visibility = hasResults ? Visibility.Collapsed : Visibility.Visible;
        if (hasResults && ResultsList.SelectedIndex < 0) ResultsList.SelectedIndex = 0;
        ResultsPopup.IsOpen = true;
        UpdatePillVisual(active: true);
    }

    private void ClosePopup()
    {
        ResultsPopup.IsOpen = false;
        UpdatePillVisual(active: QueryBox.IsKeyboardFocused);
    }

    private void CloseAndClear(bool clearFocus)
    {
        suppressTextChanged = true;
        try
        {
            ResultsPopup.IsOpen = false;
            QueryBox.Text = string.Empty;
        }
        finally
        {
            suppressTextChanged = false;
        }
        if (clearFocus) Keyboard.ClearFocus();
        UpdatePillVisual(active: QueryBox.IsKeyboardFocused);
    }

    private void ExecuteSelectedOrFirst()
    {
        var item = ResultsList.SelectedItem as SessionToolItem
            ?? (ResultsList.Items.Count > 0 ? ResultsList.Items[0] as SessionToolItem : null);
        ExecuteItem(item);
    }

    private void ExecuteItem(SessionToolItem? item)
    {
        if (item is null || !item.IsEnabled) return;
        CloseAndClear(clearFocus: true);
        Controller?.Execute(item);
    }

    private void UpdatePillVisual(bool active)
    {
        SearchPill.Background = active ? ActiveBgBrush : InactiveBgBrush;
        SearchPill.BorderBrush = active ? ActiveBorderBrush : InactiveBorderBrush;
    }

    private static bool IsDescendantOf(DependencyObject? source, DependencyObject? ancestor)
    {
        for (var current = source; current is not null; current = GetParentObject(current))
        {
            if (ReferenceEquals(current, ancestor)) return true;
        }
        return false;
    }

    private static T? FindAncestor<T>(DependencyObject? source) where T : DependencyObject
    {
        for (var current = source; current is not null; current = GetParentObject(current))
        {
            if (current is T match) return match;
        }
        return null;
    }

    private static DependencyObject? GetParentObject(DependencyObject current)
    {
        if (current is Visual || current is Visual3D)
            return VisualTreeHelper.GetParent(current) ?? LogicalTreeHelper.GetParent(current);
        return LogicalTreeHelper.GetParent(current);
    }

    private static SolidColorBrush FreezeBrush(Color color)
    {
        var brush = new SolidColorBrush(color);
        brush.Freeze();
        return brush;
    }
}
