using System.Windows;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class RecordingReviewView
{
    private ReviewWaveformOverviewWindow? overviewWindow;

    internal bool IsWaveformOverviewOpen => overviewWindow is not null;
    internal event EventHandler? OverviewWindowStateChanged;

    internal void RequestWaveformOverview() => OnOpenWaveformOverview(this, new RoutedEventArgs());

    private void OnOpenWaveformOverview(object sender, RoutedEventArgs e)
    {
        if (overviewWindow is { } existing)
        {
            existing.Activate();
            return;
        }
        if (ViewModel is not { CurrentFrame: { } frame } model)
            return;
        var window = new ReviewWaveformOverviewWindow(model, frame)
        {
            Owner = Window.GetWindow(this),
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
        };
        overviewWindow = window;
        OverviewWindowStateChanged?.Invoke(this, EventArgs.Empty);
        window.Closed += (_, _) =>
        {
            overviewWindow = null;
            OverviewWindowStateChanged?.Invoke(this, EventArgs.Empty);
        };
        window.Show();
    }
}
