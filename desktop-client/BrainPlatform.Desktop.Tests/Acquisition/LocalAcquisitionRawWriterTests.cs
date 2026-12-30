using System.Text.Json;

namespace BrainPlatform.Desktop.Tests.Acquisition;

public sealed class LocalAcquisitionRawWriterTests(Xunit.Abstractions.ITestOutputHelper output)
{
    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task Raw_writer_drains_across_background_analysis_cancellation(bool concurrent)
    {
        var directory = CreateTempDirectory();
        try
        {
            var metadata = Metadata();
            var sessionId = Guid.NewGuid();
            var inner = await new LocalAcquisitionRawWriterFactory().CreateAsync(sessionId, metadata,
                new AcquisitionProjectContext("fixture", "test", "test", directory, "{}"), directory, default);
            await using var writer = new QueuedAcquisitionRawWriter(inner, capacity: 128);
            var bridge = new CancellableAnalysis();
            var dispatcher = concurrent ? new BoundedAnalysisDispatcher(bridge, capacity: 8) : null;
            var cancelLatency = TimeSpan.Zero;
            var memoryBefore = GC.GetTotalMemory(false);
            try
            {
                for (var index = 0; index < 100; index++)
                {
                    var batch = Batch(index * 2);
                    await writer.AppendBatchAsync(batch, default);
                    if (dispatcher is null) continue;
                    Assert.True(dispatcher.TryQueue(new AcquisitionAnalysisBatch(
                        sessionId, metadata, batch, null, string.Empty)).Accepted);
                    if (index != 49) continue;
                    await bridge.Started.Task.WaitAsync(TimeSpan.FromSeconds(3));
                    var timer = System.Diagnostics.Stopwatch.StartNew();
                    await dispatcher.DisposeAsync().AsTask().WaitAsync(TimeSpan.FromSeconds(3));
                    cancelLatency = timer.Elapsed;
                    dispatcher = null;
                }
            }
            finally
            {
                if (dispatcher is not null) await dispatcher.DisposeAsync();
            }
            await writer.CompleteAsync(DateTimeOffset.UtcNow, default);
            var session = writer.RecordingDirectory;
            using var summary = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(session, "recording-summary.json")));
            Assert.Equal(200, summary.RootElement.GetProperty("effective_sample_count").GetInt64());
            var audit = await File.ReadAllTextAsync(Path.Combine(session, "audit.jsonl"));
            Assert.DoesNotContain("sample_gap", audit);
            output.WriteLine($"concurrent={concurrent}, samples=200, cancel_ms={cancelLatency.TotalMilliseconds:F2}, audit_bytes={new FileInfo(Path.Combine(session, "audit.jsonl")).Length}, managed_delta={GC.GetTotalMemory(false)-memoryBefore}");
        }
        finally
        {
            Directory.Delete(directory, recursive: true);
        }
    }

    private sealed class CancellableAnalysis : IAcquisitionAnalysisBridge
    {
        public TaskCompletionSource Started { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public Task PublishAsync(AcquisitionAnalysisBatch batch, CancellationToken cancellationToken)
        {
            Started.TrySetResult();
            return Task.Delay(Timeout.Infinite, cancellationToken);
        }
    }

    [Fact]
    public async Task Writer_PersistsManifestChunksAndExplicitGapAudit()
    {
        var directory = CreateTempDirectory();
        try
        {
            var metadata = Metadata();
            var factory = new LocalAcquisitionRawWriterFactory(maxChunkBytes: 56);
            await using var writer = await factory.CreateAsync(
                Guid.NewGuid(),
                metadata,
                new AcquisitionProjectContext("project", "P001", "Test", directory, "{}", "S001", "测试姓名", "person", "female", 25),
                directory,
                CancellationToken.None);
            var sessionDirectory = writer.RecordingDirectory;
            Assert.Equal(new RecordingSubject("S001", "测试姓名", "person", "female", 25), RecordingMetadataStore.ReadSubject(sessionDirectory));

            await writer.AppendBatchAsync(Batch(0), CancellationToken.None);
            await writer.AppendGapAsync(new AcquisitionGap(2, 3, 2, DateTimeOffset.UtcNow), CancellationToken.None);
            await writer.AppendBatchAsync(Batch(4), CancellationToken.None);
            await writer.CompleteAsync(DateTimeOffset.UtcNow, CancellationToken.None);

            Assert.NotEqual(directory, sessionDirectory);
            Assert.True(File.Exists(Path.Combine(sessionDirectory, "manifest.json")));
            Assert.True(File.Exists(Path.Combine(sessionDirectory, "samples-000001.bin")));
            Assert.True(File.Exists(Path.Combine(sessionDirectory, "samples-000002.bin")));
            using var firstChunk = new BinaryReader(File.OpenRead(Path.Combine(sessionDirectory, "samples-000001.bin")));
            Assert.Equal(0, firstChunk.ReadInt64());
            Assert.Equal(2, firstChunk.ReadInt32());
            Assert.Equal(2, firstChunk.ReadInt32());
            Assert.NotEqual(0, firstChunk.ReadInt64());
            using var manifest = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(sessionDirectory, "manifest.json")));
            Assert.False(manifest.RootElement.GetProperty("Project").TryGetProperty("SubjectName", out _));
            Assert.False(manifest.RootElement.GetProperty("Project").TryGetProperty("SubjectId", out _));
            Assert.False(manifest.RootElement.GetProperty("Project").TryGetProperty("SubjectSex", out _));
            Assert.False(manifest.RootElement.GetProperty("Project").TryGetProperty("AgeAtRecordingYears", out _));
            Assert.Equal("test", manifest.RootElement.GetProperty("HardwareConfiguration").GetProperty("source").GetString());
            var audit = await File.ReadAllTextAsync(Path.Combine(sessionDirectory, "audit.jsonl"));
            Assert.Contains("sample_gap", audit);
            Assert.Contains("completed", audit);
            var summaryPath = Path.Combine(sessionDirectory, "recording-summary.json");
            Assert.True(File.Exists(summaryPath));
            using var summary = JsonDocument.Parse(await File.ReadAllTextAsync(summaryPath));
            Assert.Equal(4, summary.RootElement.GetProperty("effective_sample_count").GetInt64());
            Assert.Equal(500, summary.RootElement.GetProperty("sampling_rate_hz").GetInt32());
            Assert.Equal(4 / 500d, summary.RootElement.GetProperty("effective_duration_seconds").GetDouble());

            var records = new LocalRecordingCatalog().Read(directory);
            Assert.Single(records);
            Assert.Equal("已完成", records[0].Status);
            Assert.Equal(sessionDirectory, records[0].RecordingDirectory);
            Assert.Equal(1, records[0].SignalChannelCount);
            Assert.Equal(1, records[0].AuxiliaryChannelCount);
            Assert.Equal(2, records[0].StreamColumnCount);
            Assert.Equal(4 / 500d, records[0].EffectiveDurationSeconds);
            Assert.Equal("00:00:00.008", records[0].DurationText);

            await File.WriteAllTextAsync(summaryPath, JsonSerializer.Serialize(new
            {
                effective_sample_count = 100,
                sampling_rate_hz = 250,
                effective_duration_seconds = 99d,
            }));
            Assert.Equal(4 / 500d, new LocalRecordingCatalog().Read(directory)[0].EffectiveDurationSeconds);

            // Legacy recordings have no summary; the catalog can recover the
            // duration from complete raw chunk headers without changing data.
            File.Delete(summaryPath);
            var legacyRecords = new LocalRecordingCatalog().Read(directory);
            Assert.Equal(4 / 500d, legacyRecords[0].EffectiveDurationSeconds);

            await using (var chunk = new FileStream(
                             Path.Combine(sessionDirectory, "samples-000002.bin"),
                             FileMode.Open,
                             FileAccess.Write,
                             FileShare.Read))
            {
                chunk.Position = 12;
                await chunk.WriteAsync(BitConverter.GetBytes(3));
            }
            Assert.Null(new LocalRecordingCatalog().Read(directory)[0].EffectiveDurationSeconds);
        }
        finally
        {
            Directory.Delete(directory, recursive: true);
        }
    }

    private static AcquisitionStreamMetadata Metadata() =>
        new(
            "test-device",
            "test device",
            500,
            [
                new AcquisitionChannel(0, 0, "F3", AcquisitionChannelKind.Reference, "V"),
                new AcquisitionChannel(1, 31, "Counter", AcquisitionChannelKind.SampleCounter, "count"),
            ],
            1,
            DateTimeOffset.UtcNow)
        {
            HardwareConfiguration = new Dictionary<string, string> { ["source"] = "test" },
        };

    private static AcquisitionBatch Batch(long firstSampleCounter) =>
        new(firstSampleCounter, 2, 2, [1e-6, 0, 2e-6, 1], DateTimeOffset.UtcNow);

    private static string CreateTempDirectory()
    {
        var directory = Path.Combine(Path.GetTempPath(), "brain-platform-tests", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(directory);
        return directory;
    }
}
