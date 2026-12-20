namespace BrainPlatform.Desktop.Modules.Review.Quality;

/// <summary>Isolated feature gate for EEG Signal Quality Assessment Center (G2 rollback disables only this page).</summary>
public static class SignalQualityFeatureGate
{
    public static bool IsSignalQualityCenterEnabled { get; set; } = true;
}
