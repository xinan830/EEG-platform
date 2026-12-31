using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class RecordingReviewOverviewTests
{
    [Fact]
    public void Overview_plot_click_maps_to_absolute_recording_seconds()
    {
        ReviewTimelineNavigatorTests.OnSta(() =>
        {
            var frame = new ReviewDisplayFrame(Guid.NewGuid(), 0, 0, 120, ["F3"],
                [new ReviewDisplayTracePoints([0, 45, 50, 110], [1e-6, double.NaN, -5e-6, 4e-6])], null, "fixture");
            var plot = new ReviewWaveformOverviewPlot(frame, frame.OutputChannelNames, seconds => seconds.ToString("F0"));
            plot.Measure(new Size(1000, 160));
            plot.Arrange(new Rect(0, 0, 1000, 160));
            plot.UpdateLayout();
            new RenderTargetBitmap(1000, 160, 96, 96, PixelFormats.Pbgra32).Render(plot);

            Assert.True(plot.PlotLeft < 112);
            Assert.True(plot.TryGetSeconds(new Point(plot.PlotLeft + plot.PlotWidth / 2, 16), out var target));
            Assert.Equal(60, target, 1);
            Assert.False(plot.TryGetSeconds(new Point(10, 16), out _));

            plot.SetViewRange(30, 90);
            Assert.True(plot.TryGetSeconds(new Point(plot.PlotLeft + plot.PlotWidth / 2, 16), out var zoomedMid));
            Assert.Equal(60, zoomedMid, 1);
            Assert.True(plot.TryGetSeconds(new Point(plot.PlotLeft, 16), out var zoomedStart));
            Assert.Equal(30, zoomedStart, 1);
        });
    }

    [Fact]
    public async Task Whole_record_overview_limits_raw_reads_preserves_time_and_reuses_the_completed_cache()
    {
        using var reader = new ControlledReviewReader(completeImmediately: true);
        var catalog = ControlledReviewReader.Catalog;
        await using var session = new RecordingReviewSession(reader, catalog,
            ReviewMontageSelectionFixture.Create(reader, catalog), 10);
        await session.InitializeAsync();
        var reference = Assert.IsType<RecordingReviewFrame>(session.CurrentFrame);
        Assert.Single(reader.ImmediateBuffers);
        var first = await session.BuildWaveformOverviewAsync(reference, null, CancellationToken.None);

        Assert.NotNull(first);
        Assert.Same(reference, session.CurrentFrame);
        Assert.Equal(0, first.WindowStartSeconds);
        Assert.Equal(reader.DurationSeconds, first.WindowEndSeconds);
        var trace = Assert.Single(first.Traces);
        Assert.Equal(0, trace.XSeconds[0]);
        Assert.True(trace.XSeconds[^1] > 299.5);
        Assert.True(trace.XSeconds.SequenceEqual(trace.XSeconds.Order()));
        Assert.InRange(trace.XSeconds.Count, 1, 2000);
        Assert.All(reader.ImmediateBuffers, entry => Assert.InRange(entry.Samples.Length, 1, 30 * 20 * 2));
        Assert.True(reader.TotalReads > 1);
        var beforeHit = reader.TotalReads;

        var second = await session.BuildWaveformOverviewAsync(reference, null, CancellationToken.None);
        Assert.NotNull(second);
        Assert.Equal(trace.XSeconds, second.Traces[0].XSeconds);
        Assert.Equal(trace.ValuesVolts, second.Traces[0].ValuesVolts);
        Assert.Equal(beforeHit, reader.TotalReads);
    }

    [Fact]
    public async Task Subsecond_timebase_keeps_the_current_position_inside_the_loaded_waveform()
    {
        using var reader = new ControlledReviewReader(completeImmediately: true);
        await using var model = new RecordingReviewViewModel(reader, ControlledReviewReader.Catalog);
        await model.InitializeAsync();
        await model.SeekAsync(100);
        model.IsTimebaseMode = true;
        model.TimebaseSecondsPerScreen = 0.25;

        Assert.Equal(0.25, model.VisibleDurationSeconds);
        Assert.Equal(100, model.PositionSeconds);
        Assert.Equal(99.875, model.ViewportStartSeconds);
        Assert.True(model.CurrentFrame!.WindowStartSeconds <= model.ViewportStartSeconds);
        Assert.True(model.CurrentFrame.WindowEndSeconds >= 100.125);
    }

    [Fact]
    public void Overview_ruler_renders_with_adaptive_ticks_and_navigation_state()
    {
        ReviewTimelineNavigatorTests.OnSta(() =>
        {
            var ticks = ReviewWaveformOverviewRuler.ComputeNiceTicks(0, 1200);
            Assert.True(ticks.Count >= 4 && ticks.Count <= 10);
            Assert.Equal(0, ticks[0]);

            var ruler = new ReviewWaveformOverviewRuler(0, 1200, seconds => TimeSpan.FromSeconds(seconds).ToString(@"mm\:ss"));
            ruler.UpdatePlotBounds(72, 916);
            ruler.UpdateViewRange(100, 400);
            ruler.UpdateNavigationState(240, 260, 250);
            ruler.SetHoverSeconds(300);
            ruler.Measure(new Size(1000, 32));
            ruler.Arrange(new Rect(0, 0, 1000, 32));
            ruler.UpdateLayout();
            new RenderTargetBitmap(1000, 32, 96, 96, PixelFormats.Pbgra32).Render(ruler);
        });
    }

    [Fact]
    public void Review_toolbar_places_full_preview_after_point_line_and_removes_events_list()
    {
        var factoryPath = Path.GetFullPath(Path.Combine(
            AppContext.BaseDirectory, "..", "..", "..", "..",
            "BrainPlatform.Desktop", "Modules", "Review", "Views", "ReviewSessionToolbarFactory.cs"));
        var factoryText = File.ReadAllText(factoryPath);
        var pointLineIdx = factoryText.IndexOf("\"review.point_line\"", StringComparison.Ordinal);
        var overviewIdx = factoryText.IndexOf("\"review.waveform_overview\"", StringComparison.Ordinal);
        Assert.True(pointLineIdx > 0 && overviewIdx > pointLineIdx);
        Assert.Contains("\"全段预览\"", factoryText, StringComparison.Ordinal);
        Assert.DoesNotContain("\"事件列表\"", factoryText, StringComparison.Ordinal);

        var viewPath = Path.Combine(AppContext.BaseDirectory, "Fixtures", "RecordingReviewView.xaml");
        var viewText = File.ReadAllText(viewPath);
        Assert.DoesNotContain("OnOpenWaveformOverview", viewText, StringComparison.Ordinal);
    }

    [Fact]
    public void Toolbar_controller_migrates_legacy_events_pin_to_waveform_overview()
    {
        var temp = Path.Combine(Path.GetTempPath(), $"toolbar-migrate-{Guid.NewGuid():N}.json");
        try
        {
            var store = new BrainPlatform.Desktop.Shared.Controls.Toolbar.SessionToolbarProfileStore(temp);
            store.Save("review", new(["review.point_line", "review.events", "review.psd"]));
            var tools = new BrainPlatform.Desktop.Shared.Controls.Toolbar.SessionToolItem[]
            {
                new("review.point_line", "点线模式", "视图", "desc", null, defaultPinned: true),
                new("review.waveform_overview", "全段预览", "视图", "desc", null, defaultPinned: true),
                new("review.psd", "PSD", "频谱分析", "desc", null, defaultPinned: true),
            };
            var controller = new BrainPlatform.Desktop.Shared.Controls.Toolbar.SessionToolbarController(
                "review", tools, [], store,
                new Dictionary<string, string>(StringComparer.Ordinal) { ["review.events"] = "review.waveform_overview" });

            Assert.Equal(["review.point_line", "review.waveform_overview", "review.psd"],
                controller.PinnedTools.Select(t => t.Id).ToArray());
            Assert.Equal(["review.point_line", "review.waveform_overview", "review.psd"],
                store.Load("review")!.PinnedIds);
        }
        finally
        {
            if (File.Exists(temp)) File.Delete(temp);
        }
    }
}
