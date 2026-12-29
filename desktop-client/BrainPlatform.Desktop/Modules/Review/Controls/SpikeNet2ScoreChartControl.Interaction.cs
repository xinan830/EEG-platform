using System.Windows;
using System.Windows.Input;

namespace BrainPlatform.Desktop.Modules.Review.Controls;

public sealed partial class SpikeNet2ScoreChartControl
{
    private Point? dragOrigin;
    private double dragStartViewStart;
    private double dragStartViewEnd;
    private bool hasDragged;

    public void ResetZoom()
    {
        CancelPointer();
        var (fullStart, fullEnd) = ResolveFullRange();
        zoom.Reset(fullStart, fullEnd);
        NotifyViewport();
        InvalidateVisual();
    }

    private void CancelPointer()
    {
        dragOrigin = null;
        hasDragged = false;
        if (IsMouseCaptured) ReleaseMouseCapture();
        ToolTip = null;
    }

    private void NotifyViewport()
    {
        var (fullStart, fullEnd) = ResolveFullRange();
        var (s, e) = zoom.EffectiveRange(fullStart, fullEnd);
        var span = Math.Max(0.0, e - s);
        var label = $"{FormatTick(s, span)} – {FormatTick(e, span)}";
        ViewportChanged?.Invoke(zoom.IsZoomed, label);
    }

    protected override void OnMouseWheel(MouseWheelEventArgs e)
    {
        base.OnMouseWheel(e);
        var (fullStart, fullEnd) = ResolveFullRange();
        var plotW = ActualWidth - PadLeft - PadRight;
        if (fullEnd <= fullStart || plotW <= 10) return;

        CancelPointer();
        var pos = e.GetPosition(this);
        var frac = Math.Clamp((pos.X - PadLeft) / plotW, 0.0, 1.0);
        var factor = e.Delta > 0 ? 0.75 : 4.0 / 3.0;
        var minSpan = Math.Min(1.0, fullEnd - fullStart);
        if (zoom.ZoomAt(fullStart, fullEnd, frac, factor, minSpan))
        {
            NotifyViewport();
            InvalidateVisual();
        }
        e.Handled = true;
    }

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonDown(e);
        if (e.ClickCount == 2)
        {
            ResetZoom();
            e.Handled = true;
            return;
        }
        var plotW = ActualWidth - PadLeft - PadRight;
        var pos = e.GetPosition(this);
        if (pos.X < PadLeft || pos.X > PadLeft + plotW) return;

        dragOrigin = pos;
        hasDragged = false;
        var (fullStart, fullEnd) = ResolveFullRange();
        var (s, end) = zoom.EffectiveRange(fullStart, fullEnd);
        dragStartViewStart = s;
        dragStartViewEnd = end;
        if (zoom.IsZoomed) CaptureMouse();
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        var plotW = ActualWidth - PadLeft - PadRight;
        if (plotW <= 4) { ToolTip = null; return; }
        var pos = e.GetPosition(this);

        if (dragOrigin is Point origin && e.LeftButton == MouseButtonState.Pressed && zoom.IsZoomed)
        {
            var dx = pos.X - origin.X;
            if (Math.Abs(dx) >= 4 || hasDragged)
            {
                hasDragged = true;
                var (fullStart, fullEnd) = ResolveFullRange();
                if (zoom.PanFrom(fullStart, fullEnd, dragStartViewStart, dragStartViewEnd, dx / plotW))
                {
                    NotifyViewport();
                    InvalidateVisual();
                }
                ToolTip = null;
                return;
            }
        }

        if (pos.X < PadLeft || pos.X > PadLeft + plotW) { ToolTip = null; return; }
        var (fs, fe) = ResolveFullRange();
        var (vs, ve) = zoom.EffectiveRange(fs, fe);
        var sec = vs + Math.Clamp((pos.X - PadLeft) / plotW, 0.0, 1.0) * (ve - vs);
        var scoreNote = FindScoreSummaryAt(sec);
        ToolTip = $"{FormatTick(sec, Math.Max(0.0, ve - vs))}{scoreNote}\n单击跳转 · 滚轮缩放 · 双击复位";
    }

    protected override void OnMouseLeftButtonUp(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonUp(e);
        if (IsMouseCaptured) ReleaseMouseCapture();
        var dragged = hasDragged;
        var origin = dragOrigin;
        dragOrigin = null;
        hasDragged = false;
        if (dragged || origin is null) return;

        var plotW = ActualWidth - PadLeft - PadRight;
        if (plotW <= 4) return;
        var (fs, fe) = ResolveFullRange();
        var (vs, ve) = zoom.EffectiveRange(fs, fe);
        if (ve <= vs) return;
        var ratio = Math.Clamp((e.GetPosition(this).X - PadLeft) / plotW, 0.0, 1.0);
        SeekRequested?.Invoke(vs + ratio * (ve - vs));
    }

    protected override void OnMouseLeave(MouseEventArgs e)
    {
        base.OnMouseLeave(e);
        ToolTip = null;
    }

    private string FindScoreSummaryAt(double seconds)
    {
        var scores = Scores;
        if (scores is not { Count: > 0 }) return string.Empty;
        var right = LowerBoundCenter(scores, seconds);
        var before = scores[Math.Max(0, right - 1)];
        var after = scores[Math.Min(scores.Count - 1, right)];
        var midpoint = (before.StartSeconds + before.EndSeconds + after.StartSeconds + after.EndSeconds) * 0.25;
        var best = seconds <= midpoint ? before : after;
        if (!best.IsValid || !best.Score.HasValue) return " · 无效/排除";
        return best.Score.Value < 0.01 ? $" · 评分 {best.Score.Value:F6}" : $" · 评分 {best.Score.Value:F4}";
    }
}
