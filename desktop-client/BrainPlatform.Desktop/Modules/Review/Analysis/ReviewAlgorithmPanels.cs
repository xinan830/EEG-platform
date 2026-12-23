using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Montages.Domain;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

internal static class ReviewAlgorithmPanels
{
    public static IReadOnlyDictionary<string, ReviewAlgorithmPanelRegistration> Create(
        RecordingReviewViewModel viewModel,
        WorkspaceMontageSelection<MontageProfile> montageSelection)
    {
        var registrations = new[]
        {
            new ReviewAlgorithmPanelRegistration(montageSelection, "cortical_hai", "皮质与快慢波", ReviewAnalysisPanelKind.CorticalHai,
                viewModel.CorticalHaiParameters, viewModel.CorticalHaiAnalysis,
                (recording, algorithm, montage) => viewModel.CorticalHaiParameters.Initialize(recording, algorithm, montage),
                (duration, rate, montage) => viewModel.CorticalHaiParameters.BuildConfig(duration, rate, montage),
                (recording, _, montage) => viewModel.CorticalHaiParameters.RefreshInputOptions(recording, montage),
                (response, cursor) =>
                {
                    if (response is null) { viewModel.CorticalHaiAnalysis.Clear(); return; }
                    if (response.Arrays is not null && response.WindowStartSeconds is double start && response.WindowEndSeconds is double end)
                        viewModel.CorticalHaiAnalysis.Apply(Algorithms.ViewModels.CorticalHai.CorticalHaiProjection.Read(
                            response.Arrays, start, end, response.Status, response.ChannelOrder ?? []));
                    viewModel.CorticalHaiAnalysis.SetCursor(response.CursorSeconds);
                },
                client => new ReviewFullRunAnalysisAdapter(client, "cortical_hai", "1/f · HAI")),
            new ReviewAlgorithmPanelRegistration(montageSelection, "psd", "功率谱密度", ReviewAnalysisPanelKind.Psd,
                viewModel.PsdParameters, viewModel.PsdAnalysis,
                (recording, algorithm, montage) =>
                {
                    viewModel.PsdParameters.Initialize(recording, algorithm, montage);
                    viewModel.PsdAnalysis.SetChannels(viewModel.PsdParameters.Channels);
                },
                (duration, rate, montage) => viewModel.PsdParameters.BuildConfig(duration, rate, montage),
                (recording, _, montage) => viewModel.PsdParameters.RefreshInputOptions(recording, montage),
                (response, _) => viewModel.PsdAnalysis.Apply(response),
                client => new PsdReviewAnalysisAdapter(client)),
            new ReviewAlgorithmPanelRegistration(montageSelection, "rbp", "RBP 相对频段功率", ReviewAnalysisPanelKind.Rbp,
                viewModel.RbpParameters, viewModel.RbpAnalysis,
                (recording, algorithm, montage) =>
                {
                    viewModel.RbpParameters.Initialize(recording, algorithm, montage);
                    viewModel.RbpAnalysis.InitializeChannels(viewModel.RbpParameters.ResolveAnalysisChannels(montage));
                },
                (duration, rate, montage) => viewModel.RbpParameters.BuildConfig(duration, rate, montage),
                (recording, previous, montage) => viewModel.RbpParameters.RefreshInputOptions(recording, previous, montage),
                (response, _) => viewModel.RbpAnalysis.Apply(response, response?.CursorSeconds ?? viewModel.PositionSeconds),
                client => new RbpReviewAnalysisAdapter(client)),
            new ReviewAlgorithmPanelRegistration(montageSelection, "stft", "STFT 时频分析", ReviewAnalysisPanelKind.Stft,
                viewModel.StftParameters, viewModel.StftAnalysis,
                (recording, algorithm, montage) => viewModel.StftParameters.Initialize(recording, algorithm, montage),
                (duration, rate, montage) => viewModel.StftParameters.BuildConfig(duration, rate, montage),
                (recording, previous, montage) => viewModel.StftParameters.RefreshInputOptions(recording, previous, montage),
                (response, _) => viewModel.StftAnalysis.Apply(response),
                client => new ReviewFullRunAnalysisAdapter(client, "stft", "STFT")),
            Scalar("额叶 Alpha 不对称性", "FAA", viewModel.FaaParameters, viewModel.FaaAnalysis, montageSelection),
            Scalar("个体 Alpha 峰频率", "IAPF", viewModel.IapfParameters, viewModel.IapfAnalysis, montageSelection),
            Scalar("Theta/Beta 比值", "Theta/Beta", viewModel.ThetaBetaParameters, viewModel.ThetaBetaAnalysis, montageSelection),
            Scalar("经典 BrainBeat（绝对功率）", "脑节律", viewModel.BrainbeatParameters, viewModel.BrainbeatAnalysis,
                montageSelection),
            Individualized(viewModel.MeditationParameters, viewModel.MeditationAnalysis, montageSelection),
            Individualized(viewModel.FatigueParameters, viewModel.FatigueAnalysis, montageSelection),
            Individualized(viewModel.IndividualizedBrainbeatParameters, viewModel.IndividualizedBrainbeatAnalysis, montageSelection),
        };
        return registrations.ToDictionary(item => item.AlgorithmId, StringComparer.Ordinal);
    }

