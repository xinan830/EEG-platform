namespace BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

public sealed record ReviewWaveformLinkHighlight(
    double StartSeconds,
    double EndSeconds,
    string Label,
    string Tooltip,
    bool IsFollowingCursor);
