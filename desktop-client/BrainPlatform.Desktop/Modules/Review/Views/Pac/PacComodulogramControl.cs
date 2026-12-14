using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Views.Pac;

public sealed class PacComodulogramControl : FrameworkElement
{
    public static readonly DependencyProperty ChannelResultProperty =
        DependencyProperty.Register(nameof(ChannelResult), typeof(PacChannelResultDto), typeof(PacComodulogramControl),
            new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty PhaseFreqsHzProperty =
        DependencyProperty.Register(nameof(PhaseFreqsHz), typeof(IReadOnlyList<double>), typeof(PacComodulogramControl),
            new FrameworkPropertyMetadata(Array.Empty<double>(), FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty AmpFreqsHzProperty =
        DependencyProperty.Register(nameof(AmpFreqsHz), typeof(IReadOnlyList<double>), typeof(PacComodulogramControl),
            new FrameworkPropertyMetadata(Array.Empty<double>(), FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty ShowSignificanceOverlayProperty =
        DependencyProperty.Register(nameof(ShowSignificanceOverlay), typeof(bool), typeof(PacComodulogramControl),
            new FrameworkPropertyMetadata(true, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty SelectedPhaseIndexProperty =
        DependencyProperty.Register(nameof(SelectedPhaseIndex), typeof(int), typeof(PacComodulogramControl),
            new FrameworkPropertyMetadata(-1, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty SelectedAmpIndexProperty =
        DependencyProperty.Register(nameof(SelectedAmpIndex), typeof(int), typeof(PacComodulogramControl),
            new FrameworkPropertyMetadata(-1, FrameworkPropertyMetadataOptions.AffectsRender));

    public PacChannelResultDto? ChannelResult { get => (PacChannelResultDto?)GetValue(ChannelResultProperty); set => SetValue(ChannelResultProperty, value); }
    public IReadOnlyList<double> PhaseFreqsHz { get => (IReadOnlyList<double>)GetValue(PhaseFreqsHzProperty); set => SetValue(PhaseFreqsHzProperty, value); }
    public IReadOnlyList<double> AmpFreqsHz { get => (IReadOnlyList<double>)GetValue(AmpFreqsHzProperty); set => SetValue(AmpFreqsHzProperty, value); }
    public bool ShowSignificanceOverlay { get => (bool)GetValue(ShowSignificanceOverlayProperty); set => SetValue(ShowSignificanceOverlayProperty, value); }
    public int SelectedPhaseIndex { get => (int)GetValue(SelectedPhaseIndexProperty); set => SetValue(SelectedPhaseIndexProperty, value); }
    public int SelectedAmpIndex { get => (int)GetValue(SelectedAmpIndexProperty); set => SetValue(SelectedAmpIndexProperty, value); }

    public event EventHandler<(int PhaseIndex, int AmpIndex)>? CellSelected;

    private Rect plotRect;

    public PacComodulogramControl()
    {
        ClipToBounds = true;
        Cursor = Cursors.Hand;
    }

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonDown(e);
        if (plotRect.IsEmpty || PhaseFreqsHz.Count == 0 || AmpFreqsHz.Count == 0) return;
        var pt = e.GetPosition(this);
        if (!plotRect.Contains(pt)) return;
        var ip = Math.Clamp((int)((pt.X - plotRect.Left) / plotRect.Width * PhaseFreqsHz.Count), 0, PhaseFreqsHz.Count - 1);
        var rowFromBottom = Math.Clamp((int)((plotRect.Bottom - pt.Y) / plotRect.Height * AmpFreqsHz.Count), 0, AmpFreqsHz.Count - 1);
        CellSelected?.Invoke(this, (ip, rowFromBottom));
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        if (ActualWidth < 120 || ActualHeight < 120) return;
        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var ch = ChannelResult;
        if (ch is null || PhaseFreqsHz.Count == 0 || AmpFreqsHz.Count == 0)
        {
            var empty = new FormattedText("等待 PAC 相位—幅值耦合计算…", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                new Typeface("Segoe UI"), 11.5, new SolidColorBrush(Color.FromRgb(100, 116, 139)), dpi);
            dc.DrawText(empty, new Point((ActualWidth - empty.Width) / 2, (ActualHeight - empty.Height) / 2));
            return;
        }

        const double leftMargin = 46, rightMargin = 16, topMargin = 12, bottomMargin = 34;
        plotRect = new Rect(leftMargin, topMargin, Math.Max(40, ActualWidth - leftMargin - rightMargin), Math.Max(40, ActualHeight - topMargin - bottomMargin));

        double maxMi = 0.005;
        for (var ip = 0; ip < PhaseFreqsHz.Count; ip++)
            for (var ia = 0; ia < AmpFreqsHz.Count; ia++)
                if (ch.MiMatrix[ip][ia] is { } v && double.IsFinite(v) && v > maxMi) maxMi = v;

        double cw = plotRect.Width / PhaseFreqsHz.Count, chPx = plotRect.Height / AmpFreqsHz.Count;
        var unavailBrush = new SolidColorBrush(Color.FromRgb(226, 232, 240));
        var sigPen = new Pen(Brushes.White, 1.4);
        var selPen = new Pen(new SolidColorBrush(Color.FromRgb(15, 23, 42)), 2.0);
        var gridPen = new Pen(new SolidColorBrush(Color.FromArgb(60, 255, 255, 255)), 0.8);

        for (var ip = 0; ip < PhaseFreqsHz.Count; ip++)
        {
            for (var ia = 0; ia < AmpFreqsHz.Count; ia++)
            {
                var rect = new Rect(plotRect.Left + ip * cw, plotRect.Bottom - (ia + 1) * chPx, cw, chPx);
                var val = ch.MiMatrix[ip][ia];
                if (val is { } v && double.IsFinite(v))
                {
                    var fill = new SolidColorBrush(MapSequential(v / maxMi));
                    dc.DrawRectangle(fill, gridPen, rect);
                    if (ShowSignificanceOverlay && ch.SignificantMatrix[ip][ia])
                    {
                        dc.DrawRectangle(null, sigPen, new Rect(rect.X + 1.5, rect.Y + 1.5, Math.Max(1, rect.Width - 3), Math.Max(1, rect.Height - 3)));
                        var star = new FormattedText("*", CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
                            new Typeface("Segoe UI"), 12, Brushes.White, dpi);
                        dc.DrawText(star, new Point(rect.X + (rect.Width - star.Width) / 2, rect.Y + (rect.Height - star.Height) / 2));
                    }
                }
                else
                {
                    dc.DrawRectangle(unavailBrush, gridPen, rect);
                }

                if (ip == SelectedPhaseIndex && ia == SelectedAmpIndex)
                    dc.DrawRectangle(null, selPen, rect);
            }
        }

        var axisBrush = new SolidColorBrush(Color.FromRgb(71, 85, 105));
        for (var ip = 0; ip < PhaseFreqsHz.Count; ip++)
        {
            var lbl = new FormattedText($"{PhaseFreqsHz[ip]:0.#}", CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
                new Typeface("Segoe UI"), 9.5, axisBrush, dpi);
            dc.DrawText(lbl, new Point(plotRect.Left + (ip + 0.5) * cw - lbl.Width / 2, plotRect.Bottom + 3));
        }
        for (var ia = 0; ia < AmpFreqsHz.Count; ia++)
        {
            var lbl = new FormattedText($"{AmpFreqsHz[ia]:0.#}", CultureInfo.InvariantCulture, FlowDirection.LeftToRight,
                new Typeface("Segoe UI"), 9.5, axisBrush, dpi);
            dc.DrawText(lbl, new Point(plotRect.Left - lbl.Width - 5, plotRect.Bottom - (ia + 0.5) * chPx - lbl.Height / 2));
        }
        var xTitle = new FormattedText("相位频率 f_p (Hz)", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
            new Typeface("Segoe UI"), 10, axisBrush, dpi);
        dc.DrawText(xTitle, new Point(plotRect.Left + (plotRect.Width - xTitle.Width) / 2, ActualHeight - xTitle.Height - 2));
    }

    private static Color MapSequential(double t)
    {
        t = Math.Clamp(t, 0.0, 1.0);
        (double Stop, (byte R, byte G, byte B) Color)[] stops =
        [
            (0.00, (30, 58, 138)),
            (0.35, (14, 116, 144)),
            (0.70, (245, 158, 11)),
            (1.00, (220, 38, 38)),
        ];
        for (var i = 0; i < stops.Length - 1; i++)
        {
            var (s0, c0) = stops[i];
            var (s1, c1) = stops[i + 1];
            if (t <= s1)
            {
                var r = (t - s0) / Math.Max(1e-9, s1 - s0);
                return Color.FromRgb((byte)Math.Round(c0.R + (c1.R - c0.R) * r), (byte)Math.Round(c0.G + (c1.G - c0.G) * r), (byte)Math.Round(c0.B + (c1.B - c0.B) * r));
            }
        }
        return Color.FromRgb(220, 38, 38);
    }
}
