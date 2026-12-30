using System.Diagnostics;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Xunit.Abstractions;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class ReviewDisplayPerfAndIsolationTests(ITestOutputHelper output)
{
    [Fact]
    public void Zoom_and_drag_refresh_the_waveform_and_preserve_the_initial_frame()
    {
        ReviewTimelineNavigatorTests.OnSta(() =>
        {
            using var reader = new ControlledReviewReader(completeImmediately: true);
            var vm = new RecordingReviewViewModel(reader, ControlledReviewReader.Catalog);
            var canvas = new RecordingReviewSciChartCanvas();
            try
            {
                vm.InitializeAsync().GetAwaiter().GetResult();
                canvas.Measure(new Size(1280, 600));
                canvas.Arrange(new Rect(0, 0, 1280, 600));
                canvas.DataContext = vm;
                var target = new RenderTargetBitmap(1280, 600, 96, 96, PixelFormats.Pbgra32);
                var initial = vm.CurrentFrame!.Segments[0].Channels[0].Values;
                var expected = initial.ToArray();
                var latency = new List<double>();
                for (var i = 0; i < 10; i++)
                {
                    var started = Stopwatch.StartNew();
                    var width = i % 2 == 0 ? 5 : 10;
                    vm.SetVisibleDurationAsync(width).GetAwaiter().GetResult();
                    canvas.UpdateLayout();
                    target.Render(canvas);
                    Assert.Equal(width, vm.VisibleDurationSeconds);
                    latency.Add(started.Elapsed.TotalMilliseconds);
                    started.Restart();
                    vm.BeginTimelineDrag();
                    vm.PreviewSeek(20 + i * 20);
                    vm.EndTimelineDrag();
                    canvas.UpdateLayout();
                    target.Render(canvas);
                    Assert.Equal(20 + i * 20, vm.PositionSeconds);
                    latency.Add(started.Elapsed.TotalMilliseconds);
                }
                Assert.Equal(expected, initial);
                Assert.True(reader.TotalReads > 0);
                Assert.All(reader.ImmediateBuffers, pair => Assert.Equal(pair.Expected, pair.Samples));
                output.WriteLine($"20 offscreen renders, p95={latency.Order().ElementAt(18):F2} ms, reads={reader.TotalReads}, final={vm.PositionSeconds}s");
            }
            finally
            {
                canvas.DataContext = null;
                vm.DisposeAsync().AsTask().GetAwaiter().GetResult();
            }
        });
    }
}
