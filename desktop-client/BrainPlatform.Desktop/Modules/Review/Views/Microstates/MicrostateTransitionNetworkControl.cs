using System.Globalization;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Views.Microstates;

/// <summary>Directed state-transition network with embedded mini topomaps and curved probability arrows.</summary>
public sealed class MicrostateTransitionNetworkControl : FrameworkElement
{
    private readonly Dictionary<int, BitmapSource?> _miniBitmaps = [];

    public static readonly DependencyProperty ClassesProperty = DependencyProperty.Register(
        nameof(Classes), typeof(IReadOnlyList<MicrostateClassSummary>), typeof(MicrostateTransitionNetworkControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender, OnDataChanged));

    public static readonly DependencyProperty TransitionMatrixProperty = DependencyProperty.Register(
        nameof(TransitionMatrix), typeof(IReadOnlyList<IReadOnlyList<double>>), typeof(MicrostateTransitionNetworkControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty MaxAbsUvProperty = DependencyProperty.Register(
        nameof(MaxAbsUv), typeof(double), typeof(MicrostateTransitionNetworkControl),
        new FrameworkPropertyMetadata(1.0d, FrameworkPropertyMetadataOptions.AffectsRender, OnDataChanged));

    public IReadOnlyList<MicrostateClassSummary>? Classes
    {
        get => (IReadOnlyList<MicrostateClassSummary>?)GetValue(ClassesProperty);
        set => SetValue(ClassesProperty, value);
    }

    public IReadOnlyList<IReadOnlyList<double>>? TransitionMatrix
    {
        get => (IReadOnlyList<IReadOnlyList<double>>?)GetValue(TransitionMatrixProperty);
        set => SetValue(TransitionMatrixProperty, value);
    }

    public double MaxAbsUv
    {
        get => (double)GetValue(MaxAbsUvProperty);
        set => SetValue(MaxAbsUvProperty, value);
    }

    private static void OnDataChanged(DependencyObject d, DependencyPropertyChangedEventArgs e)
    {
        if (d is MicrostateTransitionNetworkControl control)
        {
            control.RebuildBitmaps();
            control.InvalidateVisual();
        }
    }

    private void RebuildBitmaps()
    {
        _miniBitmaps.Clear();
        if (Classes is null) return;
        foreach (var cls in Classes)
            _miniBitmaps[cls.Index] = MicrostateTopomapRenderer.BuildBitmap(cls.GridValues, cls.GridWidth, cls.GridHeight, MaxAbsUv);
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        if (ActualWidth < 120 || ActualHeight < 120) return;
        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var classes = Classes;
        var matrix = TransitionMatrix;
        if (classes is null || classes.Count == 0 || matrix is null || matrix.Count != classes.Count)
        {
            var ft = new FormattedText("等待聚类结果…", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                new Typeface("Segoe UI"), 11.5, new SolidColorBrush(Color.FromRgb(100, 116, 139)), dpi);
            dc.DrawText(ft, new Point(ActualWidth / 2 - ft.Width / 2, ActualHeight / 2 - ft.Height / 2));
            return;
        }

        if (_miniBitmaps.Count == 0)
            RebuildBitmaps();

        var k = classes.Count;
        var nodeRadius = k <= 4 ? 22.0 : 18.0;
        var positions = ComputeNodePositions(k, ActualWidth, ActualHeight, nodeRadius);

        // 1. Draw directed curved edges (skip self loops and very tiny weights < 0.05)
        for (var i = 0; i < k; i++)
        {
            for (var j = 0; j < k; j++)
            {
                if (i == j) continue;
                var prob = matrix[i][j];
                if (!double.IsFinite(prob) || prob < 0.05) continue;
                DrawDirectedArc(dc, positions[i], positions[j], nodeRadius, prob,
                    classes[i].Label, classes[j].Label, dpi);
            }
        }

        // 2. Draw node mini topomaps & labels
        for (var i = 0; i < k; i++)
        {
            var cls = classes[i];
            var center = positions[i];
            var ringColor = MicrostatePalette.GetStateColor(cls.Index, cls.ColorHex);
            _miniBitmaps.TryGetValue(cls.Index, out var bmp);
            MicrostateTopomapRenderer.DrawMiniTopomap(dc, center, nodeRadius, bmp, ringColor);

            var labelText = $"Microstate {cls.Label}";
            var ft = new FormattedText(labelText, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                new Typeface(new FontFamily("Segoe UI"), FontStyles.Normal, FontWeights.SemiBold, FontStretches.Normal),
                11, new SolidColorBrush(Color.FromRgb(30, 41, 59)), dpi);

            var labelPos = center.Y < ActualHeight * 0.35
                ? new Point(center.X - ft.Width / 2, center.Y - nodeRadius - ft.Height - 4)
                : center.Y > ActualHeight * 0.65
                    ? new Point(center.X - ft.Width / 2, center.Y + nodeRadius + 4)
                    : center.X < ActualWidth * 0.5
                        ? new Point(Math.Max(4, center.X - nodeRadius - ft.Width - 6), center.Y - ft.Height / 2)
                        : new Point(Math.Min(ActualWidth - ft.Width - 4, center.X + nodeRadius + 6), center.Y - ft.Height / 2);

            dc.DrawText(ft, labelPos);
        }
    }

    private static Point[] ComputeNodePositions(int k, double width, double height, double nodeRadius)
    {
        var cx = width * 0.5;
        var cy = height * 0.5;
        var rx = Math.Max(40, width * 0.5 - nodeRadius - 82);
        var ry = Math.Max(40, height * 0.5 - nodeRadius - 28);
        if (k == 4)
        {
            // Keep the four-state graph readable with a stable diamond layout.
            return
            [
                new Point(cx - rx, cy),
                new Point(cx, cy + ry),
                new Point(cx, cy - ry),
                new Point(cx + rx, cy),
            ];
        }

        var pts = new Point[k];
        for (var i = 0; i < k; i++)
        {
            var angle = -Math.PI / 2.0 + 2.0 * Math.PI * i / k;
            pts[i] = new Point(cx + rx * Math.Cos(angle), cy + ry * Math.Sin(angle));
        }
        return pts;
    }

    private static void DrawDirectedArc(
        DrawingContext dc,
        Point fromCenter,
        Point toCenter,
        double nodeRadius,
        double prob,
        string fromLabel,
        string toLabel,
        double dpi)
    {
        var delta = toCenter - fromCenter;
        var dist = delta.Length;
        if (dist <= nodeRadius * 2.2) return;

        var dir = delta / dist;
        var normal = new Vector(-dir.Y, dir.X);
        var curveOffset = Math.Min(30.0, dist * 0.16);
        var mid = new Point((fromCenter.X + toCenter.X) * 0.5, (fromCenter.Y + toCenter.Y) * 0.5) + normal * curveOffset;

        var startDir = mid - fromCenter;
        startDir.Normalize();
        var endDir = toCenter - mid;
        endDir.Normalize();

        var startPt = fromCenter + startDir * (nodeRadius + 3);
        var endPt = toCenter - endDir * (nodeRadius + 4);

        var alpha = (byte)Math.Clamp(Math.Round(100 + prob * 320), 100, 235);
        var strokeColor = Color.FromArgb(alpha, 71, 85, 105);
        var thickness = Math.Clamp(1.0 + prob * 7.5, 1.2, 4.8);
        var pen = new Pen(new SolidColorBrush(strokeColor), thickness);

        var geo = new StreamGeometry();
        using (var ctx = geo.Open())
        {
            ctx.BeginFigure(startPt, false, false);
            ctx.QuadraticBezierTo(mid, endPt, true, false);
        }
        geo.Freeze();
        dc.DrawGeometry(null, pen, geo);

        // Arrowhead at endPt
        var arrowLen = 7.0 + thickness * 0.6;
        var arrowNormal = new Vector(-endDir.Y, endDir.X);
        var tip = endPt;
        var left = tip - endDir * arrowLen + arrowNormal * (arrowLen * 0.45);
        var right = tip - endDir * arrowLen - arrowNormal * (arrowLen * 0.45);
        var arrowGeo = new StreamGeometry();
        using (var ctx = arrowGeo.Open())
        {
            ctx.BeginFigure(tip, true, true);
            ctx.LineTo(left, true, false);
            ctx.LineTo(right, true, false);
        }
        arrowGeo.Freeze();
        dc.DrawGeometry(new SolidColorBrush(strokeColor), null, arrowGeo);

        // Place badges near the source so crossing transition curves do not stack labels at the center.
        const double labelT = 0.25;
        var inverseLabelT = 1.0 - labelT;
        var labelAnchor = new Point(
            inverseLabelT * inverseLabelT * startPt.X
                + 2.0 * inverseLabelT * labelT * mid.X
                + labelT * labelT * endPt.X,
            inverseLabelT * inverseLabelT * startPt.Y
                + 2.0 * inverseLabelT * labelT * mid.Y
                + labelT * labelT * endPt.Y);
        var text = $"{fromLabel}→{toLabel}:{prob:F2}";
        var ft = new FormattedText(text, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
            new Typeface("Segoe UI"), 9.5, new SolidColorBrush(Color.FromRgb(30, 41, 59)), dpi);
        var box = new Rect(labelAnchor.X - ft.Width / 2 - 3, labelAnchor.Y - ft.Height / 2 - 1, ft.Width + 6, ft.Height + 2);
        dc.DrawRoundedRectangle(new SolidColorBrush(Color.FromArgb(225, 255, 255, 255)),
            new Pen(new SolidColorBrush(Color.FromRgb(226, 232, 240)), 0.8), box, 3, 3);
        dc.DrawText(ft, new Point(box.X + 3, box.Y + 1));
    }
}
