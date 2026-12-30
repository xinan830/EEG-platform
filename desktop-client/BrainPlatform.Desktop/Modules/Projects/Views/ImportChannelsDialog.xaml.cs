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
        foreach (var row in signals)
            row.PropertyChanged += (_, _) => UpdateSummary();
        UpdateSummary();
        MaxWidth = SystemParameters.WorkArea.Width;
        MaxHeight = SystemParameters.WorkArea.Height;
    }

    private void UpdateSummary()
    {
        var eegCount = signals.Count(row => row.Role is "eeg" or "auto" && !string.IsNullOrWhiteSpace(row.ScientificLabel) && row.ScientificLabel != "未指定");
        var auxCount = signals.Count(row => row.Role is "ecg" or "emg" or "dedicated_eog");
        var hiddenCount = signals.Count(row => !row.ShowInReview);
        Status.Foreground = new SolidColorBrush(Color.FromRgb(100, 116, 139));
        Status.Text = $"共 {signals.Length} 列 · EEG/候选 {eegCount} · 辅助 {auxCount} · 默认隐藏 {hiddenCount}（隐藏不影响科学资格）";
    }

    private void DragHeader(object sender, MouseButtonEventArgs e)
    {
        if (e.LeftButton == MouseButtonState.Pressed) DragMove();
    }

    private void Apply(object sender, RoutedEventArgs e)
    {
        var eegLabels = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var row in signals)
        {
            if (!row.TryValidateElectrode(out var error))
            {
                Status.Foreground = Brushes.Firebrick;
                Status.Text = error!;
                Rows.ScrollIntoView(row);
                return;
            }
            var label = (row.ScientificLabel ?? string.Empty).Trim();
            if (row.Role is "ecg" or "emg" or "dedicated_eog" or "unconfirmed" && (string.IsNullOrWhiteSpace(label) || label == "未指定"))
                continue;
            if (eegLabels.Add(label)) continue;
            Status.Foreground = Brushes.Firebrick;
            Status.Text = $"请检查 {row.Label} 的电极名称，重复：{label}。";
            Rows.ScrollIntoView(row);
            return;
        }
        DialogResult = true;
    }
}
