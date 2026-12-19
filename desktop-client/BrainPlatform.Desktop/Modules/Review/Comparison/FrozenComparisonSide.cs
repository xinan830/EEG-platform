using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Comparison;

public sealed record FrozenComparisonSide(
    string RecordingId,
    string RecordingLabel,
    string SourceSha256,
    string ConditionLabel,
    double StartSeconds,
    double EndSeconds,
    string MontageId,
    string SelectedReference,
    IReadOnlyList<string> ChannelNames,
    double LowHz,
    double HighHz,
    double? NotchHz,
    string Band,
    string ConnectivityMetric,
    double SpecparamFreqMinHz,
    double SpecparamFreqMaxHz,
    string SpecparamMode,
    OfflinePreprocessingConfigPayload? Preprocessing,
    string SnapshotDigest, double? CustomLowHz = null, double? CustomHighHz = null, int SpecparamMaxPeaks = 5)
{
    public double DurationSeconds => Math.Max(0.0d, EndSeconds - StartSeconds);
    public string WindowLabel => string.Create(CultureInfo.InvariantCulture, $"[{StartSeconds:F2}, {EndSeconds:F2}) s ({DurationSeconds:F1} s)");
    public string SummaryLine => $"{ConditionLabel} · {WindowLabel} · {SelectedReference} · {ChannelNames.Count} 导";

    public ComparisonSideRequest ToRequest() => new(
        RecordingId: RecordingId,
        ConditionLabel: ConditionLabel,
        StartSeconds: StartSeconds,
        EndSeconds: EndSeconds,
        MontageId: MontageId,
        SelectedReference: SelectedReference,
        ChannelNames: ChannelNames,
        LowHz: LowHz,
        HighHz: HighHz,
        NotchHz: NotchHz,
        Band: Band,
        ConnectivityMetric: ConnectivityMetric,
        SpecparamFreqMinHz: SpecparamFreqMinHz,
        SpecparamFreqMaxHz: SpecparamFreqMaxHz,
        SpecparamMode: SpecparamMode,
        Preprocessing: Preprocessing,
        SourceSnapshotDigest: SnapshotDigest, ExpectedSourceSha256: SourceSha256,
        CustomLowHz: CustomLowHz, CustomHighHz: CustomHighHz, SpecparamMaxPeaks: SpecparamMaxPeaks);

    /// <summary>
    /// Copy only migratable analysis parameters onto another recording/montage,
    /// explicitly stripping any ICA human-review confirmation/decision from side A.
    /// </summary>
    public FrozenComparisonSide CloneMigratableParametersFor(
        string targetRecordingId,
        string targetRecordingLabel,
        string targetSourceSha256,
        string targetMontageId,
        string targetReference,
        IReadOnlyList<string> targetChannels,
        string targetConditionLabel,
        double targetStartSeconds,
        double targetEndSeconds)
    {
        var strippedPrep = Preprocessing is null
            ? null
            : Preprocessing with
            {
                ArtifactRemoval = Preprocessing.ArtifactRemoval with
                {
                    Method = "none",
                    IcaExcludeComponents = null,
                    IcaFitFingerprint = null,
                },
            };
        var digest = ComputeDigest(targetRecordingId, targetSourceSha256, targetMontageId, targetReference, targetStartSeconds, targetEndSeconds, targetChannels);
        return this with
        {
            RecordingId = targetRecordingId,
            RecordingLabel = targetRecordingLabel,
            SourceSha256 = targetSourceSha256,
            ConditionLabel = targetConditionLabel,
            StartSeconds = targetStartSeconds,
            EndSeconds = targetEndSeconds,
            MontageId = targetMontageId,
            SelectedReference = targetReference,
            ChannelNames = targetChannels,
            Preprocessing = strippedPrep,
            SnapshotDigest = digest,
        };
    }

    public static string ComputeDigest(
        string recordingId, string sourceSha256, string montageId, string selectedReference,
        double startSeconds, double endSeconds, IReadOnlyList<string> channels)
    {
        var raw = JsonSerializer.Serialize(new
        {
            recordingId, sourceSha256, montageId, selectedReference,
            start = Math.Round(startSeconds, 6), end = Math.Round(endSeconds, 6), channels,
        });
        return Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(raw))).ToLowerInvariant();
    }
}
