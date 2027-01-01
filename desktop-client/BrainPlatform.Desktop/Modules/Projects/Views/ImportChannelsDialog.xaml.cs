using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Projects.ViewModels;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

public partial class ImportChannelsDialog : Window
{
    private readonly RecordingImportChannelRow[] signals;

    public bool DeclareSharedReference => SharedReference.IsChecked == true;

    public ImportChannelsDialog(RecordingImportChannelRow[] signals, bool declareSharedReference = false)
    {
        InitializeComponent();
        this.signals = signals;
        SharedReference.IsChecked = declareSharedReference;
        SharedReference.Checked += OnReferencePreviewChanged;
        SharedReference.Unchecked += OnReferencePreviewChanged;
        OnReferencePreviewChanged(this, new RoutedEventArgs());
        Rows.ItemsSource = signals;
        foreach (var row in signals)
            row.PropertyChanged += OnRowChanged;
        UpdateSummary();
        MaxWidth = SystemParameters.WorkArea.Width;
        MaxHeight = SystemParameters.WorkArea.Height;
    }

    protected override void OnClosed(EventArgs e)
    {
        foreach (var row in signals)
        {
            row.PropertyChanged -= OnRowChanged;
            row.SetSharedReferencePreview(false);
        }
        base.OnClosed(e);
    }

    private void OnRowChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(RecordingImportChannelRow.Role) && SharedReference.IsChecked == true)
        {
            SharedReference.IsChecked = false;
            ReferenceStatus.Text = "通道身份已变更，请依据采集记录重新确认共同参考";
        }
        if (e.PropertyName is nameof(RecordingImportChannelRow.Role)
            or nameof(RecordingImportChannelRow.ScientificLabel) or nameof(RecordingImportChannelRow.ShowInReview))
            UpdateSummary();
    }

    private void OnReferencePreviewChanged(object sender, RoutedEventArgs e)
    {
        ReferenceStatus.Text = DeclareSharedReference
            ? "已声明共同参考 · 具体参考点仍需查看采集记录"
            : "共同参考待确认 · 参考不清楚时留空";
        foreach (var row in signals)
            row.SetSharedReferencePreview(DeclareSharedReference);
    }

    private void UpdateSummary()
    {
        var eegCount = signals.Count(row => row.Role == "eeg" && row.TryValidateElectrode(out _));
        var auxCount = signals.Count(row => row.Role is "ecg" or "emg" or "dedicated_eog" or "auxiliary" or "stim");
        var pendingCount = signals.Length - eegCount - auxCount;
        var hiddenCount = signals.Count(row => !row.ShowInReview);
        Status.Foreground = new SolidColorBrush(Color.FromRgb(100, 116, 139));
        Status.Text = $"共 {signals.Length} 列 · EEG {eegCount} · 辅助 {auxCount} · 待确认 {pendingCount} · 隐藏 {hiddenCount}";
    }

    private void DragHeader(object sender, MouseButtonEventArgs e)
    {
        if (e.LeftButton == MouseButtonState.Pressed) DragMove();
    }

    private void Apply(object sender, RoutedEventArgs e)
    {
        if (ValidateRows()) DialogResult = true;
    }

    private bool ValidateRows()
    {
        var eegLabels = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var row in signals)
        {
            if (!row.TryValidateElectrode(out var error))
            {
                Status.Foreground = Brushes.Firebrick;
                Status.Text = error!;
                Rows.ScrollIntoView(row);
                return false;
            }
            if (row.Role != "eeg") continue;
            var label = row.ScientificLabel.Trim();
            if (eegLabels.Add(label)) continue;
            Status.Foreground = Brushes.Firebrick;
            Status.Text = $"请检查 {row.Label} 的电极名称，重复：{label}。";
            Rows.ScrollIntoView(row);
            return false;
        }
        return true;
    }
}
