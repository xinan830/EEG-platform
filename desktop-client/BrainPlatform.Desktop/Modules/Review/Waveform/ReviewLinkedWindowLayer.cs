using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using SciChart.Charting.Visuals;
using SciChart.Data.Model;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using BrainPlatform.Desktop.Shared.Waveform;

namespace BrainPlatform.Desktop.Modules.Review.Waveform;

/// <summary>Renders a non-interactive translucent brand-blue band marking the active cross-panel linked calculation range.</summary>
internal sealed class ReviewLinkedWindowLayer
{
    private static readonly SolidColorBrush BandFillBrush = Freeze(new SolidColorBrush(Color.FromArgb(26, 37, 99, 235)));
    private static readonly SolidColorBrush BandBorderBrush = Freeze(new SolidColorBrush(Color.FromArgb(190, 37, 99, 235)));
    private static readonly SolidColorBrush PillBgBrush = Freeze(new SolidColorBrush(Color.FromRgb(235, 244, 255)));
    private static readonly SolidColorBrush PillBorderBrush = Freeze(new SolidColorBrush(Color.FromRgb(59, 130, 246)));
    private static readonly SolidColorBrush PillTextBrush = Freeze(new SolidColorBrush(Color.FromRgb(29, 78, 216)));

    private readonly SciChartSurface surface;
    private readonly FrameworkElement host;
    private readonly Border band;
    private readonly Border pill;
    private readonly TextBlock pillText;
    private ReviewWaveformLinkHighlight? activeHighlight;

    public ReviewLinkedWindowLayer(SciChartSurface surface, FrameworkElement host)
    {
        this.surface = surface;
        this.host = host;
        Canvas.IsHitTestVisible = false;

        band = new Border
        {
            Background = BandFillBrush,
            BorderBrush = BandBorderBrush,
            BorderThickness = new Thickness(1.5, 2.5, 1.5, 0),
            IsHitTestVisible = false,
            Visibility = Visibility.Collapsed,
        };

        pillText = new TextBlock
        {
            FontSize = 10.5,
            FontWeight = FontWeights.SemiBold,
            Foreground = PillTextBrush,
        };

        pill = new Border
        {
            Background = PillBgBrush,
            BorderBrush = PillBorderBrush,
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(4),
            Padding = new Thickness(6, 2, 6, 2),
            IsHitTestVisible = false,
            Visibility = Visibility.Collapsed,
            Child = pillText,
        };

        Canvas.Children.Add(band);
        Canvas.Children.Add(pill);
    }

    public Canvas Canvas { get; } = new();

    public void Update(ReviewWaveformLinkHighlight? highlight)
    {
        activeHighlight = highlight;
        if (highlight is null || highlight.EndSeconds <= highlight.StartSeconds)
        {
            band.Visibility = Visibility.Collapsed;
            pill.Visibility = Visibility.Collapsed;
            return;
        }
        pillText.Text = highlight.Label;
        pill.ToolTip = highlight.Tooltip;
        pill.Measure(new Size(double.PositiveInfinity, double.PositiveInfinity));
        UpdatePositions();
    }

    public void Clear() => Update(null);

    public void UpdatePositions()
    {
        if (activeHighlight is not { } hl || hl.EndSeconds <= hl.StartSeconds)
        {
            band.Visibility = Visibility.Collapsed;
            pill.Visibility = Visibility.Collapsed;
            return;
        }
        if (surface.XAxes.FirstOrDefault()?.VisibleRange is not DoubleRange range)
        {
            band.Visibility = Visibility.Collapsed;
            pill.Visibility = Visibility.Collapsed;
            return;
        }
        var plotArea = WaveformPlotLayout.GetPlotArea(surface);
        if (plotArea.Width <= 0 || plotArea.Height <= 0) return;

        var origin = surface.TranslatePoint(plotArea.TopLeft, host);
        var minS = range.Min;
        var maxS = range.Max;
        var span = Math.Max(0.001, maxS - minS);

        if (hl.EndSeconds <= minS || hl.StartSeconds >= maxS)
        {
            band.Visibility = Visibility.Collapsed;
            pill.Visibility = Visibility.Collapsed;
            return;
        }

        var leftFrac = Math.Clamp((hl.StartSeconds - minS) / span, 0, 1);
        var rightFrac = Math.Clamp((hl.EndSeconds - minS) / span, 0, 1);
        var xLeft = origin.X + leftFrac * plotArea.Width;
        var width = Math.Max(3.0, (rightFrac - leftFrac) * plotArea.Width);

        band.BorderThickness = new Thickness(
            hl.StartSeconds >= minS ? 1.5 : 0.0,
            2.5,
            hl.EndSeconds <= maxS ? 1.5 : 0.0,
            0.0);

        Canvas.SetLeft(band, xLeft);
        Canvas.SetTop(band, origin.Y);
        band.Width = width;
        band.Height = plotArea.Height;
        band.Visibility = Visibility.Visible;

        var pillWidth = pill.DesiredSize.Width > 0 ? pill.DesiredSize.Width : 150.0;
        var maxLeft = Math.Max(origin.X + 4.0, origin.X + plotArea.Width - pillWidth - 4.0);
        var pillLeft = Math.Clamp(xLeft + 4.0, origin.X + 4.0, maxLeft);
        Canvas.SetLeft(pill, pillLeft);
        Canvas.SetTop(pill, origin.Y + 4.0);
        pill.Visibility = Visibility.Visible;
    }

    private static T Freeze<T>(T freezable) where T : Freezable
    {
        if (freezable.CanFreeze) freezable.Freeze();
        return freezable;
    }
}
