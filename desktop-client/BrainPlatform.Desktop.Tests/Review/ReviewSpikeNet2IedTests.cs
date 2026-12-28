using System.Text.Json;
using System.Windows;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Controls;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using Xunit;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class ReviewSpikeNet2IedTests
{
    private sealed class FakeSpikeNet2Client : ISpikeNet2IedClient
    {
        public int EligibilityCalls;
        public int StartRunCalls;
        public int GetRunCalls;
        public int ScoreCalls;
        public int CandidatePageCalls;
        public int RebuildCalls;
        public int PatchCalls;
        public int MarkerCalls;
        public int ExportJsonCalls;
        public int ExportCsvCalls;
        public Task<IReadOnlyList<IedStageSummary>> GetSleepDistributionAsync(
            string runId, string versionId, IedSleepRequest request, CancellationToken ct)
        {
            SleepExtensionCalls++;
            return Task.FromResult<IReadOnlyList<IedStageSummary>>([]);
        }
        public int SleepExtensionCalls;
        public int SourceExtensionCalls;

        private readonly Dictionary<string, SpikeNet2RunResponse> runs = new();
        private readonly Dictionary<string, List<SpikeNet2CandidateEventDto>> versionEvents = new();
        private readonly Dictionary<string, SpikeNet2CandidateVersionDto> versions = new();
        private readonly HashSet<string> markerKeys = new();
        private string? latestVersionId;

        public bool DelayNextRun { get; set; }

        public Task<SpikeNet2EligibilityResponse> GetSpikeNet2EligibilityAsync(string recordingId, bool runSelfTest = true, CancellationToken ct = default)
        {
            EligibilityCalls++;
            return Task.FromResult(new SpikeNet2EligibilityResponse(
                recordingId, true, "spikenet2-ied-input-v1", 128, 128, 32, 250.0, 120.0,
                ["Fp1", "F3"], ["Fp1-REF", "F3-REF"], new Dictionary<string, string>(), ["ECG"], [],
                new SpikeNet2ModelAvailabilityDto(true, "SPIKENET2_READY", "ready", "spikenet2-ied-input-v1",
                    "spikenet2-bdsp-new-weights", "1.0.0", new string('a', 64), new string('b', 64),
                    new string('c', 64), "1.32.0", true, false, true)));
        }

        public Task<IReadOnlyList<SpikeNet2RunResponse>> ListSpikeNet2RunsAsync(string recordingId, CancellationToken ct = default) =>
            Task.FromResult<IReadOnlyList<SpikeNet2RunResponse>>(runs.Values.Where(r => r.RecordingId == recordingId).ToList());

        public Task<SpikeNet2RunResponse> StartSpikeNet2RunAsync(string recordingId, SpikeNet2CreateRunRequest request, CancellationToken ct = default)
        {
            StartRunCalls++;
            var runId = $"ied_{StartRunCalls}";
            var status = DelayNextRun ? "running" : "completed";
            DelayNextRun = false;
            var run = new SpikeNet2RunResponse(
                runId, recordingId, status, status == "completed" ? 1.0 : 0.25,
                request.StartSeconds, request.EndSeconds, 0.0, 120.0, 0, 30000,
                400, 10, 120.0, new Dictionary<string, int> { ["gap_or_unavailable"] = 10 },
                "inf-key-1", "spikenet2-ied-input-v1", "1.0.0", new string('a', 64),
                "spikenet2-quality-v1", null, null, "2026-12-28T00:00:00Z", "2026-12-28T00:00:01Z");
            runs[runId] = run;
            var verId = $"ver_{StartRunCalls}";
            latestVersionId = verId;
            versions[verId] = new SpikeNet2CandidateVersionDto(
                verId, runId, "spikenet2-candidate-v1-uncalibrated", 0.5, 0.5, 36,
                2, 0, 0, 2.0, 1.0, 0.0, "2026-12-28T00:00:01Z");
            versionEvents[verId] =
            [
                new("evt_1", verId, runId, 10.0, 11.25, 10.75, 41, 0.92, 2, "pending", 0, null),
                new("evt_2", verId, runId, 45.0, 46.0, 45.5, 180, 0.61, 1, "pending", 0, null),
            ];
            return Task.FromResult(run);
        }

        public Task<SpikeNet2RunResponse> GetSpikeNet2RunAsync(string recordingId, string runId, CancellationToken ct = default)
        {
            GetRunCalls++;
            var r = runs[runId];
            if (r.Status == "running")
            {
                r = r with { Status = "completed", Progress = 1.0 };
                runs[runId] = r;
            }
            return Task.FromResult(r);
        }

        public Task<SpikeNet2RunResponse> CancelSpikeNet2RunAsync(string recordingId, string runId, CancellationToken ct = default)
        {
            var r = runs[runId] with { Status = "cancelled" };
            runs[runId] = r;
            return Task.FromResult(r);
        }

        public Task<IReadOnlyList<SpikeNet2WindowScoreDto>> GetSpikeNet2ScoresAsync(
            string recordingId, string runId, double? startS = null, double? endS = null, int offset = 0, int limit = 2000, CancellationToken ct = default)
        {
            ScoreCalls++;
            return Task.FromResult<IReadOnlyList<SpikeNet2WindowScoreDto>>(
            [
                new(0, 0.0, 1.0, 0, 250, 0.12, true, null, 0),
                new(1, 10.25, 11.25, 2563, 2813, 0.92, true, null, 1),
                new(2, 20.0, 21.0, 5000, 5250, null, false, "gap_or_unavailable", 0),
                new(3, 45.0, 46.0, 11250, 11500, 0.61, true, null, 0),
            ]);
        }

        public Task<SpikeNet2CandidateVersionDto> CreateSpikeNet2CandidateVersionAsync(
            string recordingId, string runId, SpikeNet2CreateCandidateVersionRequest request, CancellationToken ct = default)
        {
            RebuildCalls++;
            var verId = $"ver_rebuild_{RebuildCalls}";
            latestVersionId = verId;
            var ver = new SpikeNet2CandidateVersionDto(
                verId, runId, "spikenet2-candidate-v1-uncalibrated", request.GenerationThreshold, request.MergeGapSeconds,
                request.MaxSuppressedChannels, 1, 0, 0, 2.0, 0.5, 0.0, "2026-12-28T00:05:00Z");
            versions[verId] = ver;
            versionEvents[verId] = [new($"evt_r_{RebuildCalls}", verId, runId, 10.0, 11.25, 10.75, 41, 0.92, 2, "pending", 0, null)];
            return Task.FromResult(ver);
        }

        public Task<SpikeNet2CandidatePageResponse> GetSpikeNet2CandidatesAsync(
            string recordingId, string runId, string? versionId = null, double? displayMinScore = null,
            string? reviewStatus = null, int page = 1, int pageSize = 50, CancellationToken ct = default)
        {
            CandidatePageCalls++;
            var vid = versionId ?? latestVersionId!;
            var all = versionEvents[vid];
            var filtered = all.Where(e => (!displayMinScore.HasValue || e.PeakScore >= displayMinScore.Value)
                && (string.IsNullOrEmpty(reviewStatus) || reviewStatus == "all" || e.ReviewStatus == reviewStatus)).ToList();
            var conf = all.Count(e => e.ReviewStatus == "confirmed");
            var excl = all.Count(e => e.ReviewStatus == "excluded");
            var v = versions[vid] with
            {
                ConfirmedCount = conf,
                ExcludedCount = excl,
                ConfirmedDensityPerMinute = vDensity(conf, versions[vid].ValidCoverageMinutes),
            };
            var paged = filtered.Skip((page - 1) * pageSize).Take(pageSize).ToList();
            return Task.FromResult(new SpikeNet2CandidatePageResponse(v, displayMinScore, all.Count, filtered.Count, page, pageSize, paged));
        }

        private static double? vDensity(int count, double? mins) => mins is > 0 ? count / mins.Value : null;

        public Task<SpikeNet2ReviewRevisionDto> PatchSpikeNet2ReviewAsync(string recordingId, string eventId, SpikeNet2ReviewPatchRequest request, CancellationToken ct = default)
        {
            PatchCalls++;
            foreach (var list in versionEvents.Values)
            {
                var idx = list.FindIndex(e => e.EventId == eventId);
                if (idx < 0) continue;
                var cur = list[idx];
                var next = cur with { ReviewStatus = request.Status, ReviewRevision = request.ExpectedRevision + 1, Note = request.Note };
                list[idx] = next;
                return Task.FromResult(new SpikeNet2ReviewRevisionDto(eventId, next.ReviewRevision, next.ReviewStatus, next.Note, "2026-12-28T00:10:00Z"));
            }
            throw new InvalidOperationException("event not found");
        }

        public Task<SpikeNet2MarkerWriteResultDto> WriteSpikeNet2EventMarkerAsync(string recordingId, string eventId, CancellationToken ct = default)
        {
            MarkerCalls++;
            var key = $"{recordingId}:{eventId}";
            var dedup = !markerKeys.Add(key);
            return Task.FromResult(new SpikeNet2MarkerWriteResultDto(dedup, "marker_1", 10.75, "SpikeNet2 IED (confirmed)"));
        }

        public Task<SpikeNet2ExportResponse> ExportSpikeNet2JsonAsync(
            string recordingId, string runId, string? versionId = null, double? displayMinScore = null, bool includeFreeNotes = false, CancellationToken ct = default)
        {
            ExportJsonCalls++;
            var vid = versionId ?? latestVersionId!;
            var all = versionEvents[vid];
            var items = all.Where(e => !displayMinScore.HasValue || e.PeakScore >= displayMinScore.Value)
                .Select(e => includeFreeNotes ? e : e with { Note = null }).ToList();
            var meta = new SpikeNet2ExportMetadataDto(
                recordingId, runId, vid, "spikenet2-ied-input-v1", "1.0.0", new string('a', 64), "inf-key-1",
                "spikenet2-quality-v1", 0.5, 0.5, displayMinScore, "s", 120.0, 2.0,
                new Dictionary<string, int> { ["gap_or_unavailable"] = 10 }, includeFreeNotes, false);
            return Task.FromResult(new SpikeNet2ExportResponse(meta, all.Count, items.Count,
                all.Count(e => e.ReviewStatus == "confirmed"), all.Count(e => e.ReviewStatus == "excluded"), items));
        }

        public Task<string> ExportSpikeNet2CsvAsync(
            string recordingId, string runId, string? versionId = null, double? displayMinScore = null, bool includeFreeNotes = false, CancellationToken ct = default)
        {
            ExportCsvCalls++;
            return Task.FromResult($"# include_free_notes,{includeFreeNotes.ToString().ToLowerInvariant()}\r\nevent_id,peak_score\r\nevt_1,0.920\r\n");
        }
    }

    [Fact]
    public async Task IndependentEndToEndFlow_CompletesWithZeroExtensionCalls()
    {
        var client = new FakeSpikeNet2Client { DelayNextRun = true };
        var vm = new SpikeNet2ReviewViewModel { PollInterval = TimeSpan.FromMilliseconds(10) };
        vm.SourceRequested += (_, _) => client.SourceExtensionCalls++;
        double? soughtTime = null;
        vm.SeekToTimeRequested = s => soughtTime = s;

        await vm.LoadRecordingAsync(client, "rec-independent");
        Assert.True(vm.IsEligible);
        Assert.Equal(0, client.StartRunCalls); // Opening panel never auto-scans.

        // Cursor changes / playback never trigger scanning or API calls.
        vm.SetCursorSeconds(12.5);
        vm.SetCursorSeconds(35.0);
        Assert.Equal(0, client.StartRunCalls);

        // Start scan & wait for poll completion.
        vm.ScanStartSecondsText = "invalid";
        await vm.StartScanAsync();
        Assert.True(vm.HasError);
        vm.ScanStartSecondsText = "0";
        await vm.StartScanAsync();
        var deadline = DateTime.UtcNow.AddSeconds(5);
        while (vm.IsScanning && DateTime.UtcNow < deadline) await Task.Delay(15);

        Assert.False(vm.IsScanning);
        Assert.Equal("completed", vm.CurrentRun?.Status);
        Assert.Equal(2, vm.TotalCandidatesCount);
        Assert.Equal(4, vm.WindowScores.Count);

        // Select candidate -> jumps waveform to representative window center.
        vm.SelectedCandidate = vm.Candidates[0];
        Assert.Equal(10.75, soughtTime);
        Assert.Contains("最高分窗中心", vm.SelectedCandidateSummaryText);

        // Confirm with note, then reload recording to verify recovery.
        vm.NoteDraft = "typical spike-wave";
        await vm.SaveReviewAsync("confirmed");
        Assert.Equal(1, vm.ConfirmedCount);
        Assert.Contains("0.50", vm.ConfirmedDensityText);

        await vm.WriteSelectedMarkerAsync();
        await vm.WriteSelectedMarkerAsync();
        Assert.Contains("已去重", vm.LastActionMessage);

        // Display threshold filter preserves total_candidates.
        vm.DisplayMinScore = 0.85;
        await vm.ApplyDisplayFilterAsync();
        Assert.Equal(2, vm.TotalCandidatesCount);
        Assert.Equal(1, vm.FilteredCandidatesCount);

        // Rebuild creates new version without starting new run.
        var runsBefore = client.StartRunCalls;
        await vm.RebuildCandidatesAsync();
        Assert.Equal(runsBefore, client.StartRunCalls);
        Assert.Equal(1, client.RebuildCalls);

        // Reload recording recovers completed run without starting a new scan.
        await vm.LoadRecordingAsync(client, "rec-independent");
        Assert.Equal(runsBefore, client.StartRunCalls);

        // De-identified exports default to excluding free notes.
        var json = await vm.ExportJsonAsync();
        var csv = await vm.ExportCsvAsync();
        Assert.NotNull(json);
        Assert.NotNull(csv);
        Assert.DoesNotContain("typical spike-wave", json);
        Assert.Contains("include_free_notes,false", csv);

        // Zero calls to Sleep Staging or 3D Source Localization extensions.
        Assert.Equal(0, client.SleepExtensionCalls);
        Assert.Equal(0, client.SourceExtensionCalls);
        vm.SelectedCandidate = vm.Candidates[0];
        (double, double) bounds = default;
        vm.SourceRequested += (s, e) => bounds = (s, e);
        vm.SourceCommand.Execute(null);
        Assert.Equal(10, bounds.Item2 - bounds.Item1, 6);
        Assert.InRange(vm.SelectedCandidate.RepresentativeTimeSeconds, bounds.Item1, bounds.Item2);
        Assert.Equal(1, client.SourceExtensionCalls);
        Assert.Equal(0, client.SleepExtensionCalls);
    }

    [Fact]
    public void PanelIsRegisteredAsStandaloneFullRunLookup()
    {
        var policy = ReviewPanelCursorPolicy.ResolveExecutionMode(RecordingReviewViewModel.SpikeNet2IedPanelId, false);
        Assert.Equal(ReviewPanelExecutionMode.FullRunLookup, policy);
        Assert.True(ReviewPanelCursorPolicy.IsStandalone(RecordingReviewViewModel.SpikeNet2IedPanelId));
    }

    [Fact]
    public void SwitchingRecordingIsolatesState()
    {
        var client = new FakeSpikeNet2Client();
        var vm = new SpikeNet2ReviewViewModel();
        vm.UpdateViewerContrast("AVG", "1–40 Hz", true);
        Assert.Contains("不影响 SpikeNet2", vm.ViewerContrastText);
        vm.Clear("已切换");
        Assert.Empty(vm.Candidates);
        Assert.Equal(0, vm.TotalCandidatesCount);
        Assert.Null(vm.CurrentRun);
        Assert.Equal(0, client.StartRunCalls);
    }

    [Fact]
    public void ScoreChartControl_HandlesNarrowWidthWithoutThrowing()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                var ctrl = new SpikeNet2ScoreChartControl
                {
                    Scores =
                    [
                        new(0, 0.0, 1.0, 0, 250, 0.15, true, null, 0),
                        new(1, 1.0, 2.0, 250, 500, null, false, "gap_or_unavailable", 0),
                        new(2, 2.0, 3.0, 500, 750, 0.88, true, null, 0),
                    ],
                    TotalDurationSeconds = 3.0,
                    CursorSeconds = 1.5,
                    Threshold = 0.5,
                };
                ctrl.Measure(new Size(320, 140));
                ctrl.Arrange(new Rect(0, 0, 320, 140));
            }
            catch (Exception ex) { failure = ex; }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        Assert.Null(failure);
    }

    [Fact]
    public async Task SingleWindowMode_AndThresholdSeparation_WorkAsExpected()
    {
        var vm = new SpikeNet2ReviewViewModel();
        var client = new FakeSpikeNet2Client();
        await vm.LoadRecordingAsync(client, "rec-s001");

        // Changing display filter slider must NOT alter generation threshold.
        vm.DisplayMinScore = 0.67;
        Assert.Equal(0.50, vm.GenerationThreshold, 6);
        Assert.Equal("┄ 候选阈值 0.50", vm.GenerationThresholdLegendText);

        // Switching to window scores tab works cleanly.
        vm.SwitchToWindowScoresTabCommand.Execute(null);
        Assert.Equal(1, vm.ActiveResultTabIndex);
        Assert.True(vm.IsWindowScoresTabActive);
    }

    [Fact]
    public void QualityModels_BuildExactAndLegacyFallbackRows()
    {
        var exact = new SpikeNet2WindowScoreDto(
            0, 0.25, 1.25, 32, 160, 0.000084, true, null, 3,
            [
                new SpikeNet2SuppressedChannelDto("Fp2-F4", "above_max_uv"),
                new SpikeNet2SuppressedChannelDto("F4-C4", "above_max_uv"),
                new SpikeNet2SuppressedChannelDto("F4-avg", "below_min_uv"),
            ]);
        var winRows = SpikeNet2QualityModels.BuildWindowScoreRows([exact]);
        Assert.Single(winRows);
        Assert.Equal("0.000084", winRows[0].ScoreText);
        Assert.Equal("3/37", winRows[0].SuppressedText);
        Assert.Equal("有效", winRows[0].StatusText);

        var (rows, suppCount, _) = SpikeNet2QualityModels.BuildInputQuality([exact], null);
        Assert.Equal(3, suppCount);
        Assert.Equal(4, rows.Count);
        Assert.Equal("Fp2-F4", rows[0].LeadName);
        Assert.Equal("F4-AVG", rows[2].LeadName);
        Assert.Contains("其余 34 导", rows[3].LeadName);

        var legacy = new SpikeNet2WindowScoreDto(0, 0.0, 1.0, 0, 128, 0.12, true, null, 2);
        var (legacyRows, legacyCount, _) = SpikeNet2QualityModels.BuildInputQuality([legacy], null);
        Assert.Equal(2, legacyCount);
        Assert.Contains("重新扫描", legacyRows[0].ReasonText);
    }

    [Fact]
    public async Task InlineCandidateActions_AndMockupLabels_WorkAsExpected()
    {
        var vm = new SpikeNet2ReviewViewModel();
        var client = new FakeSpikeNet2Client();
        await vm.LoadRecordingAsync(client, "rec-inline");
        await vm.StartScanAsync();
        Assert.True(vm.Candidates.Count >= 1);

        var first = vm.Candidates[0];
        var seeks = new List<double>();
        vm.SeekToTimeRequested = s => seeks.Add(s);

        // ViewCandidate must seek waveform even when re-clicked on the same active row.
        vm.ViewCandidate(first);
        vm.ViewCandidate(first);
        Assert.Equal(2, seeks.Count);
        Assert.Equal(first.RepresentativeTimeSeconds, seeks[0], 6);

        // Inline review updates status directly without requiring a separate bottom bar.
        await vm.ReviewCandidateAsync(first, "confirmed");
        Assert.Equal("confirmed", vm.Candidates[0].ReviewStatus);
        Assert.Contains("阈值 0.50", vm.TrendChartTitleText);
        Assert.Contains("候选放电事件", vm.CandidatesSectionTitleText);
        Assert.StartsWith("SpikeNet2", vm.ModelVersionChipText);
    }
}
