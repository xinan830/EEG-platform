using System.Net.Http;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public sealed partial class HttpAlgorithmClient
{
    public Task<IapfFitResponse> GetIapfFitAsync(string runId, double? cursorSeconds, CancellationToken token)
    {
        if (cursorSeconds is double cursor && (!double.IsFinite(cursor) || cursor < 0))
            throw new ArgumentOutOfRangeException(nameof(cursorSeconds));
        var query = cursorSeconds is double value
            ? $"?cursor_s={value.ToString("R", System.Globalization.CultureInfo.InvariantCulture)}" : "";
        return SendAsync<IapfFitResponse>(HttpMethod.Get,
            $"api/runs/{Uri.EscapeDataString(RequireId(runId))}/iapf-fit{query}", null, token);
    }

    public Task<StructuredPreviewPage> GetStructuredPreviewPageAsync(
        string runId, int startWindow, int maxCells, CancellationToken cancellationToken) =>
        GetStructuredPreviewPageAsync(runId, startWindow, maxCells, null, null, cancellationToken);

    public Task<StructuredPreviewPage> GetStructuredPreviewPageAsync(
        string runId, int startWindow, int maxCells, string? evidenceMode, string? arrayKeys, CancellationToken cancellationToken)
    {
        if (startWindow < 0) throw new ArgumentOutOfRangeException(nameof(startWindow));
        if (maxCells is < 1 or > 1_000_000) throw new ArgumentOutOfRangeException(nameof(maxCells));
        var query = $"start_window={startWindow}&max_cells={maxCells}";
        if (!string.IsNullOrWhiteSpace(evidenceMode))
            query += $"&evidence_mode={Uri.EscapeDataString(evidenceMode)}";
        if (!string.IsNullOrWhiteSpace(arrayKeys))
            query += $"&array_keys={Uri.EscapeDataString(arrayKeys)}";
        return SendAsync<StructuredPreviewPage>(HttpMethod.Get,
            $"api/runs/{Uri.EscapeDataString(RequireId(runId))}/structured-preview-page?{query}",
            null, cancellationToken);
    }
}
