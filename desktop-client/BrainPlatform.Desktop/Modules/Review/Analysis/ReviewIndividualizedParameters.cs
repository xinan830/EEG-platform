using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.CorticalHai;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

public sealed class ReviewIndividualizedParameters(string algorithmId) : ObservableObject
{
    private IReadOnlyList<string> sources = [];
    private string? version;
    public string AlgorithmId => algorithmId;
    public void Initialize(RegisteredRecording recording, AlgorithmCatalogItem algorithm, HistoricalMontageDescriptor? montage)
    {
        if (algorithm.Id != AlgorithmId) throw new InvalidOperationException("算法目录与卡片身份不匹配。");
        version = algorithm.Version;
        RefreshInputOptions(recording, montage);
    }
    public void RefreshInputOptions(RegisteredRecording recording, HistoricalMontageDescriptor? montage)
    {
        sources = CorticalHaiSources.FindAvailable(montage?.Outputs.Where(output => output.Available).Select(output => output.Id)
            ?? recording.Channels, montage);
    }
    public JsonElement BuildConfig(double duration, double rate, HistoricalMontageDescriptor? montage)
    {
        if (!double.IsFinite(duration) || duration < 4 || !double.IsFinite(rate) || rate <= 100 || sources.Count is not (3 or 4))
            throw new InvalidOperationException("需要完整 Fz/Pz/Oz 来源、至少 4 秒数据和高于 100 Hz 的采样率。");
        return JsonSerializer.SerializeToElement(new
        {
            algorithm_id = AlgorithmId, scientific_version = version, channel = sources[0], channels = sources,
            mode = "dynamic", time = new { start_s = 0d, end_s = duration }, dynamic_window_s = 4d, refresh_step_s = 1d,
            low_hz = 1d, high_hz = 50d, notch_hz = 50d, analysis_montage_id = montage?.Id,
            analysis_montage_revision = montage?.Revision, analysis_montage_fingerprint = montage?.Fingerprint,
            analysis_montage_outputs = montage?.Outputs.Where(output => output.Available && sources.Contains(output.Id))
                .Select(output => new { role = output.Role, output = output.Id, unit = output.Unit }).ToArray(),
        });
    }
}
