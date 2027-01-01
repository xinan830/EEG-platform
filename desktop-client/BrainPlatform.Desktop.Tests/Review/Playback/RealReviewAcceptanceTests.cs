using System.Diagnostics;
using BrainPlatform.Desktop.Modules.Review.Comparison;
using BrainPlatform.Desktop.Modules.Review.Views;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using System.Net.Http;
using BrainPlatform.Desktop.Modules.Projects.Api;
using BrainPlatform.Desktop.Modules.Review.Montages;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class RealReviewAcceptanceTests(Xunit.Abstractions.ITestOutputHelper output)
{
    private sealed class ConfiguredFact : FactAttribute
    {
        public ConfiguredFact()
        {
            if (Environment.GetEnvironmentVariable("BRAIN_REVIEW_REAL_ID") is null)
                Skip = "Requires an isolated local service and imported recording.";
        }
    }

    [ConfiguredFact]
    public async Task Real_annotation_pair_preserves_export_direction()
    {
        var id = Environment.GetEnvironmentVariable("BRAIN_REVIEW_REAL_ID")!;
        using var http = new HttpClient { BaseAddress = new Uri("http://127.0.0.1:18763/") };
        var client = new HttpResearchProjectClient(http);
        var rec = await client.GetRecordingAsync(id, default);
        var marks = await client.ReadFileAnnotationsAsync(id, default);
        var avg = rec.MontageCatalogue!.Single(m => m.Available && m.Outputs.Any(o=>o.Label=="Fp1-AVG"));
        FrozenComparisonSide Side(int index, string label)
        {
            var e = marks[index];
            Assert.Equal("!", e.Label);
            var w = ReviewWindowResolver.FromEvent(e.Start, e.Duration, 20, rec.DurationSeconds!.Value, (int)rec.SamplingRateHz!.Value);
            output.WriteLine($"mark {label} {w.StartSeconds}..{w.EndSeconds}");
            var reference = AnalysisMontageEligibility.Reference(avg, null);
            var digest = FrozenComparisonSide.ComputeDigest(id, rec.SourceSha256!, avg.Id, reference,
                w.StartSeconds, w.EndSeconds, ["Fp1-AVG"]);
            return new(id, "Test", rec.SourceSha256!, label, w.StartSeconds, w.EndSeconds, avg.Id,
                reference, ["Fp1-AVG"], 1, 40, 50, "alpha", "wpli", 2, 40, "fixed", null, digest);
        }
        var a = Side(1, "A");
        var b = Side(250, "B");
        var vm = new ComparisonWorkbenchViewModel(new HttpAlgorithmClient(http));
        vm.FreezeSideA(a);
        vm.FreezeSideB(b);
        await vm.RunPreviewAsync();
        var preview = vm.PreviewResponse;
        Assert.True(preview != null, vm.StatusText);
        await vm.RunComputeAsync();
        Assert.True(vm.CanExport, vm.StatusText);
        var result = vm.ComputeResponse!;
        Assert.Equal(preview.PreviewDigest, result.PreviewDigest);
        Assert.NotEmpty(result.Metrics.Single(m => m.Metric == "psd").Rows);
        Assert.NotEmpty(result.Metrics.Single(m => m.Metric == "rbp").Rows);
        using var doc = System.Text.Json.JsonDocument.Parse(result.SidecarJson);
        Assert.Equal("B-A", doc.RootElement.GetProperty("direction").GetString());
        Assert.Contains("B-A", result.CsvContent);
        ReviewTimelineNavigatorTests.OnSta(() =>
        {
            var window = new ComparisonWorkbenchWindow(vm);
            try
            {
                var root = (System.Windows.FrameworkElement)window.Content;
                root.Measure(new System.Windows.Size(1060,720));
                root.Arrange(new System.Windows.Rect(0,0,1060,720));
                root.UpdateLayout();
                var image = new System.Windows.Media.Imaging.RenderTargetBitmap(1060,720,96,96,
                    System.Windows.Media.PixelFormats.Pbgra32);
                image.Render(root);
                if (Environment.GetEnvironmentVariable("BRAIN_REVIEW_SCREEN") is { } path)
                {
                    var encoder = new System.Windows.Media.Imaging.PngBitmapEncoder();
                    encoder.Frames.Add(System.Windows.Media.Imaging.BitmapFrame.Create(image));
                    using var file = System.IO.File.Open(path,System.IO.FileMode.CreateNew);
                    encoder.Save(file);
                }
            }
            finally { window.Close(); }
        });
        output.WriteLine($"report {result.CsvContent.Split('\n').Length} lines");
    }

    [ConfiguredFact]
    public async Task Real_filtered_jump_and_overview_cache_preserve_values()
    {
        var id = Environment.GetEnvironmentVariable("BRAIN_REVIEW_REAL_ID")!;
        using var http = new HttpClient { BaseAddress = new Uri("http://127.0.0.1:18763/") };
        var client = new HttpResearchProjectClient(http);
        var watch = Stopwatch.StartNew();
        var rec = await client.GetRecordingAsync(id, default);
        // Isolate disposable display cache keys. Never persist this test revision.
        rec = rec with { SourceSha256 = Guid.NewGuid().ToString("N") };
        await using var reader = new BackendRecordingAccessSession(client, rec, new("test","review","","",""));
        var catalog = RecordingMontageCatalog.Build(reader.Manifest, []);
        await using var session = new RecordingReviewSession(reader, catalog,
            ReviewMontageSelectionFixture.Create(reader, catalog), 10, new HttpRecordingReviewFilter(http));
        await session.InitializeAsync();
        output.WriteLine($"first {watch.ElapsedMilliseconds}ms {session.StatusText}");
        watch.Restart();
        await session.LoadViewportAsync(600,600);
        var frame = Assert.IsType<RecordingReviewFrame>(session.CurrentFrame);
        output.WriteLine($"jump {watch.ElapsedMilliseconds}ms {frame.WindowStartSeconds}..{frame.WindowEndSeconds} {frame.OutputChannelNames.Count} {session.StatusText}");
        Assert.InRange(600d, frame.WindowStartSeconds, frame.WindowEndSeconds);
        watch.Restart();
        var first = await session.BuildWaveformOverviewAsync(frame, null, default);
        Assert.NotNull(first);
        output.WriteLine($"overview {watch.ElapsedMilliseconds}ms");
        watch.Restart();
        var second = await session.BuildWaveformOverviewAsync(frame, null, default);
        Assert.NotNull(second);
        output.WriteLine($"repeat {watch.ElapsedMilliseconds}ms");
        Assert.Equal(first.Traces.Count, second.Traces.Count);
        for (int i=0;i<first.Traces.Count;i++)
            Assert.Equal(first.Traces[i].ValuesVolts, second.Traces[i].ValuesVolts);
        await session.LoadViewportAsync(0,0);
        await session.LoadViewportAsync(600,600);
        var again = session.CurrentFrame!;
        Assert.Equal(frame.OutputChannelNames, again.OutputChannelNames);
        Assert.Equal(frame.Segments.SelectMany(s=>s.Channels).SelectMany(c=>c.Values),
            again.Segments.SelectMany(s=>s.Channels).SelectMany(c=>c.Values));
    }
}
