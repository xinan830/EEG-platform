using System.Windows;
using System.Windows.Controls;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

public sealed partial class RecordingImportDialog
{
    private bool useImportChannelSettings;

    private void ShowMatSource()
    {
        FormatBadgeText.Text = "MAT → BDF+";
        HeaderStartTimeText.Text = "MAT 提供相对时间，未记录采集日期。";
        useImportChannelSettings = true;
    }

    private void OnEditChannels(object sender, RoutedEventArgs e)
    {
        var signals = calibrationRows.Where(row => row.IsSignal).ToArray();
        var original = signals.Select(r => (r.ScientificLabel, r.Role, r.ShowInReview)).ToArray();
        var dialog = new ImportChannelsDialog(signals) { Owner = this };
        if (dialog.ShowDialog() != true)
        {
            for (var i = 0; i < signals.Length; i++)
            {
                signals[i].ScientificLabel = original[i].ScientificLabel;
                signals[i].Role = original[i].Role;
                signals[i].ShowInReview = original[i].ShowInReview;
            }
            return;
        }
        useImportChannelSettings = true;
    }
}
