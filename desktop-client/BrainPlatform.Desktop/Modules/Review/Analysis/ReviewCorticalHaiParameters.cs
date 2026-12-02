using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.CorticalHai;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

/// <summary>Capture the selected montage source labels, without computing scientific values.</summary>
public sealed class ReviewCorticalHaiParameters : ObservableObject
{
    private IReadOnlyList<string> channels = [];
    private string? version;

    public void Initialize(RegisteredRecording recording, AlgorithmCatalogItem algorithm, HistoricalMontageDescriptor? montage)
    {
        version = algorithm.Version;
        RefreshInputOptions(recording, montage);
    }

    public void RefreshInputOptions(RegisteredRecording recording, HistoricalMontageDescriptor? montage)
    {
        channels = [];
        channels = CorticalHaiSources.FindAvailable(montage?.Outputs.Where(output => output.Available)
            .Select(output => output.Id) ?? recording.Channels, montage);
        RaisePropertyChanged(nameof(channels));
    }

    public JsonElement BuildConfig(double durationSeconds, double samplingRateHz, HistoricalMontageDescriptor? montage)
    {
        if (!double.IsFinite(durationSeconds) || durationSeconds < 30 || !double.IsFinite(samplingRateHz) || samplingRateHz <= 100)
            throw new InvalidOperationException("皮质/快慢波需要至少 30 秒数据和高于 100 Hz 的采样率。");
        if (channels.Count is not (3 or 4))
            throw new InvalidOperationException("皮质/快慢波来源不完整，请检查所选导联。");
        return JsonSerializer.SerializeToElement(new
        {
            algorithm_id = "cortical_hai", scientific_version = version, channel = channels[0], channels,
            mode = "dynamic", time = new { start_s = 0d, end_s = durationSeconds },
            dynamic_window_s = 30d, refresh_step_s = 5d, notch_hz = 50d,
            analysis_montage_id = montage?.Id, analysis_montage_revision = montage?.Revision,
            analysis_montage_fingerprint = montage?.Fingerprint,
            analysis_montage_outputs = montage?.Outputs.Where(output => output.Available && channels.Contains(output.Id))
                .Select(output => new { role = output.Role, output = output.Id, unit = output.Unit }).ToArray(),
        });
    }
}
