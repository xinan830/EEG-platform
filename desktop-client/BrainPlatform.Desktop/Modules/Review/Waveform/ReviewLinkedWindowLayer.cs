using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using SciChart.Charting.Visuals;
using SciChart.Data.Model;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using BrainPlatform.Desktop.Shared.Waveform;

namespace BrainPlatform.Desktop.Modules.Review.Waveform;

internal enum ReviewHighlightTone
{
    LinkedRange,
    CandidatePending,
    CandidateConfirmed,
    CandidateExcluded,
    CandidateWindow,
}

/// <summary>Renders a non-interactive translucent band marking linked calculation ranges or status-coded AI candidates.</summary>
internal sealed class ReviewLinkedWindowLayer
{
    private sealed record HighlightPalette(
        SolidColorBrush BandFill,
        SolidColorBrush BandBorder,
        SolidColorBrush PillBg,
        SolidColorBrush PillBorder,
        SolidColorBrush PillText,
        double CornerRadius,
        Thickness PillPadding,
        bool TopBorder);

    private static readonly HighlightPalette LinkedPalette = new(
        Freeze(new SolidColorBrush(Color.FromArgb(26, 37, 99, 235))),
        Freeze(new SolidColorBrush(Color.FromArgb(190, 37, 99, 235))),
        Freeze(new SolidColorBrush(Color.FromRgb(235, 244, 255))),
        Freeze(new SolidColorBrush(Color.FromRgb(59, 130, 246))),
        Freeze(new SolidColorBrush(Color.FromRgb(29, 78, 216))),
        4, new Thickness(6, 2, 6, 2), true);

    private static readonly HighlightPalette PendingPalette = new(
        Freeze(new SolidColorBrush(Color.FromArgb(34, 245, 158, 11))),
        Freeze(new SolidColorBrush(Color.FromArgb(128, 217, 119, 6))),
        Freeze(new SolidColorBrush(Color.FromRgb(254, 243, 199))),
        Freeze(new SolidColorBrush(Color.FromRgb(253, 230, 138))),
        Freeze(new SolidColorBrush(Color.FromRgb(180, 83, 9))),
        10, new Thickness(8, 2, 8, 2), false);

    private static readonly HighlightPalette ConfirmedPalette = new(
        Freeze(new SolidColorBrush(Color.FromArgb(34, 16, 185, 129))),
        Freeze(new SolidColorBrush(Color.FromArgb(128, 21, 128, 61))),
        Freeze(new SolidColorBrush(Color.FromRgb(220, 252, 231))),
        Freeze(new SolidColorBrush(Color.FromRgb(134, 239, 172))),
        Freeze(new SolidColorBrush(Color.FromRgb(21, 128, 61))),
        10, new Thickness(8, 2, 8, 2), false);

    private static readonly HighlightPalette ExcludedPalette = new(
        Freeze(new SolidColorBrush(Color.FromArgb(36, 148, 163, 184))),
        Freeze(new SolidColorBrush(Color.FromArgb(112, 148, 163, 184))),
        Freeze(new SolidColorBrush(Color.FromRgb(241, 245, 249))),
        Freeze(new SolidColorBrush(Color.FromRgb(203, 213, 225))),
        Freeze(new SolidColorBrush(Color.FromRgb(71, 85, 105))),
        10, new Thickness(8, 2, 8, 2), false);

    private static readonly HighlightPalette WindowPalette = new(
        Freeze(new SolidColorBrush(Color.FromArgb(30, 91, 142, 201))),
        Freeze(new SolidColorBrush(Color.FromArgb(112, 91, 142, 201))),
        Freeze(new SolidColorBrush(Color.FromRgb(239, 246, 255))),
        Freeze(new SolidColorBrush(Color.FromRgb(191, 219, 254))),
        Freeze(new SolidColorBrush(Color.FromRgb(29, 78, 216))),
        10, new Thickness(8, 2, 8, 2), false);

    private readonly SciChartSurface surface;
    private readonly FrameworkElement host;
    private readonly Border band;
    private readonly Border pill;
    private readonly TextBlock pillText;
    private ReviewWaveformLinkHighlight? activeHighlight;
    private HighlightPalette activePalette;

    public ReviewLinkedWindowLayer(SciChartSurface surface, FrameworkElement host, bool candidate = false)
    {
        this.surface = surface;
        this.host = host;
        Canvas.IsHitTestVisible = false;

        pillText = new TextBlock { FontSize = 10.5, FontWeight = FontWeights.SemiBold };
        band = new Border { IsHitTestVisible = false, Visibility = Visibility.Collapsed };
        pill = new Border
        {
            BorderThickness = new Thickness(1),
            IsHitTestVisible = false,
            Visibility = Visibility.Collapsed,
            Child = pillText,
        };

        activePalette = candidate ? PendingPalette : LinkedPalette;
        ApplyPalette(activePalette);
        Canvas.Children.Add(band);
        Canvas.Children.Add(pill);
    }

    public Canvas Canvas { get; } = new();

    public void Update(ReviewWaveformLinkHighlight? highlight, ReviewHighlightTone? tone = null)
    {
        activeHighlight = highlight;
        if (tone.HasValue)
        {
            activePalette = ResolvePalette(tone.Value);
            ApplyPalette(activePalette);
        }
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

        var sideThickness = activePalette.TopBorder ? 1.5 : 1.0;
        var topThickness = activePalette.TopBorder ? 2.5 : 0.0;
        band.BorderThickness = new Thickness(
            hl.StartSeconds >= minS ? sideThickness : 0.0,
            topThickness,
            hl.EndSeconds <= maxS ? sideThickness : 0.0,
            0.0);

        Canvas.SetLeft(band, xLeft);
        Canvas.SetTop(band, origin.Y);
        band.Width = width;
        band.Height = plotArea.Height;
        band.Visibility = Visibility.Visible;

        var pillWidth = pill.DesiredSize.Width > 0 ? pill.DesiredSize.Width : 150.0;
        var maxLeft = Math.Max(origin.X + 4.0, origin.X + plotArea.Width - pillWidth - 4.0);
        var pillLeft = Math.Clamp(xLeft + (width - pillWidth) / 2, origin.X + 4.0, maxLeft);
        Canvas.SetLeft(pill, pillLeft);
        Canvas.SetTop(pill, origin.Y + 4.0);
        pill.Visibility = Visibility.Visible;
    }

    private void ApplyPalette(HighlightPalette palette)
    {
        band.Background = palette.BandFill;
        band.BorderBrush = palette.BandBorder;
        pill.Background = palette.PillBg;
        pill.BorderBrush = palette.PillBorder;
        pill.CornerRadius = new CornerRadius(palette.CornerRadius);
        pill.Padding = palette.PillPadding;
        pillText.Foreground = palette.PillText;
    }

    private static HighlightPalette ResolvePalette(ReviewHighlightTone tone) => tone switch
    {
        ReviewHighlightTone.CandidatePending => PendingPalette,
        ReviewHighlightTone.CandidateConfirmed => ConfirmedPalette,
        ReviewHighlightTone.CandidateExcluded => ExcludedPalette,
        ReviewHighlightTone.CandidateWindow => WindowPalette,
        _ => LinkedPalette,
    };

    private static T Freeze<T>(T freezable) where T : Freezable
    {
        if (freezable.CanFreeze) freezable.Freeze();
        return freezable;
    }
}
