using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using Xunit;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class SpikeNet2ContractsTests
{
    [Fact]
    public void EligibilityResponse_RoundTripsPythonSnakeCasePayload()
    {
        const string json = """
            {
              "recording_id": "rec-001",
              "is_eligible": true,
              "contract_version": "spikenet2-ied-input-v1",
              "fixed_sfreq_hz": 128,
              "fixed_window_samples": 128,
              "default_step_samples": 32,
              "source_sfreq_hz": 250.0,
              "duration_s": 120.5,
              "canonical_channels": ["Fp1", "F3"],
              "mapped_source_channels": ["Fp1-REF", "F3-REF"],
              "alias_map": {"T7": "T3"},
              "excluded_channels": ["ECG"],
              "issues": [],
              "model": {
                "available": true,
                "code": "SPIKENET2_READY",
                "message": "ready",
                "contract_version": "spikenet2-ied-input-v1",
                "model_id": "spikenet2-bdsp-new-weights",
                "model_version": "1.0.0",
                "onnx_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                "source_ckpt_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                "manifest_sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
                "onnxruntime_version": "1.32.0",
                "local_research_approved": true,
                "redistribution_allowed": false,
                "self_test_passed": true
              }
            }
            """;

        var dto = JsonSerializer.Deserialize<SpikeNet2EligibilityResponse>(json);
        Assert.NotNull(dto);
        Assert.True(dto.IsEligible);
        Assert.Equal("spikenet2-ied-input-v1", dto.ContractVersion);
        Assert.Equal(128, dto.FixedSfreqHz);
        Assert.Equal("T3", dto.AliasMap["T7"]);
        Assert.True(dto.Model.Available);
        Assert.False(dto.Model.RedistributionAllowed);

        var reserialized = JsonSerializer.Serialize(dto);
        var roundTrip = JsonSerializer.Deserialize<SpikeNet2EligibilityResponse>(reserialized);
        Assert.NotNull(roundTrip);
        Assert.Equal(dto.RecordingId, roundTrip.RecordingId);
        Assert.Equal(dto.Model.OnnxSha256, roundTrip.Model.OnnxSha256);
    }

    [Fact]
    public void CandidatePageAndReviewPatch_RoundTripPythonSnakeCasePayload()
    {
        const string pageJson = """
            {
              "version": {
                "version_id": "ver-1",
                "run_id": "run-1",
                "rules_version": "spikenet2-candidate-v1-uncalibrated",
                "generation_threshold": 0.5,
                "merge_gap_s": 0.5,
                "max_suppressed_channels": 36,
                "candidate_count": 1,
                "confirmed_count": 1,
                "excluded_count": 0,
                "valid_coverage_min": 2.0,
                "candidate_density_per_min": 0.5,
                "confirmed_density_per_min": 0.5,
                "created_at": "2026-12-28T06:00:00Z"
              },
              "display_min_score": 0.6,
              "total_candidates": 1,
              "filtered_count": 1,
              "page": 1,
              "page_size": 50,
              "items": [
                {
                  "event_id": "evt-1",
                  "version_id": "ver-1",
                  "run_id": "run-1",
                  "span_start_s": 10.0,
                  "span_end_s": 11.25,
                  "representative_time_s": 10.75,
                  "representative_window_index": 41,
                  "peak_score": 0.91,
                  "window_count": 2,
                  "review_status": "confirmed",
                  "review_revision": 2,
                  "note": "verified"
                }
              ]
            }
            """;

        var page = JsonSerializer.Deserialize<SpikeNet2CandidatePageResponse>(pageJson);
        Assert.NotNull(page);
        Assert.Equal(1, page.FilteredCount);
        Assert.Equal(0.91, page.Items[0].PeakScore);
        Assert.Equal("confirmed", page.Items[0].ReviewStatus);

        var patch = new SpikeNet2ReviewPatchRequest(ExpectedRevision: 2, Status: "excluded", Note: "artifact");
        var patchJson = JsonSerializer.Serialize(patch);
        Assert.Contains("\"expected_revision\":2", patchJson);
        Assert.Contains("\"status\":\"excluded\"", patchJson);
    }

    [Fact]
    public void CreateRunRequest_SerializesOnlyTimeBounds()
    {
        var req = new SpikeNet2CreateRunRequest(StartSeconds: 5.25, EndSeconds: 60.0);
        var json = JsonSerializer.Serialize(req);
        Assert.Contains("\"start_s\":5.25", json);
        Assert.Contains("\"end_s\":60", json);
        Assert.DoesNotContain("bandpass_notch", json, StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("montage", json, StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("ica", json, StringComparison.OrdinalIgnoreCase);

        var filtered = new SpikeNet2CreateRunRequest(StartSeconds: 5.25, EndSeconds: 60.0, BandpassNotch: true);
        Assert.Contains("\"bandpass_notch\":true", JsonSerializer.Serialize(filtered));

        var candDefault = new SpikeNet2CreateCandidateVersionRequest(0.5, 0.5);
        Assert.DoesNotContain("split_peaks", JsonSerializer.Serialize(candDefault), StringComparison.OrdinalIgnoreCase);
        var candSplit = new SpikeNet2CreateCandidateVersionRequest(0.5, 0.5, 36, SplitPeaks: true);
        Assert.Contains("\"split_peaks\":true", JsonSerializer.Serialize(candSplit));
    }

    [Fact]
    public void ExportResponse_RoundTripsNewAndLegacyMetadata()
    {
        const string legacyJson = """
            {
              "metadata": {
                "recording_id": "rec-1",
                "run_id": "run-1",
                "candidate_version_id": "ver-1",
                "contract_version": "spikenet2-ied-input-v1",
                "model_version": "1.0.0",
                "onnx_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                "inference_key": "k1",
                "quality_mask_version": "spikenet2-quality-v1",
                "generation_threshold": 0.5,
                "merge_gap_s": 0.5,
                "display_min_score": null,
                "time_unit": "s",
                "valid_coverage_s": 60.0,
                "valid_coverage_min": 1.0,
                "excluded_reasons": {},
                "include_free_notes": false,
                "include_paths_or_identity": false
              },
              "total_candidates": 0,
              "filtered_count": 0,
              "confirmed_count": 0,
              "excluded_count": 0,
              "items": []
            }
            """;
        var legacy = JsonSerializer.Deserialize<SpikeNet2ExportResponse>(legacyJson);
        Assert.NotNull(legacy);
        Assert.Equal(36, legacy.Metadata.MaxSuppressedChannels);
        Assert.Null(legacy.Metadata.RulesVersion);

        var updated = legacy with { Metadata = legacy.Metadata with { RulesVersion = "spikenet2-peaks-v1", MaxSuppressedChannels = 20 } };
        var roundTrip = JsonSerializer.Deserialize<SpikeNet2ExportResponse>(JsonSerializer.Serialize(updated));
        Assert.NotNull(roundTrip);
        Assert.Equal("spikenet2-peaks-v1", roundTrip.Metadata.RulesVersion);
        Assert.Equal(20, roundTrip.Metadata.MaxSuppressedChannels);
    }
}
