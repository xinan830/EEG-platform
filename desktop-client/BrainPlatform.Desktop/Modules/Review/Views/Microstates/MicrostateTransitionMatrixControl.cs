using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Views.Microstates;

/// <summary>K x K microstate transition probability heatmap with hover expected comparison.</summary>
public sealed class MicrostateTransitionMatrixControl : FrameworkElement
{
    private const double HeaderSize = 24;
    private (int Row, int Col)? _hoverCell;

    public static readonly DependencyProperty ClassesProperty = DependencyProperty.Register(
        nameof(Classes), typeof(IReadOnlyList<MicrostateClassSummary>), typeof(MicrostateTransitionMatrixControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty MatrixProperty = DependencyProperty.Register(
        nameof(Matrix), typeof(IReadOnlyList<IReadOnlyList<double>>), typeof(MicrostateTransitionMatrixControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty ExpectedMatrixProperty = DependencyProperty.Register(
        nameof(ExpectedMatrix), typeof(IReadOnlyList<IReadOnlyList<double>>), typeof(MicrostateTransitionMatrixControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public IReadOnlyList<MicrostateClassSummary>? Classes
    {
        get => (IReadOnlyList<MicrostateClassSummary>?)GetValue(ClassesProperty);
        set => SetValue(ClassesProperty, value);
    }

    public IReadOnlyList<IReadOnlyList<double>>? Matrix
    {
        get => (IReadOnlyList<IReadOnlyList<double>>?)GetValue(MatrixProperty);
        set => SetValue(MatrixProperty, value);
    }

    public IReadOnlyList<IReadOnlyList<double>>? ExpectedMatrix
    {
        get => (IReadOnlyList<IReadOnlyList<double>>?)GetValue(ExpectedMatrixProperty);
        set => SetValue(ExpectedMatrixProperty, value);
    }

    public MicrostateTransitionMatrixControl()
    {
        MouseMove += OnMouseMove;
        MouseLeave += (_, _) => { _hoverCell = null; InvalidateVisual(); };
    }

    private (double OriginX, double OriginY, double CellSize, int K) ComputeGrid()
    {
        var k = Classes?.Count ?? 0;
        if (k <= 0) return (0, 0, 0, 0);
        var avail = Math.Max(40, Math.Min(ActualWidth - HeaderSize - 8, ActualHeight - HeaderSize - 8));
        var cell = avail / k;
        var total = HeaderSize + cell * k;
        var originX = Math.Max(4, (ActualWidth - total) / 2.0) + HeaderSize;
        var originY = Math.Max(4, (ActualHeight - total) / 2.0) + HeaderSize;
        return (originX, originY, cell, k);
    }

    private void OnMouseMove(object sender, MouseEventArgs e)
    {
        var (ox, oy, cell, k) = ComputeGrid();
        if (k <= 0 || cell <= 0) return;
        var pos = e.GetPosition(this);
        var col = (int)Math.Floor((pos.X - ox) / cell);
        var row = (int)Math.Floor((pos.Y - oy) / cell);
        var next = row >= 0 && row < k && col >= 0 && col < k ? (row, col) : ((int, int)?)null;
        if (next != _hoverCell)
        {
            _hoverCell = next;
            InvalidateVisual();
        }
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        var (ox, oy, cell, k) = ComputeGrid();
        if (k <= 0 || Matrix is null || Matrix.Count != k) return;
        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var classes = Classes!;

        var maxVal = 0.01;
        for (var i = 0; i < k; i++)
        {
            for (var j = 0; j < k; j++)
            {
                var v = Matrix[i][j];
                if (double.IsFinite(v) && v > maxVal) maxVal = v;
            }
        }

        for (var i = 0; i < k; i++)
        {
            var labelColor = MicrostatePalette.GetStateColor(classes[i].Index, classes[i].ColorHex);
            DrawCenteredText(dc, classes[i].Label, new Rect(ox - HeaderSize, oy + i * cell, HeaderSize, cell), 11, labelColor, FontWeights.Bold, dpi);
            DrawCenteredText(dc, classes[i].Label, new Rect(ox + i * cell, oy - HeaderSize, cell, HeaderSize), 11, labelColor, FontWeights.Bold, dpi);

            for (var j = 0; j < k; j++)
            {
                var val = Matrix[i][j];
                var norm = Math.Clamp(val / maxVal, 0.0, 1.0);
                var bg = InterpolateHeat(norm);
                var rect = new Rect(ox + j * cell, oy + i * cell, cell, cell);
                var borderColor = _hoverCell == (i, j) ? Color.FromRgb(15, 23, 42) : Color.FromRgb(226, 232, 240);
                var borderWidth = _hoverCell == (i, j) ? 1.6 : 0.8;
                dc.DrawRectangle(new SolidColorBrush(bg), new Pen(new SolidColorBrush(borderColor), borderWidth), rect);

                var fg = norm > 0.62 ? Colors.White : Color.FromRgb(30, 41, 59);
                DrawCenteredText(dc, $"{val:F2}", rect, k <= 5 ? 10.5 : 9.5, fg, FontWeights.SemiBold, dpi);
            }
        }

        if (_hoverCell is var (hr, hc) && ExpectedMatrix is { } exp && hr < exp.Count && hc < exp[hr].Count)
        {
            var obs = Matrix[hr][hc];
            var expVal = exp[hr][hc];
            var tip = $"{classes[hr].Label} → {classes[hc].Label}: 观测 {obs:F3} / 期望 {expVal:F3}";
            var ft = new FormattedText(tip, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                new Typeface("Segoe UI"), 9.5, new SolidColorBrush(Color.FromRgb(15, 23, 42)), dpi);
            var box = new Rect(4, ActualHeight - ft.Height - 6, ft.Width + 10, ft.Height + 4);
            dc.DrawRoundedRectangle(new SolidColorBrush(Color.FromArgb(238, 255, 255, 255)),
                new Pen(new SolidColorBrush(Color.FromRgb(148, 163, 184)), 0.8), box, 3, 3);
            dc.DrawText(ft, new Point(box.X + 5, box.Y + 2));
        }
    }

    private static Color InterpolateHeat(double t)
    {
        // Clean light-sky -> royal-blue -> warm-coral ramp
        if (t < 0.5)
        {
            var r = t / 0.5;
            return Color.FromRgb(
                (byte)Math.Round(241 + (147 - 241) * r),
                (byte)Math.Round(245 + (197 - 245) * r),
                (byte)Math.Round(249 + (253 - 249) * r));
        }
        var r2 = (t - 0.5) / 0.5;
        return Color.FromRgb(
            (byte)Math.Round(147 + (225 - 147) * r2),
            (byte)Math.Round(197 + (75 - 197) * r2),
            (byte)Math.Round(253 + (75 - 253) * r2));
    }

    private static void DrawCenteredText(
        DrawingContext dc,
        string text,
        Rect rect,
        double fontSize,
        Color color,
        FontWeight weight,
        double dpi)
    {
        var ft = new FormattedText(text, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
            new Typeface(new FontFamily("Segoe UI"), FontStyles.Normal, weight, FontStretches.Normal),
            fontSize, new SolidColorBrush(color), dpi);
        dc.DrawText(ft, new Point(rect.X + (rect.Width - ft.Width) / 2.0, rect.Y + (rect.Height - ft.Height) / 2.0));
    }
}
