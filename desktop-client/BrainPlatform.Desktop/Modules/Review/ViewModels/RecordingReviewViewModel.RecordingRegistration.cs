using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class RecordingReviewViewModel
{
    private async Task<RegisteredRecording> EnsureRegisteredAnalysisRecordingAsync(
        ReviewAnalysisCoordinator coordinator, CancellationToken token)
    {
        if (analysisRecording is { } existing) return existing;
        await recordingRegistrationGate.WaitAsync(token);
        try
        {
            if (analysisRecording is { } doubleChecked) return doubleChecked;
            if (analysisRecordingDirectory is null)
                throw new InvalidOperationException("当前回溯记录缺少可用于算法分析的来源身份。");
            analysisRecording = await coordinator.RegisterAsync(analysisRecordingDirectory, token,
                montageSelection.AvailableMontages.ToArray());
            RaisePropertyChanged(nameof(CanConfirmRawReference));
            RaisePropertyChanged(nameof(RawInputLabel));
            RaisePropertyChanged(nameof(RawReferenceHint));
            RaisePropertyChanged(nameof(CommonReferenceConfirmed));
            return analysisRecording;
        }
        finally { recordingRegistrationGate.Release(); }
    }

}
