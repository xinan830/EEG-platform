using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Views.DynamicConnectivity;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class ReviewDynamicConnectivityRenderingTests
{
    [Fact]
    public void DynamicConnectivityRibbon_RenderingAndClicksPreserveUnavailableDisplayCells()
    {
        RunSta(() =>
        {
            var response = RecordingReviewViewModelTests.BuildSampleDynamicConnectivityResponse(
                "render", new DynamicConnectivityStatesRequest());
            var ribbon = new DynamicConnectivityRibbonControl { Windows = response.Windows };
            var cell = ribbon.GetDisplayInterval(2);
            Assert.Equal((12.5, 17.5), cell);
            Assert.Same(response.Windows[2], ribbon.HitTestWindow(16.0));
            Assert.False(ribbon.HitTestWindow(12.5)!.Available);
            Assert.Equal(2, ribbon.HitTestWindow(17.5)!.StateId);
            Assert.Null(ribbon.HitTestWindow(-0.01));
            Assert.Same(response.Windows[^1], ribbon.HitTestWindow(30.0));
            Assert.Null(ribbon.HitTestWindow(30.01));
            Assert.Equal(10.0, response.Windows[2].StartSeconds);
            Assert.Equal(20.0, response.Windows[2].EndSeconds);

            var bitmap = Render(ribbon, 400, 56);
            // At 16s a later full window previously painted over the unavailable cell.
            Assert.Equal(Color.FromRgb(226, 232, 240), Pixel(bitmap, (int)(400 * 16.0 / 30), 15));
            Assert.NotEqual(Color.FromRgb(226, 232, 240), Pixel(bitmap, (int)(400 * 20.0 / 30), 15));
        });
    }

    [Fact]
    public void DynamicConnectivityMatrix_UsesTheSameAbsoluteColorScaleAcrossStates()
    {
        RunSta(() =>
        {
            var response = RecordingReviewViewModelTests.BuildSampleDynamicConnectivityResponse(
                "render", new DynamicConnectivityStatesRequest());
            var control = new DynamicConnectivityMatrixControl { Channels = response.Channels };
            var colors = new List<Color>();
            foreach (var strength in new[] { 0.2, 0.8 })
            {
                control.State = response.States[0] with
                {
                    MaxStrength = strength,
                    MeanMatrix = [[0.0, strength], [strength, 0.0]],
                };
                var bitmap = Render(control, 400, 240);
                Assert.True(control.MatrixBounds.Width > 100);
                var cell = control.MatrixBounds.Width / 2.0;
                var px = (int)Math.Round(control.MatrixBounds.Left + cell * 1.5);
                var py = (int)Math.Round(control.MatrixBounds.Top + cell * 0.5);
                var color = Pixel(bitmap, px, py); // interior of the upper off-diagonal cell
                Assert.Equal(DynamicConnectivityMatrixControl.MapHeat(strength), color);
                colors.Add(color);
            }
            Assert.NotEqual(colors[0], colors[1]);
        });
    }

    [Fact]
    public void DynamicConnectivityMatrix_Renders19ChannelsWithGenerousBoundsAndHeadroom()
    {
        RunSta(() =>
        {
            string[] channels =
            [
                "Fp1-REF", "Fp2-REF", "F7-REF", "F3-REF", "Fz-REF", "F4-REF", "F8-REF",
                "T3-REF", "C3-REF", "Cz-REF", "C4-REF", "T4-REF",
                "T5-REF", "P3-REF", "Pz-REF", "P4-REF", "T6-REF", "O1-REF", "O2-REF",
            ];
            var matrix = Enumerable.Range(0, channels.Length)
                .Select(r => Enumerable.Range(0, channels.Length).Select(c => r == c ? 0.0 : 0.45).ToArray() as IReadOnlyList<double>)
                .ToArray();
            var control = new DynamicConnectivityMatrixControl
            {
                Channels = channels,
                State = new DynamicConnectivityStateSummaryDto(1, "State 1", 2, 0.5, 1, 2.0, 10.0, 0.45, 0.45, matrix),
            };

            Render(control, 560, 440);
            Assert.True(control.MatrixBounds.Width >= 300);
            Assert.True(control.MatrixBounds.Left > 0);
            Assert.True(control.MatrixBounds.Bottom < 440);
        });
    }

    [Fact]
    public void DynamicConnectivityMatrix_HoverUpdatesAndClearsHoveredCell()
    {
        RunSta(() =>
        {
            var response = RecordingReviewViewModelTests.BuildSampleDynamicConnectivityResponse(
                "render", new DynamicConnectivityStatesRequest());
            var control = new DynamicConnectivityMatrixControl
            {
                Channels = response.Channels,
                State = response.States[0],
                MetricLabel = "去偏平方 wPLI",
            };

            Render(control, 400, 280);
            var cell = control.MatrixBounds.Width / 2.0;
            control.UpdateHoverAt(new Point(control.MatrixBounds.Left + cell * 1.5, control.MatrixBounds.Top + cell * 0.5));
            Assert.Equal((0, 1, 0.82), control.HoveredCell);

            // Re-render with active hover callout to ensure drawing completes without error.
            Render(control, 400, 280);

            control.UpdateHoverAt(new Point(0, 0));
            Assert.Null(control.HoveredCell);
        });
    }

    private static RenderTargetBitmap Render(FrameworkElement control, int width, int height)
    {
        control.Measure(new Size(width, height));
        control.Arrange(new Rect(0, 0, width, height));
        control.UpdateLayout();
        var bitmap = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32);
        bitmap.Render(control);
        return bitmap;
    }

    private static Color Pixel(RenderTargetBitmap bitmap, int x, int y)
    {
        var bytes = new byte[4];
        bitmap.CopyPixels(new Int32Rect(x, y, 1, 1), bytes, 4, 0);
        return Color.FromArgb(bytes[3], bytes[2], bytes[1], bytes[0]);
    }

    private static void RunSta(Action action)
    {
        Exception? error = null;
        var thread = new Thread(() =>
        {
            try { action(); }
            catch (Exception ex) { error = ex; }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        Assert.True(thread.Join(TimeSpan.FromSeconds(10)), "WPF rendering exceeded 10 seconds.");
        if (error is not null) System.Runtime.ExceptionServices.ExceptionDispatchInfo.Capture(error).Throw();
    }
}
