using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Views;

/// <summary>Renders a rounded-pill proportional horizontal stacked bar with per-segment hover tooltips.</summary>
public sealed class SleepStageBarControl : FrameworkElement
{
    public static readonly DependencyProperty SegmentsProperty =
        DependencyProperty.Register(nameof(Segments), typeof(IReadOnlyList<SleepStageBarSegment>), typeof(SleepStageBarControl),
            new FrameworkPropertyMetadata(Array.Empty<SleepStageBarSegment>(), FrameworkPropertyMetadataOptions.AffectsRender));

    private static readonly Brush TrackBrush = CreateBrush(Color.FromRgb(226, 232, 240));
    private readonly List<(double StartX, double EndX, string ToolTipText)> hitRegions = new();

    public IReadOnlyList<SleepStageBarSegment> Segments
    {
        get => (IReadOnlyList<SleepStageBarSegment>)GetValue(SegmentsProperty);
        set => SetValue(SegmentsProperty, value);
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        if (hitRegions.Count == 0) { ToolTip = null; return; }
        var x = e.GetPosition(this).X;
        foreach (var region in hitRegions)
        {
            if (x >= region.StartX && x <= region.EndX)
            {
                ToolTip = region.ToolTipText;
                return;
            }
        }
        ToolTip = null;
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        hitRegions.Clear();
        var width = ActualWidth;
        var height = ActualHeight;
        if (width < 4 || height < 2) return;

        var radius = height / 2.0;
        var clip = new RectangleGeometry(new Rect(0, 0, width, height), radius, radius);
        clip.Freeze();
        dc.PushClip(clip);
        dc.DrawRectangle(TrackBrush, null, new Rect(0, 0, width, height));

        if (Segments is { Count: > 0 } segments)
        {
            var nonZero = segments.Where(s => s.Fraction > 0.001).ToArray();
            var total = nonZero.Sum(s => s.Fraction);
            if (total > 0)
            {
                var gap = nonZero.Length > 1 ? 1.5 : 0.0;
                var usableWidth = Math.Max(1.0, width - gap * (nonZero.Length - 1));
                var cursorX = 0.0;
                for (var i = 0; i < nonZero.Length; i++)
                {
                    var seg = nonZero[i];
                    var segW = (seg.Fraction / total) * usableWidth;
                    if (segW > 0.5)
                    {
                        dc.DrawRectangle(seg.Brush, null, new Rect(cursorX, 0, segW, height));
                        hitRegions.Add((cursorX, cursorX + segW, seg.ToolTipText));
                    }
                    cursorX += segW + gap;
                }
            }
        }
        dc.Pop();
    }

    private static SolidColorBrush CreateBrush(Color color)
    {
        var b = new SolidColorBrush(color);
        b.Freeze();
        return b;
    }
}
