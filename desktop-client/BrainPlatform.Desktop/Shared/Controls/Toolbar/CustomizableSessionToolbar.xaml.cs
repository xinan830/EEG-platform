using System.Windows;
using System.Windows.Controls;

namespace BrainPlatform.Desktop.Shared.Controls.Toolbar;

public partial class CustomizableSessionToolbar : UserControl
{
    public static readonly DependencyProperty ControllerProperty = DependencyProperty.Register(
        nameof(Controller), typeof(SessionToolbarController), typeof(CustomizableSessionToolbar),
        new PropertyMetadata(null));

    public static readonly DependencyProperty LeadingContentProperty = DependencyProperty.Register(
        nameof(LeadingContent), typeof(object), typeof(CustomizableSessionToolbar),
        new PropertyMetadata(null));

    public CustomizableSessionToolbar() => InitializeComponent();

    public SessionToolbarController? Controller
    {
        get => (SessionToolbarController?)GetValue(ControllerProperty);
        set => SetValue(ControllerProperty, value);
    }

    public object? LeadingContent
    {
        get => GetValue(LeadingContentProperty);
        set => SetValue(LeadingContentProperty, value);
    }

    private void OnCustomizeClick(object sender, RoutedEventArgs e)
    {
        if (Controller is null) return;
        var dialog = new ToolbarCustomizationDialog(Controller) { Owner = Window.GetWindow(this) };
        dialog.ShowDialog();
    }
}
