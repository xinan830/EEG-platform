using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class ReviewAnalysisCoordinatorTests
{
    [Fact]
    public async Task Older_window_response_cannot_replace_newer_cursor()
    {
        var firstStarted = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var releaseFirst = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var coordinator = new ReviewAnalysisCoordinator(async (runId, sample, _, _) =>
        {
            if (sample == 100)
            {
                firstStarted.SetResult();
                await releaseFirst.Task;
            }
            return Response(sample!.Value);
        });

        var first = coordinator.LoadAtSampleAsync("recording", "run", 100, CancellationToken.None);
        await firstStarted.Task;
        var second = await coordinator.LoadAtSampleAsync("recording", "run", 200, CancellationToken.None);
        releaseFirst.SetResult();
        var stale = await first;

        Assert.NotNull(second);
        Assert.Null(stale);
        Assert.Equal(200, coordinator.Context!.CursorSample);
    }

    [Fact]
    public async Task Reset_clears_context_and_invalidates_pending_response()
    {
        var release = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var coordinator = new ReviewAnalysisCoordinator(async (_, _, _, _) =>
        {
            await release.Task;
            return Response(100);
        });
        var pending = coordinator.LoadAtSampleAsync("recording", "run", 100, CancellationToken.None);
        coordinator.Reset();
        release.SetResult();

        Assert.Null(await pending);
        Assert.Null(coordinator.Context);
        Assert.Null(coordinator.CurrentWindow);
    }

    [Fact]
    public void Cross_panel_linking_contracts_enforce_capabilities_peak_bounds_and_unlink_rules()
    {
        var link = new ReviewAnalysisLinkCoordinator();
        var win10to30 = new ReviewLinkedWindow(10.0d, 30.0d, 10_000, 30_000, 1000.0d, "PSD 已完成窗");
        var alphaBand = new ReviewLinkedBand("alpha", 8.0d, 13.0d, null, "bandpass", "Alpha (8–13 Hz)");
        var channels19 = new[] { "Fp1", "Fp2", "F7", "F3", "Fz", "F4", "F8", "T3", "C3", "Cz", "C4", "T4", "T5", "P3", "Pz", "P4", "T6", "O1", "O2" };

        ReviewLinkTargetRuntimeInfo RuntimeFor(string id, IReadOnlyList<string>? chs = null, bool blocked = false) => new(
            id, id, true, false, 120.0d, blocked, blocked ? "ICA_BLOCKED" : null,
            chs ?? channels19, channels19, ["EOG1"], null, null, null, null, null, null, null);

        var snap = new ReviewAnalysisLinkSnapshot(
            link.NextRevision(), "rec-1", "sha-1", "m-1", "REF", "prep-1", "psd", "PSD",
            win10to30, alphaBand, "O1", channels19, "dig-1");

        foreach (var reference in new[] { "REF", "AVG" })
        foreach (var prep in new[] { "none", "reject" })
        foreach (var source in ReviewLinkCapabilities.AllTargetPanelIds)
        foreach (var target in ReviewLinkCapabilities.AllTargetPanelIds.Where(id => id != source))
        {
            var coordinator = new ReviewAnalysisLinkCoordinator();
            var sample = snap with {
                SourcePanelId = source, SelectedReference = reference,
                MontageId = "m-" + reference, PreprocessingIdentity = prep,
                Window = new(10, 70, 10000, 70000, 1000, "已完成窗"),
                InputDigest = $"{source}:{reference}:{prep}"
            };
            Assert.False(ReviewLinkCapabilities.EvaluateTarget(target, sample, RuntimeFor(target,blocked:true)).CanApply);
            var preview = ReviewLinkCapabilities.EvaluateTarget(target, sample, RuntimeFor(target));
            Assert.True(preview.CanApply, $"{source} -> {target}: {preview.BlockingReason}");
            var applied = coordinator.Apply(sample, preview, LinkApplyMode.FollowSource, LinkFieldScope.All);
            Assert.Equal(sample.Window, applied.LockedWindow);
            Assert.True(Assert.Single(coordinator.OnSourcePanelClosed(source)).FrozenBySourceClose);
            coordinator.ResetSession();
            Assert.Null(coordinator.GetTargetState(target));
        }

        // 1. PSD [10,30) + Alpha + O1 -> 3D Source Localization (O1 stays observation-only; 19-ch CAR, no channel lock)
        var slPreview = ReviewLinkCapabilities.EvaluateTarget("source_localization", snap, RuntimeFor("source_localization"));
        Assert.True(slPreview.CanApply);
        Assert.Equal(LinkTargetDecision.RecomputeRequired, slPreview.Decision);
        Assert.Contains(slPreview.Outcomes, o => o.FieldName == "通道" && o.Status == LinkFieldResolutionStatus.Independent && o.Reason.Contains("O1"));
        Assert.Null(slPreview.EffectiveFocusChannel);
        var slState = link.Apply(snap, slPreview, LinkApplyMode.FollowSource, LinkFieldScope.All);
        Assert.True(slState.HasLockedTime);
        Assert.False(slState.HasLockedChannel);
        Assert.DoesNotContain("焦点", slState.SummaryText);

        var gamma = snap with { Band = new("gamma",30,50,null,"bandpass","Gamma") };
        Assert.False(ReviewLinkCapabilities.EvaluateTarget("source_localization",gamma,RuntimeFor("source_localization")).CanApply);
        var lowGamma = snap with { Band = new("low_gamma",30,40,null,"bandpass","Low Gamma") };
        Assert.Null(ReviewLinkCapabilities.EvaluateTarget("connectivity",lowGamma,RuntimeFor("connectivity")).EffectiveBand);
        var custom = snap with { Band = new("alpha",8.02,13,null,"bandpass","Custom") };
        Assert.Equal("custom",ReviewLinkCapabilities.EvaluateTarget("source_localization",custom,RuntimeFor("source_localization")).EffectiveBand?.BandId);

        // 2. Peak 10.2 Hz without bounds -> blocked; explicit bounds -> allowed
        var peakOnlySnap = snap with { Band = new(null, null, null, 10.2d, "peak_candidate", "10.2 Hz") };
        var peakBlocked = ReviewLinkCapabilities.EvaluateTarget("source_localization", peakOnlySnap, RuntimeFor("source_localization"));
        Assert.False(peakBlocked.CanApply);
        Assert.Contains("10.2", peakBlocked.BlockingReason);
        Assert.True(ReviewAnalysisLinkCoordinator.TryBuildPeakBoundedBand(10.2d, 8.0d, 13.0d, out var boundedBand, out _));
        var peakFixed = ReviewLinkCapabilities.EvaluateTarget("source_localization", snap with { Band = boundedBand }, RuntimeFor("source_localization"));
        Assert.True(peakFixed.CanApply);

        // 3. Window < 4s or > 60s -> blocked without silently changing window
        var tooLongSnap = snap with { Window = new(0.0d, 70.0d, 0, 70_000, 1000.0d, "70s") };
        Assert.False(ReviewLinkCapabilities.EvaluateTarget("source_localization", tooLongSnap, RuntimeFor("source_localization")).CanApply);

        // 4. Specparam preserves broadband fit; PAC preserves dual-freq grid; unmatched channel never falls back to Fp1
        var spPreview = ReviewLinkCapabilities.EvaluateTarget("specparam", snap, RuntimeFor("specparam"));
        Assert.True(spPreview.CanApply);
        Assert.Contains(spPreview.Outcomes, o => o.FieldName == "频段" && o.Status == LinkFieldResolutionStatus.Independent);
        var pacNoMatch = ReviewLinkCapabilities.EvaluateTarget("pac", snap with { FocusChannel = "Oz" }, RuntimeFor("pac", ["C3", "Cz"]));
        Assert.True(pacNoMatch.CanApply);
        Assert.Null(pacNoMatch.EffectiveFocusChannel);
        Assert.Contains(pacNoMatch.Outcomes, o => o.FieldName == "通道" && o.Status == LinkFieldResolutionStatus.Unsupported && o.Reason.Contains("Fp1"));

        // 5. 1b/1c duration gates (Delta connectivity >=25s, CAP/HMM >=30s, Entropy >=20s)
        var delta15Snap = snap with
        {
            Window = new(0.0d, 15.0d, 0, 15_000, 1000.0d, "15s"),
            Band = new("delta", 1.0d, 4.0d, null, "bandpass", "Delta (1–4 Hz)"),
        };
        Assert.False(ReviewLinkCapabilities.EvaluateTarget("connectivity", delta15Snap, RuntimeFor("connectivity")).CanApply);
        Assert.False(ReviewLinkCapabilities.EvaluateTarget("envelope_cap", delta15Snap, RuntimeFor("envelope_cap")).CanApply);
        Assert.False(ReviewLinkCapabilities.EvaluateTarget("gaussian_hmm", delta15Snap, RuntimeFor("gaussian_hmm")).CanApply);
        Assert.False(ReviewLinkCapabilities.EvaluateTarget("entropy", delta15Snap, RuntimeFor("entropy")).CanApply);

        // 6. Unlink band keeps locked time; closing source freezes target; programmatic sync guard prevents loops
        var afterUnlinkBand = link.UnlinkField("source_localization", LinkFieldScope.FrequencyBand);
        Assert.NotNull(afterUnlinkBand);
        Assert.True(afterUnlinkBand!.HasLockedTime);
        Assert.False(afterUnlinkBand.HasLockedBand);
        var frozen = link.OnSourcePanelClosed("psd");
        Assert.Single(frozen);
        Assert.True(frozen[0].FrozenBySourceClose);
        Assert.Equal(LinkFieldScope.None, frozen[0].FollowScope);
        using (link.BeginProgrammaticSync()) Assert.True(link.IsProgrammaticSyncActive);
        Assert.False(link.IsProgrammaticSyncActive);
    }

    [Fact]
    public void Sync_workbench_layout_persists_safely_and_falls_back_on_version_mismatch_or_forbidden_payload()
    {
        var tmp = Path.Combine(Path.GetTempPath(), $"eeg_sync_layout_{Guid.NewGuid():N}.json");
        try
        {
            var store = new SyncWorkbenchLayoutStore(tmp);
            var preset = SyncWorkbenchLayout.CreateDefaultFourPanelPreset();
            var (saved, err) = store.Save(preset);
            Assert.True(saved, err);

            var loaded = store.Load();
            Assert.False(loaded.FallbackToIndependentPanels);
            Assert.NotNull(loaded.Layout);
            Assert.Equal(4, loaded.Layout!.Panels.Count);

            // Corrupt / incompatible schema version falls back safely to independent panels
            File.WriteAllText(tmp, "{\"schema_version\":\"legacy-v0\",\"layout_id\":\"x\",\"name\":\"x\",\"time_source_panel_id\":\"psd\",\"panels\":[]}");
            var badVer = store.Load();
            Assert.True(badVer.FallbackToIndependentPanels);
            Assert.Null(badVer.Layout);

            // Forbidden raw path / ICA token rejected
            File.WriteAllText(tmp, "{\"schema_version\":\"sync-workbench-layout-v1\",\"layout_id\":\"x\",\"name\":\"D:\\\\secret.edf\",\"time_source_panel_id\":\"psd\",\"panels\":[]}");
            var forbidden = store.Load();
            Assert.True(forbidden.FallbackToIndependentPanels);
            Assert.Null(forbidden.Layout);

            // Feature gate isolated toggle for Signal Quality Center
            Assert.True(BrainPlatform.Desktop.Modules.Review.Quality.SignalQualityFeatureGate.IsSignalQualityCenterEnabled);
        }
        finally
        {
            if (File.Exists(tmp)) File.Delete(tmp);
        }
    }

    [Fact]
    public void TryMatchPresetDuration_matches_positive_presets_only()
    {
        double[] presets = [10.0d, 20.0d, 30.0d, 60.0d, 0.0d];
        Assert.True(RecordingReviewViewModel.TryMatchPresetDuration(presets, 20.0d, out var exact));
        Assert.Equal(20.0d, exact);

        Assert.True(RecordingReviewViewModel.TryMatchPresetDuration(presets, 20.02d, out var near));
        Assert.Equal(20.0d, near);

        Assert.False(RecordingReviewViewModel.TryMatchPresetDuration(presets, 17.5d, out _));
        Assert.False(RecordingReviewViewModel.TryMatchPresetDuration(presets, 0.0d, out _));
        Assert.False(RecordingReviewViewModel.TryMatchPresetDuration(presets, double.NaN, out _));
    }

    private static WindowPreviewResponse Response(long sample) => new(
        "run", "recording", sample, sample / 100d, "available", [],
        new WindowPreviewWindow("window", 0, 0, 100, "Complete", "valid", []),
        false, null, null, new Dictionary<string, System.Text.Json.JsonElement>(),
        new Dictionary<string, System.Text.Json.JsonElement>(),
        new Dictionary<string, System.Text.Json.JsonElement>(),
        new Dictionary<string, System.Text.Json.JsonElement>(), "test", "test");
}
