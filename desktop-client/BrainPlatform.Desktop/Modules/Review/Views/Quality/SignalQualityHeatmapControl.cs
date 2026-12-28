using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Views.Quality;

/// <summary>True 2D Channel x Time-Window signal quality matrix heatmap with hover tooltip and click-to-seek.</summary>
public sealed class SignalQualityHeatmapControl : FrameworkElement
{
    public static readonly DependencyProperty CellsProperty = DependencyProperty.Register(
        nameof(Cells), typeof(IReadOnlyList<SignalQualityHeatmapCell>), typeof(SignalQualityHeatmapControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsMeasure | FrameworkPropertyMetadataOptions.AffectsRender));
    public static readonly DependencyProperty ChannelsProperty = DependencyProperty.Register(
        nameof(Channels), typeof(IReadOnlyList<string>), typeof(SignalQualityHeatmapControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsMeasure | FrameworkPropertyMetadataOptions.AffectsRender));
    public static readonly DependencyProperty RangeStartSProperty = DependencyProperty.Register(
        nameof(RangeStartS), typeof(double), typeof(SignalQualityHeatmapControl),
        new FrameworkPropertyMetadata(0.0, FrameworkPropertyMetadataOptions.AffectsRender));
    public static readonly DependencyProperty RangeEndSProperty = DependencyProperty.Register(
        nameof(RangeEndS), typeof(double), typeof(SignalQualityHeatmapControl),
        new FrameworkPropertyMetadata(0.0, FrameworkPropertyMetadataOptions.AffectsRender));
    public static readonly DependencyProperty HighlightedChannelProperty = DependencyProperty.Register(
        nameof(HighlightedChannel), typeof(string), typeof(SignalQualityHeatmapControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));
    public static readonly DependencyProperty RevisionProperty = DependencyProperty.Register(
        nameof(Revision), typeof(int), typeof(SignalQualityHeatmapControl),
        new FrameworkPropertyMetadata(0, FrameworkPropertyMetadataOptions.AffectsMeasure | FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty SelectionProperty = DependencyProperty.Register(
        nameof(Selection), typeof(SignalQualityHeatmapCell), typeof(SignalQualityHeatmapControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));
    public SignalQualityHeatmapCell? Selection { get => (SignalQualityHeatmapCell?)GetValue(SelectionProperty); set => SetValue(SelectionProperty, value); }

    private const double LabelColumnWidth = 76.0;
    private const double TimeAxisHeight = 22.0;
    private const double RowHeight = 22.0;
    private const double MinCellWidth = 5.0;
    private const double CellGap = 1.5;
    private const double RightPadding = 10.0;

    private static readonly Dictionary<string, SolidColorBrush> BrushCache = new(StringComparer.OrdinalIgnoreCase);
    private static readonly SolidColorBrush LabelBrush = Freeze(new SolidColorBrush(Color.FromRgb(51, 65, 85)));
    private static readonly SolidColorBrush ActiveLabelBrush = Freeze(new SolidColorBrush(Color.FromRgb(29, 78, 216)));
    private static readonly SolidColorBrush AxisTextBrush = Freeze(new SolidColorBrush(Color.FromRgb(100, 116, 139)));
    private static readonly SolidColorBrush HighlightRowBrush = Freeze(new SolidColorBrush(Color.FromRgb(239, 246, 255)));
    private static readonly Pen AxisLinePen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(226, 232, 240))), 1.0));
    private static readonly Pen HoverPen = Freeze(new Pen(Freeze(new SolidColorBrush(Color.FromRgb(15, 23, 42))), 1.5));
    private static readonly Typeface NormalTypeface = new("Microsoft YaHei UI");
    private static readonly Typeface BoldTypeface = new(new FontFamily("Microsoft YaHei UI"), FontStyles.Normal, FontWeights.SemiBold, FontStretches.Normal);

    private SignalQualityHeatmapCell? hoveredCell;
    private int cachedRevision = -1;
    private int cachedWindowCount;
    private Dictionary<(int Row, int Col), SignalQualityHeatmapCell> cellLookup = new();

    public IReadOnlyList<SignalQualityHeatmapCell>? Cells { get => (IReadOnlyList<SignalQualityHeatmapCell>?)GetValue(CellsProperty); set => SetValue(CellsProperty, value); }
    public IReadOnlyList<string>? Channels { get => (IReadOnlyList<string>?)GetValue(ChannelsProperty); set => SetValue(ChannelsProperty, value); }
    public double RangeStartS { get => (double)GetValue(RangeStartSProperty); set => SetValue(RangeStartSProperty, value); }
    public double RangeEndS { get => (double)GetValue(RangeEndSProperty); set => SetValue(RangeEndSProperty, value); }
    public string? HighlightedChannel { get => (string?)GetValue(HighlightedChannelProperty); set => SetValue(HighlightedChannelProperty, value); }
    public int Revision { get => (int)GetValue(RevisionProperty); set => SetValue(RevisionProperty, value); }

    public event Action<SignalQualityHeatmapCell>? CellClicked;

    protected override Size MeasureOverride(Size availableSize)
    {
        EnsureIndex();
        var channelCount = Math.Max(1, Channels?.Count ?? 0);
        var windowCount = Math.Max(1, cachedWindowCount);
        var minWidth = LabelColumnWidth + windowCount * MinCellWidth + RightPadding;
        var width = double.IsFinite(availableSize.Width) ? Math.Max(availableSize.Width, minWidth) : LabelColumnWidth + windowCount * 8.0 + RightPadding;
        var height = TimeAxisHeight + channelCount * RowHeight + 8.0;
        return new Size(width, height);
    }

    protected override void OnRender(DrawingContext dc)
    {
        EnsureIndex();
        var width = ActualWidth;
        var height = ActualHeight;
        dc.DrawRectangle(Brushes.White, null, new Rect(0, 0, width, height));

        var channels = Channels;
        if (channels is null || channels.Count == 0 || cachedWindowCount == 0) return;

        var plotWidth = Math.Max(1.0, width - LabelColumnWidth - RightPadding);
        var cellDrawH = Math.Max(6.0, RowHeight - 5.0);
        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;

        // Time axis baseline and ticks
        dc.DrawLine(AxisLinePen, new Point(LabelColumnWidth, TimeAxisHeight - 2), new Point(LabelColumnWidth + plotWidth, TimeAxisHeight - 2));
        var startS = RangeStartS;
        var endS = RangeEndS > startS ? RangeEndS : startS + cachedWindowCount * 2.0;
        var tickCount = Math.Clamp((int)(plotWidth / 85.0), 2, 2000);
        for (var i = 0; i <= tickCount; i++)
        {
            var frac = i / (double)tickCount;
            var sec = startS + (endS - startS) * frac;
            var x = LabelColumnWidth + plotWidth * frac;
            var label = CreateText(string.Create(CultureInfo.InvariantCulture, $"{sec:0.##}s"), 10, AxisTextBrush, false, dpi);
            var textX = i == tickCount ? x - label.Width : i == 0 ? x : x - label.Width * 0.5;
            dc.DrawText(label, new Point(Math.Max(LabelColumnWidth, textX), 3));
        }

        // Rows, channel labels, and heatmap tiles
        for (var r = 0; r < channels.Count; r++)
        {
            var ch = channels[r];
            var rowY = TimeAxisHeight + r * RowHeight;
            var isHighlighted = string.Equals(ch, HighlightedChannel, StringComparison.Ordinal) ||
                                (hoveredCell is not null && string.Equals(ch, hoveredCell.Channel, StringComparison.Ordinal));
            if (isHighlighted)
                dc.DrawRectangle(HighlightRowBrush, null, new Rect(0, rowY, width, RowHeight));

            var text = CreateText(ch, 10.5, isHighlighted ? ActiveLabelBrush : LabelBrush, isHighlighted, dpi);
            dc.DrawText(text, new Point(Math.Max(2, LabelColumnWidth - text.Width - 8), rowY + (RowHeight - text.Height) * 0.5));

            for (var c = 0; c < cachedWindowCount; c++)
            {
                if (!cellLookup.TryGetValue((r, c), out var cell)) continue;
                var (left, right) = Bounds(r, c, cell);
                var scale = plotWidth / (endS - startS);
                var rect = new Rect(LabelColumnWidth + (left - startS) * scale, rowY + 2.5,
                    Math.Max(0, (right - left) * scale - CellGap), cellDrawH);
                dc.DrawRoundedRectangle(GetFrozenBrush(cell.FillHex), null, rect, 2.0, 2.0);
                if (ReferenceEquals(cell, hoveredCell) || ReferenceEquals(cell, Selection))
                    dc.DrawRoundedRectangle(null, HoverPen, rect, 2.0, 2.0);
            }
        }
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        var hit = HitTestCell(e.GetPosition(this));
        if (ReferenceEquals(hit, hoveredCell)) return;
        hoveredCell = hit;
        Cursor = hit is not null ? Cursors.Hand : Cursors.Arrow;
        ToolTip = hit?.Tooltip;
        InvalidateVisual();
    }

    protected override void OnMouseLeave(MouseEventArgs e)
    {
        base.OnMouseLeave(e);
        if (hoveredCell is null) return;
        hoveredCell = null;
        Cursor = Cursors.Arrow;
        ToolTip = null;
        InvalidateVisual();
    }

    protected override void OnMouseLeftButtonUp(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonUp(e);
        if (HitTestCell(e.GetPosition(this)) is { } cell)
            CellClicked?.Invoke(cell);
    }

    private SignalQualityHeatmapCell? HitTestCell(Point p)
    {
        EnsureIndex();
        if (Channels is not { Count: > 0 } channels || cachedWindowCount <= 0) return null;
        if (p.X < LabelColumnWidth || p.Y < TimeAxisHeight) return null;
        var row = (int)((p.Y - TimeAxisHeight) / RowHeight);
        var plotWidth = Math.Max(1.0, ActualWidth - LabelColumnWidth - RightPadding);
        if (row < 0 || row >= channels.Count || RangeEndS <= RangeStartS) return null;
        var time = RangeStartS + (p.X - LabelColumnWidth) / plotWidth * (RangeEndS - RangeStartS);
        return CellAt(row, time);
    }

    internal SignalQualityHeatmapCell? CellAt(int row, double time)
    {
        EnsureIndex();
        int low = 0, high = cachedWindowCount - 1;
        while (low <= high)
        {
            var mid = low + (high - low) / 2;
            if (!cellLookup.TryGetValue((row, mid), out var cell)) return null;
            var (left, right) = Bounds(row, mid, cell);
            if (time < left) high = mid - 1;
            else if (time >= right) low = mid + 1;
            else return cell;
        }
        return null;
    }

    // Split overlaps halfway between actual window centres. Leave uncovered tails blank.
    private (double, double) Bounds(int row, int col, SignalQualityHeatmapCell cell)
    {
        static double Middle(SignalQualityHeatmapCell a, SignalQualityHeatmapCell b) =>
            (a.StartS + a.EndS + b.StartS + b.EndS) / 4;
        var start = cell.StartS;
        var end = cell.EndS;
        if (cellLookup.TryGetValue((row, col - 1), out var prev)) start = Math.Max(start, Middle(prev, cell));
        if (cellLookup.TryGetValue((row, col + 1), out var next)) end = Math.Min(end, Middle(cell, next));
        return (start, end);
    }

    private IReadOnlyList<SignalQualityHeatmapCell>? cachedCells;
    private IReadOnlyList<string>? cachedChannels;
    private void EnsureIndex()
    {
        if (cachedRevision == Revision && cachedCells == Cells && cachedChannels == Channels) return;
        cachedCells = Cells;
        cachedChannels = Channels;
        cachedRevision = Revision;
        hoveredCell = null;
        var lookup = new Dictionary<(int, int), SignalQualityHeatmapCell>();
        var channels = Channels;
        var cells = Cells;
        var maxWin = -1;
        if (channels is { Count: > 0 } && cells is { Count: > 0 })
        {
            var rowByChannel = new Dictionary<string, int>(StringComparer.Ordinal);
            for (var i = 0; i < channels.Count; i++) rowByChannel[channels[i]] = i;
            foreach (var cell in cells)
            {
                if (!rowByChannel.TryGetValue(cell.Channel, out var row)) continue;
                var col = Math.Max(0, cell.WindowIndex);
                lookup[(row, col)] = cell;
                if (col > maxWin) maxWin = col;
            }
        }
        cellLookup = lookup;
        cachedWindowCount = maxWin + 1;
    }

    private static FormattedText CreateText(string text, double size, Brush brush, bool bold, double dpi) =>
        new(text, CultureInfo.InvariantCulture, FlowDirection.LeftToRight, bold ? BoldTypeface : NormalTypeface, size, brush, dpi);

    private static SolidColorBrush GetFrozenBrush(string hex)
    {
        if (BrushCache.TryGetValue(hex, out var cached)) return cached;
        var color = (Color)ColorConverter.ConvertFromString(hex);
        var brush = Freeze(new SolidColorBrush(color));
        BrushCache[hex] = brush;
        return brush;
    }

    private static T Freeze<T>(T freezable) where T : Freezable
    {
        if (freezable.CanFreeze) freezable.Freeze();
        return freezable;
    }
}
