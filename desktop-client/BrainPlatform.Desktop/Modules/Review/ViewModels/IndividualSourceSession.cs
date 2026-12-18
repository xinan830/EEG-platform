using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

/// <summary>Bind local research calculations to one accepted template analysis input.</summary>
internal sealed class IndividualSourceSession
{
    private IIndividualSourceClient? client;
    private SourceLocalizationRequest? analysis;
    private SourceLocalizationResponse? source;
    private CancellationTokenSource? running;
    internal string? Snapshot { get; private set; }

    internal void Bind(IIndividualSourceClient? api, SourceLocalizationRequest input, SourceLocalizationResponse response)
    {
        Cancel();
        client = api;
        analysis = input;
        source = response;
        Snapshot = Guid.NewGuid().ToString("N");
    }

    internal void Cancel() => running?.Cancel();

    internal Task<System.Text.Json.JsonElement> RegisterAsync(string snapshot,
        System.Text.Json.JsonElement grid, CancellationToken token)
    {
        if (snapshot != Snapshot || client is null) throw new InvalidOperationException("请刷新源定位。");
        return client.RegisterMriAsync(grid, token);
    }

    internal async Task<IndividualSourceResponse> RunAsync(
        string snapshot, string digest, SourceLocalizationResponse? active, CancellationToken token)
    {
        if (client is null || analysis is null || snapshot != Snapshot || active != source ||
            source?.Provenance is not { MontageSnapshotSha256: { Length: 64 } montage } provenance ||
            string.IsNullOrEmpty(provenance.PreprocessingIdentity))
            throw new InvalidOperationException("请重新计算当前录音，确认导联与预处理快照。");
        Cancel();
        using var owner = CancellationTokenSource.CreateLinkedTokenSource(token);
        running = owner;
        try
        {
            var input = new IndividualSourceRequest(analysis, digest, provenance.PreprocessingIdentity, montage);
            var result = await client.AnalyzeIndividualAsync(source.RecordingId, input, owner.Token);
            owner.Token.ThrowIfCancellationRequested();
            if (snapshot != Snapshot || result.Algorithm != "individual-sloreta-v1" ||
                result.CoordinateFrame != "scanner_RAS_mm" || result.Unit != "dimensionless" ||
                result.Reference != "average_reference_projection" ||
                result.MriSha256 != digest || result.RecordingId != source.RecordingId ||
                result.MontageSnapshotSha256 != montage || result.PreprocessingIdentity != input.PreprocessingIdentity ||
                result.Analysis is not { ChannelNames: not null } echo ||
                !echo.ChannelNames.SequenceEqual(analysis.ChannelNames) ||
                (echo with { ChannelNames = analysis.ChannelNames, Preprocessing = analysis.Preprocessing }) != analysis ||
                result.Channels is null || !result.Channels.SequenceEqual(provenance.EffectiveChannels) ||
                result.SampleCount != provenance.SummarySampleCount || result.SfreqHz != provenance.EffectiveSfreqHz ||
                result.ManifestSha256 is not { Length: 64 } || !ValidPeak(result.Rms) || !ValidPeak(result.Mean) ||
                result.Frames is null || result.Frames.Length != source.Frames.Count ||
                result.Frames.Where((p, i) => p is not null && !ValidFrame(p, source.Frames[i])).Any())
                throw new InvalidOperationException("个体结果与当前分析不一致。");
            return result;
        }
        finally
        {
            if (ReferenceEquals(owner, running)) running = null;
        }
    }

    private static bool ValidPeak(IndividualPeak? peak) =>
        peak is { Hemi: "lh" or "rh", Vertex: >= 0, Value: > 0, PositionMm.Length: 3 } &&
        double.IsFinite(peak.Value) && peak.PositionMm.All(double.IsFinite);

    private static bool ValidFrame(IndividualPeak peak, SourceLocalizationFrameDto slot) =>
        slot.Available && ValidPeak(peak) && peak.TimeSeconds is double time &&
        slot.ActualTimeSeconds is double expected && Math.Abs(time - expected) <= 1e-6;
}
