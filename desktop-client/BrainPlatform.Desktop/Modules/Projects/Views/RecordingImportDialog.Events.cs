using System.Globalization;
using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using BrainPlatform.Desktop.Modules.Projects.Storage;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

public sealed partial class RecordingImportDialog
{
    private sealed record PreviewEvent(double Start, double Duration, string Label);

    private async void OnShowFileEvents(object sender, RoutedEventArgs e)
    {
        var button = (Button)sender;
        button.IsEnabled = false;
        try
        {
            var events = await Task.Run(() => ReadEvents(filePath));
            if (!IsVisible) return;
            var rows = events
                .Select((ev, i) => new ImportEventPreviewRow(i + 1, ev.Start, ev.Duration, ev.Label))
                .ToList();
            new ImportEventsPreviewDialog(rows) { Owner = this }.ShowDialog();
        }
        catch (Exception ex) { if (IsVisible) MessageBox.Show(this, ex.Message, "无法读取事件列表"); }
        finally { button.IsEnabled = true; }
    }

    private static List<PreviewEvent> ReadEvents(string path)
    {
        var header = new EdfBdfImportPreviewReader().Read(path);
        var result = new List<PreviewEvent>();
        if (!header.Channels.Any(c => c.IsAnnotation)) return result;
        using var file = File.OpenRead(path);
        file.Position = 256L * (1 + header.Channels.Count);
        double? origin = null;
        for (var record = 0; record < header.RecordCount; record++)
        foreach (var channel in header.Channels)
        {
            var bytes = checked(channel.SamplesPerRecord * (header.Format == "BDF" ? 3 : 2));
            if (!channel.IsAnnotation) { file.Seek(bytes, SeekOrigin.Current); continue; }
            var data = new byte[bytes];
            file.ReadExactly(data);
            foreach (var tal in Encoding.UTF8.GetString(data).Split('\0', StringSplitOptions.RemoveEmptyEntries))
            {
                var parts = tal.Split('\u0014');
                var times = parts[0].Split('\u0015');
                var onset = double.Parse(times[0], CultureInfo.InvariantCulture);
                origin ??= onset;
                var duration = times.Length > 1 ? double.Parse(times[1], CultureInfo.InvariantCulture) : 0;
                foreach (var label in parts.Skip(1).Where(label => label.Length > 0))
                    result.Add(new PreviewEvent(onset - origin.Value, duration, label));
            }
        }
        return result.OrderBy(item => item.Start).ToList();
    }
}
