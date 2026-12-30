using System.Windows;

namespace BrainPlatform.Desktop.Shared.Controls.Topomap;

public partial class Topomap3DWebView
{
    private static void OnColorScaleStateChanged(DependencyObject sender, DependencyPropertyChangedEventArgs args)
    {
        var view = (Topomap3DWebView)sender;
        if (view.IsLoaded)
            TopomapColorScaleState.Rebind(args.OldValue as TopomapColorScaleState,
                args.NewValue as TopomapColorScaleState, view.OnColorScaleChanged);
        view.ScheduleSync();
    }

    private void OnColorScaleChanged(object? sender, EventArgs e) => ScheduleSync();

    private void AttachColorScaleState() =>
        TopomapColorScaleState.Rebind(null, ColorScaleState, OnColorScaleChanged);

    private void DetachColorScaleState() =>
        TopomapColorScaleState.Rebind(ColorScaleState, null, OnColorScaleChanged);
}
