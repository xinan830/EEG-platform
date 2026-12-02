using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Individualized;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    public ReviewIndividualizedParameters MeditationParameters { get; } = new("meditation_feedback");
    public ReviewIndividualizedParameters FatigueParameters { get; } = new("fatigue_index");
    public ReviewIndividualizedParameters IndividualizedBrainbeatParameters { get; } = new("brainbeat_individualized");
    public IndividualizedMetricPresentation MeditationAnalysis { get; } = new("meditation_feedback");
    public IndividualizedMetricPresentation FatigueAnalysis { get; } = new("fatigue_index");
    public IndividualizedMetricPresentation IndividualizedBrainbeatAnalysis { get; } = new("brainbeat_individualized");
    public ICommand OpenMeditationAnalysisCommand { get; }
    public ICommand OpenFatigueAnalysisCommand { get; }
    public bool IsMeditationSlotOpen => GetOpenSlot("meditation_feedback") is not null;
    public bool IsFatigueSlotOpen => GetOpenSlot("fatigue_index") is not null;

    private IndividualizedMetricPresentation? ResolveIndividualized(string id) => id switch
    {
        "meditation_feedback" => MeditationAnalysis, "fatigue_index" => FatigueAnalysis,
        "brainbeat_individualized" => IndividualizedBrainbeatAnalysis, _ => null,
    };
}
