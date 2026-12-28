using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface ISpikeNet2IedClient
{
    Task<IReadOnlyList<IedStageSummary>> GetSleepDistributionAsync(
        string runId, string versionId, IedSleepRequest request, CancellationToken ct);

    Task<SpikeNet2EligibilityResponse> GetSpikeNet2EligibilityAsync(
        string recordingId, bool runSelfTest = true, CancellationToken cancellationToken = default);

    Task<IReadOnlyList<SpikeNet2RunResponse>> ListSpikeNet2RunsAsync(
        string recordingId, CancellationToken cancellationToken = default);

    Task<SpikeNet2RunResponse> StartSpikeNet2RunAsync(
        string recordingId, SpikeNet2CreateRunRequest request, CancellationToken cancellationToken = default);

    Task<SpikeNet2RunResponse> GetSpikeNet2RunAsync(
        string recordingId, string runId, CancellationToken cancellationToken = default);

    Task<SpikeNet2RunResponse> CancelSpikeNet2RunAsync(
        string recordingId, string runId, CancellationToken cancellationToken = default);

    Task<IReadOnlyList<SpikeNet2WindowScoreDto>> GetSpikeNet2ScoresAsync(
        string recordingId, string runId, double? startS = null, double? endS = null,
        int offset = 0, int limit = 2000, CancellationToken cancellationToken = default);

    Task<SpikeNet2CandidateVersionDto> CreateSpikeNet2CandidateVersionAsync(
        string recordingId, string runId, SpikeNet2CreateCandidateVersionRequest request,
        CancellationToken cancellationToken = default);

    Task<SpikeNet2CandidatePageResponse> GetSpikeNet2CandidatesAsync(
        string recordingId, string runId, string? versionId = null,
        double? displayMinScore = null, string? reviewStatus = null,
        int page = 1, int pageSize = 50, CancellationToken cancellationToken = default);

    Task<SpikeNet2ReviewRevisionDto> PatchSpikeNet2ReviewAsync(
        string recordingId, string eventId, SpikeNet2ReviewPatchRequest request,
        CancellationToken cancellationToken = default);

    Task<SpikeNet2MarkerWriteResultDto> WriteSpikeNet2EventMarkerAsync(
        string recordingId, string eventId, CancellationToken cancellationToken = default);

    Task<SpikeNet2ExportResponse> ExportSpikeNet2JsonAsync(
        string recordingId, string runId, string? versionId = null,
        double? displayMinScore = null, bool includeFreeNotes = false,
        CancellationToken cancellationToken = default);

    Task<string> ExportSpikeNet2CsvAsync(
        string recordingId, string runId, string? versionId = null,
        double? displayMinScore = null, bool includeFreeNotes = false,
        CancellationToken cancellationToken = default);
}
