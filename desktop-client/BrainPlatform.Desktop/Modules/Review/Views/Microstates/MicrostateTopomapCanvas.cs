using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Views.Microstates;

/// <summary>Renders a single data-driven microstate 2D topomap with symmetric RdBu scaling.</summary>
public sealed class MicrostateTopomapCanvas : FrameworkElement
{
    private BitmapSource? _bitmap;

    public static readonly DependencyProperty MicrostateClassProperty = DependencyProperty.Register(
        nameof(MicrostateClass),
        typeof(MicrostateClassSummary),
        typeof(MicrostateTopomapCanvas),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender, OnSourceChanged));

    public static readonly DependencyProperty MaxAbsUvProperty = DependencyProperty.Register(
        nameof(MaxAbsUv),
        typeof(double),
        typeof(MicrostateTopomapCanvas),
        new FrameworkPropertyMetadata(1.0d, FrameworkPropertyMetadataOptions.AffectsRender, OnSourceChanged));

    public MicrostateClassSummary? MicrostateClass
    {
        get => (MicrostateClassSummary?)GetValue(MicrostateClassProperty);
        set => SetValue(MicrostateClassProperty, value);
    }

    public double MaxAbsUv
    {
        get => (double)GetValue(MaxAbsUvProperty);
        set => SetValue(MaxAbsUvProperty, value);
    }

    private static void OnSourceChanged(DependencyObject d, DependencyPropertyChangedEventArgs e)
    {
        if (d is MicrostateTopomapCanvas canvas)
        {
            canvas.RebuildBitmap();
            canvas.InvalidateVisual();
        }
    }

    private void RebuildBitmap()
    {
        var cls = MicrostateClass;
        _bitmap = cls is null
            ? null
            : MicrostateTopomapRenderer.BuildBitmap(cls.GridValues, cls.GridWidth, cls.GridHeight, MaxAbsUv);
    }

    protected override void OnRender(DrawingContext drawingContext)
    {
        base.OnRender(drawingContext);
        if (MicrostateClass is not { } cls || ActualWidth <= 20 || ActualHeight <= 20)
            return;

        if (_bitmap is null)
            RebuildBitmap();

        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        MicrostateTopomapRenderer.DrawFullTopomap(drawingContext, ActualWidth, ActualHeight, cls, _bitmap, MaxAbsUv, dpi);
    }
}
