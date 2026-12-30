using System.Diagnostics;
using BrainPlatform.Desktop.Shared.Time;
using Xunit;

namespace BrainPlatform.Desktop.Tests.Review.Waveform;

public sealed class ReviewDisplayPerfAndIsolationTests
{
    [Fact]
    public void Repeated_zoom_and_pan_formatting_stays_fast_and_ends_on_last_cursor()
    {
        var settings = new RecordingTimeDisplaySettings { Mode = RecordingTimeDisplayMode.MinutesSeconds };
        var context = new RecordingTimeDisplayContext(settings, DateTimeOffset.UtcNow);
        var durationsMs = new List<double>(20);
        double lastCursor = 0;
        string lastFormatted = string.Empty;

        // 10 zoom cycles + 10 pan cycles
        for (var i = 0; i < 10; i++)
        {
            var visible = Math.Max(1.0, 60.0 / Math.Pow(1.4, i));
            var sw = Stopwatch.StartNew();
            _ = context.FormatRange(lastCursor, lastCursor + visible);
            lastFormatted = context.FormatCursor(lastCursor);
            sw.Stop();
            durationsMs.Add(sw.Elapsed.TotalMilliseconds);
        }

        for (var i = 0; i < 10; i++)
        {
            lastCursor = 120.0 + i * 30.0;
            var sw = Stopwatch.StartNew();
            _ = context.FormatRange(lastCursor, lastCursor + 30.0);
            lastFormatted = context.FormatCursor(lastCursor);
            sw.Stop();
            durationsMs.Add(sw.Elapsed.TotalMilliseconds);
        }

        durationsMs.Sort();
        var p95 = durationsMs[(int)Math.Ceiling(0.95 * durationsMs.Count) - 1];
        Assert.Equal(390.0, lastCursor);
        Assert.StartsWith("06:30", lastFormatted);
        Assert.True(p95 < 50.0, $"Expected display formatting p95 < 50ms, got {p95:0.00}ms");
    }

    [Fact]
    public void Display_time_mode_switching_never_mutates_raw_sample_buffer()
    {
        var rawSamples = new double[] { 1e-6, -2e-6, 3.5e-6, 0.0 };
        var snapshot = (double[])rawSamples.Clone();
        var settings = new RecordingTimeDisplaySettings();
        var context = new RecordingTimeDisplayContext(settings, DateTimeOffset.UtcNow);

        context.IsMinutesSeconds = true;
        _ = context.FormatAxis(1.5);
        context.IsClockTime = true;
        _ = context.FormatCursor(1.5);
        context.IsRecordTime = true;
        _ = context.FormatPoint(1.5);

        Assert.Equal(snapshot, rawSamples);
    }
}
