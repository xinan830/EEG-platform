using System.Windows;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Controls;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public sealed partial class HypnogramChartControl
{
    private readonly List<(double StartSec, double EndSec, int Level)> stageRuns = [];
    private readonly System.Windows.Threading.DispatcherTimer singleClick = new();
    private double pendingStart;

    private void RefreshViewport(IReadOnlyList<SleepStagingEpochDto>? previous)
    {
        CancelPointer();
        stageRuns.Clear();
        if (Epochs is { Count: > 0 } epochs)
        {
            foreach (var epoch in epochs)
            {
                var level = LevelIndex(epoch.Stage);
                if (stageRuns.Count > 0 && stageRuns[^1].Level == level &&
                    stageRuns[^1].EndSec == epoch.StartSeconds)
                    stageRuns[^1] = (stageRuns[^1].StartSec, epoch.EndSeconds, level);
                else
                    stageRuns.Add((epoch.StartSeconds, epoch.EndSeconds, level));
            }
            // Corrections replace the labels, but retain the same absolute clock.
            if (isZoomed && previous?.Count == epochs.Count && previous[^1].EndSeconds == TotalDurationSeconds())
            {
                NotifyViewport();
                return;
            }
        }
        ResetViewportInternal(notify: true);
    }

    private void CancelPointer()
    {
        singleClick.Stop();
        dragOrigin = null;
        hasDragged = false;
        if (IsMouseCaptured) ReleaseMouseCapture();
        ClearHover();
    }

    public void SetOverview()
    {
        CancelPointer();
        ResetViewportInternal(notify: true);
        InvalidateVisual();
    }

    public void SetZoomMinutes(double minutes)
    {
        var total = TotalDurationSeconds();
        if (total <= 0) return;
        if (!double.IsFinite(minutes) || minutes <= 0) return;
        CancelPointer();
        var span = Math.Max(MinSpanSeconds, minutes * 60.0);
        if (span >= total - 1.0)
        {
            SetOverview();
            return;
        }
        var center = Math.Clamp(CursorSeconds, 0, total);
        var start = Math.Clamp(center - span / 2.0, 0, Math.Max(0, total - span));
        viewStartSeconds = start;
        viewEndSeconds = Math.Min(total, start + span);
        isZoomed = true;
        activeZoomPresetMinutes = minutes;
        NotifyViewport();
        InvalidateVisual();
    }

    private void ResetViewportInternal(bool notify)
    {
        var total = TotalDurationSeconds();
        viewStartSeconds = 0;
        viewEndSeconds = total;
        isZoomed = false;
        activeZoomPresetMinutes = null;
        if (notify) NotifyViewport();
    }

    private double TotalDurationSeconds() => Epochs is { Count: > 0 } ep ? Math.Max(0, ep[^1].EndSeconds) : 0;

    private (double Start, double End) EffectiveRange()
    {
        var total = TotalDurationSeconds();
        if (total <= 0) return (0, 0);
        if (!isZoomed || viewEndSeconds <= viewStartSeconds) return (0, total);
        return (Math.Clamp(viewStartSeconds, 0, total), Math.Clamp(viewEndSeconds, 0, total));
    }

    private void NotifyViewport()
    {
        var (s, e) = EffectiveRange();
        ViewportChanged?.Invoke(isZoomed, activeZoomPresetMinutes, $"{FormatClock(s)} – {FormatClock(e)}");
    }

    protected override void OnMouseWheel(MouseWheelEventArgs e)
    {
        base.OnMouseWheel(e);
        var total = TotalDurationSeconds();
        var plotW = ActualWidth - MarginLeft - MarginRight;
        if (total <= 0 || plotW <= 10) return;

        CancelPointer();
        var (curStart, curEnd) = EffectiveRange();
        var curSpan = curEnd - curStart;
        var factor = e.Delta > 0 ? 0.75 : 4.0 / 3;
        var newSpan = Math.Clamp(curSpan * factor, Math.Min(MinSpanSeconds, total), total);
        if (newSpan >= total - 0.5)
        {
            SetOverview();
            e.Handled = true;
            return;
        }

        var pos = e.GetPosition(this);
        var frac = Math.Clamp((pos.X - MarginLeft) / plotW, 0, 1);
        var (newStart, newEnd, zoomed) = ReviewTimeViewportZoom.ComputeZoomedRange(
            0, total, curStart, curEnd, frac, factor, MinSpanSeconds);
        if (!zoomed)
        {
            SetOverview();
            e.Handled = true;
            return;
        }
        viewStartSeconds = newStart;
        viewEndSeconds = newEnd;
        isZoomed = true;
        activeZoomPresetMinutes = null;
        NotifyViewport();
        InvalidateVisual();
        e.Handled = true;
    }

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonDown(e);
        if (Epochs is not { Count: > 0 }) return;
        if (e.ClickCount == 2)
        {
            SetOverview();
            e.Handled = true;
            return;
        }
        var pos = e.GetPosition(this);
        if (pos.X < MarginLeft || pos.X > ActualWidth - MarginRight) return;
        dragOrigin = pos;
        hasDragged = false;
        var (s, end) = EffectiveRange();
        dragStartViewStart = s;
        dragStartViewEnd = end;
        if (isZoomed) CaptureMouse();
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        if (Epochs is not { Count: > 0 } epochs) { ClearHover(); return; }
        var plotW = ActualWidth - MarginLeft - MarginRight;
        if (plotW <= 4) { ClearHover(); return; }
        var pos = e.GetPosition(this);

        if (dragOrigin is Point origin && e.LeftButton == MouseButtonState.Pressed && isZoomed)
        {
            var dx = pos.X - origin.X;
            if (Math.Abs(dx) >= 4 || hasDragged)
            {
                hasDragged = true;
                var total = TotalDurationSeconds();
                var (newStart, newEnd) = ReviewTimeViewportZoom.ComputePannedRange(
                    0, total, dragStartViewStart, dragStartViewEnd, dx / plotW);
                viewStartSeconds = newStart;
                viewEndSeconds = newEnd;
                ClearHover();
                NotifyViewport();
                InvalidateVisual();
                return;
            }
        }

        if (pos.X < MarginLeft || pos.X > ActualWidth - MarginRight) { ClearHover(); return; }
        var (vStart, vEnd) = EffectiveRange();
        var sec = vStart + ((pos.X - MarginLeft) / plotW) * (vEnd - vStart);
        var idx = FindEpochIndex(epochs, Math.Min(sec, Math.BitDecrement(vEnd)));
        if (idx < 0) { ClearHover(); return; }
        var ep = epochs[idx];
        var label = ep.OriginalStage is { } ai ? $"人工 {ep.Stage} · AI {ai}" : $"AI {ep.Stage} · {ep.Confidence:P0}";
        ToolTip = $"#{ep.EpochIndex + 1} · {FormatClock(ep.StartSeconds)} – {FormatClock(ep.EndSeconds)}\n{label}（单击跳转 · 滚轮缩放）";
        if (hoverEpochIndex != idx || Math.Abs((hoverX ?? -1) - pos.X) > 2)
        {
            hoverX = pos.X;
            hoverEpochIndex = idx;
            InvalidateVisual();
        }
    }

    protected override void OnMouseLeftButtonUp(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonUp(e);
        if (IsMouseCaptured) ReleaseMouseCapture();
        var dragged = hasDragged;
        var origin = dragOrigin;
        dragOrigin = null;
        hasDragged = false;
        if (dragged || origin is null || Epochs is not { Count: > 0 } epochs) return;

        var plotW = ActualWidth - MarginLeft - MarginRight;
        if (plotW <= 4) return;
        var (vStart, vEnd) = EffectiveRange();
        var sec = vStart + Math.Clamp((e.GetPosition(this).X - MarginLeft) / plotW, 0, 1) * (vEnd - vStart);
        var idx = FindEpochIndex(epochs, Math.Min(sec, Math.BitDecrement(vEnd)));
        if (idx < 0) return;
        // Wait for the system double-click interval so a reset never seeks the EEG.
        singleClick.Stop();
        pendingStart = epochs[idx].StartSeconds;
        singleClick.Start();
    }

    protected override void OnMouseLeave(MouseEventArgs e)
    {
        base.OnMouseLeave(e);
        ClearHover();
    }

    private void ClearHover()
    {
        ToolTip = null;
        if (hoverX is not null || hoverEpochIndex != -1)
        {
            hoverX = null;
            hoverEpochIndex = -1;
            InvalidateVisual();
        }
    }
}
