using System.Globalization;
using System.Net.Http;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public sealed partial class HttpAlgorithmClient : ISpikeNet2IedClient
{
    public async Task<IReadOnlyList<IedStageSummary>> GetSleepDistributionAsync(
        string runId, string versionId, IedSleepRequest request, CancellationToken ct) =>
        await SendAsync<List<IedStageSummary>>(HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(request.RecordingId))}/ied/runs/{Uri.EscapeDataString(RequireId(runId))}/versions/{Uri.EscapeDataString(RequireId(versionId))}/sleep",
            request, ct).ConfigureAwait(false);

    public Task<SpikeNet2EligibilityResponse> GetSpikeNet2EligibilityAsync(
        string recordingId, bool runSelfTest = true, CancellationToken cancellationToken = default) =>
        SendAsync<SpikeNet2EligibilityResponse>(
            HttpMethod.Get,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/ied/eligibility?run_self_test={(runSelfTest ? "true" : "false")}",
            null,
            cancellationToken);

    public async Task<IReadOnlyList<SpikeNet2RunResponse>> ListSpikeNet2RunsAsync(
        string recordingId, CancellationToken cancellationToken = default) =>
        await SendAsync<List<SpikeNet2RunResponse>>(
            HttpMethod.Get,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/ied/runs",
            null,
            cancellationToken).ConfigureAwait(false);

    public Task<SpikeNet2RunResponse> StartSpikeNet2RunAsync(
        string recordingId, SpikeNet2CreateRunRequest request, CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return SendAsync<SpikeNet2RunResponse>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/ied/runs",
            request,
            cancellationToken);
    }

    public Task<SpikeNet2RunResponse> GetSpikeNet2RunAsync(
        string recordingId, string runId, CancellationToken cancellationToken = default) =>
        SendAsync<SpikeNet2RunResponse>(
            HttpMethod.Get,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/ied/runs/{Uri.EscapeDataString(RequireId(runId))}",
            null,
            cancellationToken);

    public Task<SpikeNet2RunResponse> CancelSpikeNet2RunAsync(
        string recordingId, string runId, CancellationToken cancellationToken = default) =>
        SendAsync<SpikeNet2RunResponse>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/ied/runs/{Uri.EscapeDataString(RequireId(runId))}/cancel",
            null,
            cancellationToken);

    public async Task<IReadOnlyList<SpikeNet2WindowScoreDto>> GetSpikeNet2ScoresAsync(
        string recordingId, string runId, double? startS = null, double? endS = null,
        int offset = 0, int limit = 2000, CancellationToken cancellationToken = default)
    {
        var query = new List<string>
        {
            $"offset={Math.Max(0, offset)}",
            $"limit={Math.Clamp(limit, 1, 5000)}",
        };
        if (startS.HasValue) query.Add($"start_s={startS.Value.ToString("R", CultureInfo.InvariantCulture)}");
        if (endS.HasValue) query.Add($"end_s={endS.Value.ToString("R", CultureInfo.InvariantCulture)}");
        return await SendAsync<List<SpikeNet2WindowScoreDto>>(
            HttpMethod.Get,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/ied/runs/{Uri.EscapeDataString(RequireId(runId))}/scores?{string.Join("&", query)}",
            null,
            cancellationToken).ConfigureAwait(false);
    }

    public Task<SpikeNet2CandidateVersionDto> CreateSpikeNet2CandidateVersionAsync(
        string recordingId, string runId, SpikeNet2CreateCandidateVersionRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return SendAsync<SpikeNet2CandidateVersionDto>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/ied/runs/{Uri.EscapeDataString(RequireId(runId))}/candidates",
            request,
            cancellationToken);
    }

    public Task<SpikeNet2CandidatePageResponse> GetSpikeNet2CandidatesAsync(
        string recordingId, string runId, string? versionId = null,
        double? displayMinScore = null, string? reviewStatus = null,
        int page = 1, int pageSize = 50, CancellationToken cancellationToken = default)
    {
        var query = new List<string>
        {
            $"page={Math.Max(1, page)}",
            $"page_size={Math.Clamp(pageSize, 1, 500)}",
        };
        if (!string.IsNullOrWhiteSpace(versionId)) query.Add($"version_id={Uri.EscapeDataString(versionId)}");
        if (displayMinScore.HasValue) query.Add($"display_min_score={displayMinScore.Value.ToString("R", CultureInfo.InvariantCulture)}");
        if (!string.IsNullOrWhiteSpace(reviewStatus) && reviewStatus != "all")
            query.Add($"review_status={Uri.EscapeDataString(reviewStatus)}");
        return SendAsync<SpikeNet2CandidatePageResponse>(
            HttpMethod.Get,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/ied/runs/{Uri.EscapeDataString(RequireId(runId))}/candidates?{string.Join("&", query)}",
            null,
            cancellationToken);
    }

    public Task<SpikeNet2ReviewRevisionDto> PatchSpikeNet2ReviewAsync(
        string recordingId, string eventId, SpikeNet2ReviewPatchRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return SendAsync<SpikeNet2ReviewRevisionDto>(
            HttpMethod.Patch,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/ied/candidates/{Uri.EscapeDataString(RequireId(eventId))}/review",
            request,
            cancellationToken);
    }

    public Task<SpikeNet2MarkerWriteResultDto> WriteSpikeNet2EventMarkerAsync(
        string recordingId, string eventId, CancellationToken cancellationToken = default) =>
        SendAsync<SpikeNet2MarkerWriteResultDto>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/ied/candidates/{Uri.EscapeDataString(RequireId(eventId))}/marker",
            null,
            cancellationToken);

    public Task<SpikeNet2ExportResponse> ExportSpikeNet2JsonAsync(
        string recordingId, string runId, string? versionId = null,
        double? displayMinScore = null, bool includeFreeNotes = false,
        CancellationToken cancellationToken = default)
    {
        var query = BuildSpikeNet2ExportQuery("json", versionId, displayMinScore, includeFreeNotes);
        return SendAsync<SpikeNet2ExportResponse>(
            HttpMethod.Get,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/ied/runs/{Uri.EscapeDataString(RequireId(runId))}/export?{query}",
            null,
            cancellationToken);
    }

    public async Task<string> ExportSpikeNet2CsvAsync(
        string recordingId, string runId, string? versionId = null,
        double? displayMinScore = null, bool includeFreeNotes = false,
        CancellationToken cancellationToken = default)
    {
        var query = BuildSpikeNet2ExportQuery("csv", versionId, displayMinScore, includeFreeNotes);
        var path = $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/ied/runs/{Uri.EscapeDataString(RequireId(runId))}/export?{query}";
        using var response = await httpClient.GetAsync(path, cancellationToken).ConfigureAwait(false);
        response.EnsureSuccessStatusCode();
        return await response.Content.ReadAsStringAsync(cancellationToken).ConfigureAwait(false);
    }

    private static string BuildSpikeNet2ExportQuery(
        string format, string? versionId, double? displayMinScore, bool includeFreeNotes)
    {
        var query = new List<string>
        {
            $"format={Uri.EscapeDataString(format)}",
            $"include_free_notes={(includeFreeNotes ? "true" : "false")}",
        };
        if (!string.IsNullOrWhiteSpace(versionId)) query.Add($"version_id={Uri.EscapeDataString(versionId)}");
        if (displayMinScore.HasValue) query.Add($"display_min_score={displayMinScore.Value.ToString("R", CultureInfo.InvariantCulture)}");
        return string.Join("&", query);
    }
}
