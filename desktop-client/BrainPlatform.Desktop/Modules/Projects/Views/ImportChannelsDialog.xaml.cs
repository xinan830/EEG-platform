using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Projects.ViewModels;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

public partial class ImportChannelsDialog : Window
{
    public IReadOnlyDictionary<string, string> Roles { get; } = new Dictionary<string, string>
    {
        ["auto"] = "自动识别", ["eeg"] = "脑电 EEG", ["ecg"] = "心电 ECG",
        ["dedicated_eog"] = "眼电 EOG", ["emg"] = "肌电 EMG", ["unconfirmed"] = "待确认"
    };

    private readonly RecordingImportChannelRow[] signals;

    public ImportChannelsDialog(RecordingImportChannelRow[] signals)
    {
        InitializeComponent();
        this.signals = signals;
        Rows.ItemsSource = signals;
        Status.Text = $"共 {signals.Length} 个信号通道";
        MaxWidth = SystemParameters.WorkArea.Width;
        MaxHeight = SystemParameters.WorkArea.Height;
    }

    private void DragHeader(object sender, MouseButtonEventArgs e)
    {
        if (e.LeftButton == MouseButtonState.Pressed) DragMove();
    }

    private void Apply(object sender, RoutedEventArgs e)
    {
        var labels = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var row in signals)
        {
            if (!string.IsNullOrWhiteSpace(row.ScientificLabel) && labels.Add(row.ScientificLabel.Trim())) continue;
            Status.Foreground = Brushes.Firebrick;
            Status.Text = $"请检查 {row.Label} 的改后标签，标签不能为空或重复。";
            Rows.ScrollIntoView(row);
            return;
        }
        DialogResult = true;
    }
}
