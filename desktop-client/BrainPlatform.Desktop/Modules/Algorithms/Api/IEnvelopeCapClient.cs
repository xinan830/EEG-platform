using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface IEnvelopeCapClient
{
    Task<EnvelopeCapAnalyzeResponse> AnalyzeEnvelopeCapAsync(
        string recordingId,
        EnvelopeCapAnalyzeRequest request,
        CancellationToken cancellationToken = default);
}
