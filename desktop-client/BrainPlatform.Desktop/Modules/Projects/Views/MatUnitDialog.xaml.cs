using System.Windows;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

public partial class MatUnitDialog : Window
{
    public MatUnitDialog() => InitializeComponent();
    public string Unit => (string)Units.SelectedValue;
    private void Confirm(object sender, RoutedEventArgs e) => DialogResult = Units.SelectedIndex >= 0;
}