    private static ReviewAlgorithmPanelRegistration Individualized(ReviewIndividualizedParameters parameters,
        Algorithms.ViewModels.Individualized.IndividualizedMetricPresentation presentation,
        WorkspaceMontageSelection<MontageProfile> montageSelection) =>
        new(montageSelection, parameters.AlgorithmId, presentation.Title, ReviewAnalysisPanelKind.Individualized,
            parameters, presentation, (recording, algorithm, montage) => parameters.Initialize(recording, algorithm, montage),
            (duration, rate, montage) => parameters.BuildConfig(duration, rate, montage),
            (recording, _, montage) => parameters.RefreshInputOptions(recording, montage),
            (response, _) =>
            {
                if (response is null) { presentation.Clear(); return; }
                if (!presentation.IsFullRun)
                {
                    if (response.Arrays is not null && response.WindowStartSeconds is double start && response.WindowEndSeconds is double end)
                    {
                        var evidence = response.Evidence ?? response.Provenance
                            ?? throw new InvalidOperationException("INDIVIDUALIZED_RESULT_INVALID: 缺少窗口状态证据。");
                        var channels = response.ChannelOrder ?? (response.Provenance is { } provenance
                            ? Algorithms.ViewModels.CorticalHai.CorticalHaiProjection.ReadSources(provenance) : []);
                        presentation.Apply(Algorithms.ViewModels.Individualized.IndividualizedMetricProjection.Read(
                            parameters.AlgorithmId, response.Arrays, start, end, response.Status, channels, evidence));
                    }
                    else presentation.Clear("当前窗口不可用或正在等待 IAPF 锁定");
                }
                presentation.SetCursor(response.CursorSeconds);
            }, client => new ReviewFullRunAnalysisAdapter(client, parameters.AlgorithmId, presentation.Title));

    private static ReviewAlgorithmPanelRegistration Scalar(string title, string adapterName,
        ReviewScalarParameters parameters, ReviewScalarAnalysisViewModel presentation,
        WorkspaceMontageSelection<MontageProfile> montageSelection) =>
        new(montageSelection, parameters.AlgorithmId, title, ReviewAnalysisPanelKind.Scalar, parameters, presentation,
            (recording, algorithm, montage) => parameters.Initialize(recording, algorithm, montage),
            (duration, rate, montage) => parameters.BuildConfig(duration, rate, montage),
            (recording, previous, montage) => parameters.RefreshInputOptions(recording, previous, montage),
            (response, _) => presentation.Apply(response, parameters.Channel, parameters.SecondaryChannel),
            client => new ReviewFullRunAnalysisAdapter(client, parameters.AlgorithmId, adapterName));
}
