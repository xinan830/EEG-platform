using System.Windows;

namespace BrainPlatform.Desktop.Shared.Controls.Topomap;

public partial class Topomap3DView
{
    private static void OnColorScaleStateChanged(DependencyObject sender, DependencyPropertyChangedEventArgs args)
    {
        var view = (Topomap3DView)sender;
        if (view.IsLoaded)
            TopomapColorScaleState.Rebind(args.OldValue as TopomapColorScaleState,
                args.NewValue as TopomapColorScaleState, view.OnColorScaleChanged);
        view.SchedulePreparation();
    }

    private void OnColorScaleChanged(object? sender, EventArgs e) => SchedulePreparation();

    private void AttachColorScaleState() =>
        TopomapColorScaleState.Rebind(null, ColorScaleState, OnColorScaleChanged);

    private void DetachColorScaleState() =>
        TopomapColorScaleState.Rebind(ColorScaleState, null, OnColorScaleChanged);
}
