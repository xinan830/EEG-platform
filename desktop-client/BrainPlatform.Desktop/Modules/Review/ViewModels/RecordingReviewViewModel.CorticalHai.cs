using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.CorticalHai;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    public ReviewCorticalHaiParameters CorticalHaiParameters { get; } = new();
    public CorticalHaiPresentation CorticalHaiAnalysis { get; } = new();
    public ICommand OpenCorticalHaiAnalysisCommand { get; }
}
