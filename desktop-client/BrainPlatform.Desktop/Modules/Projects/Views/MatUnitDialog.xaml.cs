using System.Windows;
using System.Windows.Input;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

public partial class MatUnitDialog : Window
{
    public MatUnitDialog(bool isSet = false)
    {
        InitializeComponent();
        FileLayout.SelectedIndex = isSet ? 2 : 0;
        FileLayout.IsEnabled = !isSet;
        if (isSet)
            LayoutHint.Text = "仅支持内嵌连续数据的 SET。事件按 EEGLAB 从 1 起算的采样点定位，请核对单位。";
        else
        {
            FileLayout.Items.Remove(SetLayout);
            var hint = LayoutHint.Text;
            FileLayout.SelectionChanged += (_, _) => LayoutHint.Text = FileLayout.SelectedIndex == 1
                ? "仅用于 vEpiSet 官方连续数据。通道顺序和采样率来自数据集约定，请核对单位。" : hint;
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
