using System.Windows;
using System.Windows.Input;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

public partial class MatUnitDialog : Window
{
    public MatUnitDialog(bool isSet = false)
    {
        InitializeComponent();
        if (isSet)
        {
            FileLayout.Items.Remove(VepisetLayout);
            FileLayout.Items.Remove(ContinuousLayout);
            FileLayout.SelectedItem = SetLayout;
        }
        else
        {
            FileLayout.Items.Remove(SetLayout);
            FileLayout.SelectedItem = VepisetLayout;
        }
    }
    public string SourceLayout => (string)FileLayout.SelectedValue;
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
