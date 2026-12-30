using System.Windows;
using System.Windows.Input;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

public partial class MatUnitDialog : Window
{
    public MatUnitDialog() => InitializeComponent();
    public string Unit => (string)Units.SelectedValue;
    private void Confirm(object sender, RoutedEventArgs e) => DialogResult = Units.SelectedIndex >= 0;

    private void DragHeader(object sender, MouseButtonEventArgs e)
    {
        if (e.LeftButton == MouseButtonState.Pressed) DragMove();
    }

    private void OnUnitDoubleClick(object sender, MouseButtonEventArgs e)
    {
        if (Units.SelectedIndex >= 0) DialogResult = true;
    }
}
