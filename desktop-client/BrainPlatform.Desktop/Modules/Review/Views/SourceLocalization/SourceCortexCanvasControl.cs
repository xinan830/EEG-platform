using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Views.SourceLocalization;

public sealed class SourceCortexCanvasControl : FrameworkElement
{
    public static readonly DependencyProperty SurfaceGeometryProperty = DependencyProperty.Register(
        nameof(SurfaceGeometry), typeof(SourceSurfaceGeometry), typeof(SourceCortexCanvasControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty ResponseProperty = DependencyProperty.Register(
        nameof(Response), typeof(SourceLocalizationResponse), typeof(SourceCortexCanvasControl),
        new FrameworkPropertyMetadata(null, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty ActiveFrameIndexProperty = DependencyProperty.Register(
        nameof(ActiveFrameIndex), typeof(int), typeof(SourceCortexCanvasControl),
        new FrameworkPropertyMetadata(-1, FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty GateStatusMessageProperty = DependencyProperty.Register(
        nameof(GateStatusMessage), typeof(string), typeof(SourceCortexCanvasControl),
        new FrameworkPropertyMetadata("等待检查标准模板源定位门禁…", FrameworkPropertyMetadataOptions.AffectsRender));

    public static readonly DependencyProperty CompatibilityErrorProperty = DependencyProperty.Register(
        nameof(CompatibilityError), typeof(string), typeof(SourceCortexCanvasControl),
        new FrameworkPropertyMetadata(string.Empty, FrameworkPropertyMetadataOptions.AffectsRender));

    private double yaw = 0.65;
    private double pitch = 0.35;
    private Point? dragStart;

    public SourceSurfaceGeometry? SurfaceGeometry
    {
        get => (SourceSurfaceGeometry?)GetValue(SurfaceGeometryProperty);
        set => SetValue(SurfaceGeometryProperty, value);
    }

    public SourceLocalizationResponse? Response
    {
        get => (SourceLocalizationResponse?)GetValue(ResponseProperty);
        set => SetValue(ResponseProperty, value);
    }

    public int ActiveFrameIndex
    {
        get => (int)GetValue(ActiveFrameIndexProperty);
        set => SetValue(ActiveFrameIndexProperty, value);
    }

    public string GateStatusMessage
    {
        get => (string)GetValue(GateStatusMessageProperty);
        set => SetValue(GateStatusMessageProperty, value);
    }

    public string CompatibilityError
    {
        get => (string)GetValue(CompatibilityErrorProperty);
        set => SetValue(CompatibilityErrorProperty, value);
    }

    internal bool LastPeakVisible { get; private set; }

    internal void SetCameraAngles(double newYaw, double newPitch)
    {
        yaw = newYaw;
        pitch = Math.Clamp(newPitch, -1.45, 1.45);
        InvalidateVisual();
    }

    internal static (byte R, byte G, byte B) SampleCortexColor(double norm, double ao = 1.0) =>
        EvalCortexColor(norm, ao);

    internal static bool TryDecodeScores(string b64, int expectedCount, out float[] scores, out string error)
    {
        scores = [];
        error = string.Empty;
        byte[] rawBytes;
        try
        {
            rawBytes = Convert.FromBase64String(b64);
        }
        catch (FormatException)
        {
            error = "皮层估计数组 Base64 编码无效，拒绝绘制。";
            return false;
        }
        if (rawBytes.Length != expectedCount * 4)
        {
            error = "皮层顶点数组长度与 fsaverage 不一致，拒绝绘制。";
            return false;
        }
        scores = new float[expectedCount];
        Buffer.BlockCopy(rawBytes, 0, scores, 0, rawBytes.Length);
        foreach (var s in scores)
        {
            if (!float.IsFinite(s))
            {
                error = "皮层估计数组包含 NaN 或无穷值，拒绝绘制。";
                scores = [];
                return false;
            }
        }
        return true;
    }

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonDown(e);
        if (e.ClickCount == 2)
        {
            yaw = 0.65;
            pitch = 0.35;
            InvalidateVisual();
            return;
        }
        dragStart = e.GetPosition(this);
        CaptureMouse();
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        if (dragStart is not { } start || e.LeftButton != MouseButtonState.Pressed) return;
        var pos = e.GetPosition(this);
        yaw += (pos.X - start.X) * 0.01;
        pitch = Math.Clamp(pitch + (pos.Y - start.Y) * 0.01, -1.45, 1.45);
        dragStart = pos;
        InvalidateVisual();
    }

    protected override void OnMouseLeftButtonUp(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonUp(e);
        dragStart = null;
        if (IsMouseCaptured) ReleaseMouseCapture();
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        LastPeakVisible = false;
        var bounds = new Rect(0, 0, ActualWidth, ActualHeight);
        dc.DrawRectangle(new SolidColorBrush(Color.FromRgb(248, 250, 252)), null, bounds);
        if (ActualWidth < 80 || ActualHeight < 80) return;

        if (!string.IsNullOrWhiteSpace(CompatibilityError))
        {
            DrawCenterNotice(dc, CompatibilityError, Color.FromRgb(185, 28, 28));
            return;
        }

        if (Response is null || !Response.Available)
        {
            DrawCenterNotice(dc, GateStatusMessage, Color.FromRgb(71, 85, 105));
            return;
        }

        var (ok, reason) = SourceSurfaceCompatibility.ValidateResponse(SurfaceGeometry, Response);
        if (!ok || SurfaceGeometry is null)
        {
            DrawCenterNotice(dc, reason, Color.FromRgb(185, 28, 28));
            return;
        }

        string? b64 = Response.SummaryValuesF32B64;
        string? peakHemi = Response.PeakHemi;
        int? peakVert = Response.PeakVertexIndex;
        if (ActiveFrameIndex >= 0 && ActiveFrameIndex < Response.Frames.Count)
        {
            var frame = Response.Frames[ActiveFrameIndex];
            if (!frame.Available || string.IsNullOrWhiteSpace(frame.ValuesF32B64))
            {
                DrawCenterNotice(dc, "该时刻位于坏段或非有限样本间隙，已保持不可用（无零值填充）。", Color.FromRgb(180, 83, 9));
                return;
            }
            b64 = frame.ValuesF32B64;
            peakHemi = frame.PeakHemi;
            peakVert = frame.PeakVertexIndex;
        }

        if (string.IsNullOrWhiteSpace(b64))
        {
            DrawCenterNotice(dc, "暂无有效皮层估计数组。", Color.FromRgb(71, 85, 105));
            return;
        }

        if (!TryDecodeScores(b64, SurfaceGeometry.VertexCount, out var scores, out var decodeError))
        {
            DrawCenterNotice(dc, decodeError, Color.FromRgb(185, 28, 28));
            return;
        }

        var maxScore = 1e-6;
        foreach (var s in scores)
            if (s > maxScore) maxScore = s;

        var plotRect = new Rect(10, 8, Math.Max(40, ActualWidth - 96), Math.Max(40, ActualHeight - 34));
        var bmp = RenderCortexBitmap(SurfaceGeometry, scores, maxScore, (int)plotRect.Width, (int)plotRect.Height,
            peakHemi, peakVert, out var peakScreen, out var peakVisible);
        LastPeakVisible = peakVisible;
        dc.DrawImage(bmp, plotRect);

        if (peakScreen is { } pt && peakVisible)
        {
            var center = new Point(plotRect.Left + pt.X, plotRect.Top + pt.Y);
            dc.DrawEllipse(null, new Pen(Brushes.White, 2.5), center, 7, 7);
            dc.DrawEllipse(null, new Pen(new SolidColorBrush(Color.FromRgb(220, 38, 38)), 1.6), center, 7, 7);
        }

        DrawColorbar(dc, plotRect.Right + 10, plotRect.Top + 14, Math.Max(60, plotRect.Height - 28), maxScore);

        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var backNote = (peakScreen.HasValue && !peakVisible) ? " · 峰值在背面" : string.Empty;
        var notice = new FormattedText($"标准模板估计，非个体 MRI 定位 · 点云表面 · 拖拽旋转/双击重置{backNote}",
            CultureInfo.CurrentUICulture, FlowDirection.LeftToRight, new Typeface("Segoe UI"), 9.5,
            new SolidColorBrush(Color.FromRgb(100, 116, 139)), dpi);
        dc.DrawText(notice, new Point(12, ActualHeight - notice.Height - 6));
    }

    private WriteableBitmap RenderCortexBitmap(
        SourceSurfaceGeometry geom, float[] scores, double maxScore, int w, int h,
        string? peakHemi, int? peakVert, out Point? peakScreen, out bool peakVisible)
    {
        peakScreen = null;
        peakVisible = false;
        var bmp = new WriteableBitmap(w, h, 96, 96, PixelFormats.Bgra32, null);
        var pixels = new byte[w * h * 4];
        var zbuf = new float[w * h];
        Array.Fill(zbuf, float.NegativeInfinity);

        var verts = geom.Vertices;
        var sulc = geom.Sulc;
        var n = geom.VertexCount;

        float minX = float.MaxValue, maxX = float.MinValue, minY = float.MaxValue, maxY = float.MinValue, minZ = float.MaxValue, maxZ = float.MinValue;
        for (var i = 0; i < n; i++)
        {
            var x = verts[i * 3]; var y = verts[i * 3 + 1]; var z = verts[i * 3 + 2];
            if (x < minX) minX = x; if (x > maxX) maxX = x;
            if (y < minY) minY = y; if (y > maxY) maxY = y;
            if (z < minZ) minZ = z; if (z > maxZ) maxZ = z;
        }
        var cx = (minX + maxX) * 0.5f; var cy = (minY + maxY) * 0.5f; var cz = (minZ + maxZ) * 0.5f;
        var span = MathF.Max(0.001f, MathF.Max(maxX - minX, MathF.Max(maxY - minY, maxZ - minZ)));
        var scale = (float)(Math.Min(w, h) * 0.80 / span);

        float cyaw = (float)Math.Cos(yaw), syaw = (float)Math.Sin(yaw);
        float cp = (float)Math.Cos(pitch), sp = (float)Math.Sin(pitch);
        int peakGlobal = (peakHemi == "rh" && peakVert.HasValue)
            ? geom.LhVertexCount + peakVert.Value
            : (peakVert ?? -1);
        int peakSx = -1, peakSy = -1;
        float peakRz = float.NegativeInfinity;

        for (var i = 0; i < n; i++)
        {
            var vx = verts[i * 3] - cx; var vy = verts[i * 3 + 1] - cy; var vz = verts[i * 3 + 2] - cz;
            var rx = vx * cyaw + vz * syaw;
            var rz0 = -vx * syaw + vz * cyaw;
            var ry = vy * cp - rz0 * sp;
            var rz = vy * sp + rz0 * cp;

            var sx = (int)MathF.Round(w * 0.5f + rx * scale);
            var sy = (int)MathF.Round(h * 0.5f - ry * scale);
            if (i == peakGlobal)
            {
                peakScreen = new Point(sx, sy);
                peakSx = sx;
                peakSy = sy;
                peakRz = rz;
            }

            var sVal = i < sulc.Length ? sulc[i] : 0f;
            var ao = 0.84 + 0.16 * Math.Clamp(sVal, -1.0, 1.0);
            var norm = Math.Clamp(scores[i] / maxScore, 0.0, 1.0);
            var (r, g, b) = EvalCortexColor(norm, ao);

            for (var dy = -1; dy <= 1; dy++)
            {
                var py = sy + dy;
                if ((uint)py >= (uint)h) continue;
                for (var dx = -1; dx <= 1; dx++)
                {
                    var px = sx + dx;
                    if ((uint)px >= (uint)w) continue;
                    var idx = py * w + px;
                    if (rz >= zbuf[idx])
                    {
                        zbuf[idx] = rz;
                        var off = idx * 4;
                        pixels[off] = b; pixels[off + 1] = g; pixels[off + 2] = r; pixels[off + 3] = 255;
                    }
                }
            }
        }

        if (peakScreen.HasValue && (uint)peakSx < (uint)w && (uint)peakSy < (uint)h)
        {
            var zTol = span * 0.015f;
            peakVisible = peakRz >= zbuf[peakSy * w + peakSx] - zTol;
        }

        bmp.WritePixels(new Int32Rect(0, 0, w, h), pixels, w * 4, 0);
        return bmp;
    }

    private static (byte R, byte G, byte B) EvalCortexColor(double norm, double ao)
    {
        double r = 188 * ao, g = 198 * ao, b = 212 * ao;
        if (norm > 0.16)
        {
            var t = Math.Clamp((norm - 0.16) / 0.84, 0.0, 1.0);
            var blend = Math.Pow(t, 0.62);
            var (hr, hg, hb) = EvalInferno(0.35 + 0.65 * t);
            r = r * (1 - blend) + hr * (0.92 + 0.08 * ao) * blend;
            g = g * (1 - blend) + hg * (0.92 + 0.08 * ao) * blend;
            b = b * (1 - blend) + hb * (0.92 + 0.08 * ao) * blend;
        }
        return ((byte)Math.Clamp(Math.Round(r), 0, 255),
                (byte)Math.Clamp(Math.Round(g), 0, 255),
                (byte)Math.Clamp(Math.Round(b), 0, 255));
    }

    private static (double R, double G, double B) EvalInferno(double t)
    {
        t = Math.Clamp(t, 0.0, 1.0);
        if (t < 0.5)
        {
            var f = t * 2.0;
            return (140 + (237 - 140) * f, 36 + (105 - 36) * f, 108 + (37 - 108) * f);
        }
        var f2 = (t - 0.5) * 2.0;
        return (237 + (252 - 237) * f2, 105 + (244 - 105) * f2, 37 + (164 - 37) * f2);
    }

    private void DrawColorbar(DrawingContext dc, double x, double y, double height, double maxScore)
    {
        var barW = 12;
        var barH = Math.Max(16, (int)Math.Round(height));
        var barBmp = new WriteableBitmap(barW, barH, 96, 96, PixelFormats.Bgra32, null);
        var barPixels = new byte[barW * barH * 4];
        for (var row = 0; row < barH; row++)
        {
            var norm = 1.0 - (double)row / Math.Max(1, barH - 1);
            var (r, g, b) = EvalCortexColor(norm, 1.0);
            for (var col = 0; col < barW; col++)
            {
                var off = (row * barW + col) * 4;
                barPixels[off] = b; barPixels[off + 1] = g; barPixels[off + 2] = r; barPixels[off + 3] = 255;
            }
        }
        barBmp.WritePixels(new Int32Rect(0, 0, barW, barH), barPixels, barW * 4, 0);

        var barRect = new Rect(x, y, barW, height);
        dc.DrawImage(barBmp, barRect);
        dc.DrawRectangle(null, new Pen(new SolidColorBrush(Color.FromRgb(203, 213, 225)), 1.0), barRect);

        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var brush = new SolidColorBrush(Color.FromRgb(71, 85, 105));
        var tf = new Typeface("Segoe UI");
        foreach (var (frac, val) in new[] { (1.0, maxScore), (0.5, maxScore * 0.5), (0.0, 0.0) })
        {
            var ft = new FormattedText(val.ToString("F2", CultureInfo.InvariantCulture), CultureInfo.InvariantCulture,
                FlowDirection.LeftToRight, tf, 9, brush, dpi);
            dc.DrawText(ft, new Point(barRect.Right + 5, Math.Clamp(barRect.Bottom - frac * height - ft.Height * 0.5, barRect.Top, barRect.Bottom - ft.Height)));
        }
        var unitFt = new FormattedText("sLORETA\n(逐帧归一化)", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight, tf, 8.5, brush, dpi);
        dc.DrawText(unitFt, new Point(barRect.Left - 4, barRect.Top - unitFt.Height - 2));
    }

    private void DrawCenterNotice(DrawingContext dc, string text, Color color)
    {
        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        var ft = new FormattedText(text, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
            new Typeface("Segoe UI"), 11.5, new SolidColorBrush(color), dpi)
        {
            MaxTextWidth = Math.Max(140, ActualWidth - 48),
            TextAlignment = TextAlignment.Center,
        };
        dc.DrawText(ft, new Point((ActualWidth - ft.Width) * 0.5, (ActualHeight - ft.Height) * 0.5));
    }
}
