using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private sealed class IndividualClient : IIndividualSourceClient
    {
        public required IndividualSourceResponse Result { get; set; }

        public Task<IndividualSourceResponse> AnalyzeIndividualAsync(
            string recordingId, IndividualSourceRequest request, CancellationToken cancellationToken)
        {
            Assert.Equal(Result.RecordingId, recordingId);
            Assert.Equal(Result.MriSha256, request.MriSha256);
            Assert.Equal(Result.PreprocessingIdentity, request.PreprocessingIdentity);
            var json = JsonSerializer.Serialize(Result);
            return Task.FromResult(JsonSerializer.Deserialize<IndividualSourceResponse>(json)!);
        }
    }

    [Fact]
    public async Task SourceLocalization_IndividualPeaksMustMatchSnapshotTimeChannelsAndGaps()
    {
        var original = BuildSampleSourceLocalizationResponse("rec-sl", "AVG");
        var montage = new string('a', 64);
        var provenance = original.Provenance! with { MontageSnapshotSha256 = montage, PreprocessingIdentity = "prep" };
        var source = original with { Provenance = provenance };
        var input = new SourceLocalizationRequest(0, 20, "montage-19", "AVG",
            provenance.EffectiveChannels, MaxTimePoints: 3, FrequencyBand: "alpha", LowHz: 8, HighHz: 13);
        var digest = new string('b', 64);
        var peak = new IndividualPeak([12, 13, 14], "rh", 202, 3.5, null);
        var result = new IndividualSourceResponse("individual-sloreta-v1", "scanner_RAS_mm", "rec-sl", digest,
            new string('c', 64), "prep", montage, input, peak, peak,
            [peak with { TimeSeconds = 2 }, null, peak with { TimeSeconds = 12.0000004 }],
            provenance.EffectiveChannels.ToArray(), 250, 4500, "dimensionless", "average_reference_projection");
        var client = new IndividualClient { Result = result };
        var session = new IndividualSourceSession();
        session.Bind(client, input, source);
        var snapshot = session.Snapshot!;
        Task<IndividualSourceResponse> Run() => session.RunAsync(snapshot, digest, source, CancellationToken.None);
        var accepted = await Run();
        Assert.Equal(peak.PositionMm, accepted.Rms.PositionMm);
        Assert.Null(accepted.Frames[1]);
        foreach (var bad in new[]
        {
            result with { Frames = [peak with { TimeSeconds = 12 }, null, null] },
            result with { Frames = [null, peak with { TimeSeconds = 8 }, null] },
            result with { Channels = result.Channels.Reverse().ToArray() },
            result with { Analysis = input with { SelectedReference = "REF" } },
            result with { Mean = peak with { PositionMm = [1, 2] } }
        })
        {
            client.Result = bad;
            await Assert.ThrowsAsync<InvalidOperationException>(Run);
        }
        client.Result = result;
        session.Bind(client, input, source);
        await Assert.ThrowsAsync<InvalidOperationException>(Run);
    }
}
