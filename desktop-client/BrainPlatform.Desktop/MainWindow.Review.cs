using System.Windows;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;
using BrainPlatform.Desktop.Modules.Acquisition.Views;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Projects.Api;
using BrainPlatform.Desktop.Modules.Recordings.Access;
using RecordingReviewView = BrainPlatform.Desktop.Modules.Review.Views.RecordingReviewView;

namespace BrainPlatform.Desktop;

public partial class MainWindow
{
    private bool isOpeningReview;

    public async Task ShowRecordingReviewViewAsync(ProjectRecordingRow recording, IEnumerable<MontageProfile> profiles)
    {
        if (isOpeningReview)
        {
            reviewSessionWindow?.Activate();
            return;
        }
        isOpeningReview = true;
        try { await OpenRecordingReviewAsync(recording, profiles); }
        finally { isOpeningReview = false; }
    }

    private async Task OpenRecordingReviewAsync(
        ProjectRecordingRow recording,
        IEnumerable<MontageProfile> profiles)
    {
        ArgumentNullException.ThrowIfNull(recording);
        if (reviewSessionWindow is { IsLoaded: true })
        {
            reviewSessionWindow.Activate();
            if (DataContext is DesktopWorkspaceViewModel activeWorkspace)
            {
                activeWorkspace.Notifications.PublishWarning("已有一个数据回溯窗口，请先关闭后再打开另一条记录。");
            }
            return;
        }

        var sourceId = recording.SourceKind == "backend" ? recording.RecordingId : recording.SessionId;
        if (!Guid.TryParseExact(sourceId, "N", out var expectedSessionId))
        {
            throw new RecordingReadException("RECORDING_IDENTITY_INVALID", "所选录音的会话标识无效。");
        }

        if (DataContext is not DesktopWorkspaceViewModel workspace)
            throw new InvalidOperationException("工作区尚未初始化，无法打开录音回溯。");

        IRecordingAccessSession loadedRecording;
        RegisteredRecording? registeredAnalysisRecording = null;
        if (recording.SourceKind == "backend")
        {
            var client = workspace.ResearchProjectClient;
            var project = workspace.Projects.SelectedProject ?? throw new InvalidOperationException("当前项目已失效。");
            var backendProject = await client.EnsureProjectAsync(project.Id, project.Name, project.Description, CancellationToken.None);
            var backendRecording = await client.GetRecordingAsync(recording.RecordingId!, CancellationToken.None);
            loadedRecording = new BackendRecordingAccessSession(client, backendRecording, backendProject);
            registeredAnalysisRecording = backendRecording.ToAnalysisDescriptor();
        }
        else
        {
            loadedRecording = await workspace.RecordingSessions.OpenLocalAsync(
                recording.RecordingDirectory, expectedSessionId, CancellationToken.None);
            try
            {
                await workspace.MontageConfigurations.RegisterRecordingReferenceAsync(
                    loadedRecording.Manifest.HardwareConfiguration, recording.RecordingDirectory);
            }
            catch (Exception exception)
            {
                workspace.Notifications.PublishWarning($"历史导联引用无法登记，记录仍可查看：{exception.Message}");
            }
        }
        var catalog = RecordingMontageCatalog.Build(
            loadedRecording.Manifest,
            recording.SourceKind == "backend" ? [] : profiles);
        var playbackCoordinator = new RecordingPlaybackTimeCoordinator(
            loadedRecording.Manifest.SessionId.ToString("N"),
            loadedRecording.Manifest.SamplingRateHz,
            checked(loadedRecording.LastSampleCounter - loadedRecording.FirstSampleCounter + 1L));
        RecordingReviewViewModel? viewModel = null;
        try
        {
            viewModel = new RecordingReviewViewModel(
                loadedRecording, catalog, recordingName: recording.Name, projectName: loadedRecording.Manifest.Project.Name,
                filter: recordingReviewFilter, recordingDirectory: recording.SourceKind == "backend" ? null : recording.RecordingDirectory,
                eventDefinitionService: workspace.Acquisition.EventDefinitionService, notifications: workspace.Notifications,
                algorithmClient: workspace.Algorithms, registeredAnalysisRecording: registeredAnalysisRecording,
                timeDisplaySettings: workspace.TimeDisplaySettings, playbackCoordinator: playbackCoordinator);
        }
        catch
        {
            if (viewModel is not null)
                await viewModel.DisposeAsync();
            playbackCoordinator.Dispose();
            await loadedRecording.DisposeAsync();
            throw;
        }

        recordingReviewRecording = loadedRecording;
        recordingReviewPlayback = playbackCoordinator;
        recordingReviewViewModel = viewModel;
        EegSessionWindow? openedWindow = null;
        try
        {
            var view = new RecordingReviewView { DataContext = viewModel };
            openedWindow = new EegSessionWindow(this, "数据回溯", view,
                SessionCloseRequest.Review, DisposeRecordingReviewAsync,
                () =>
                {
                    reviewSessionWindow = null;
                    if (IsApplicationShuttingDown) return;
                    ShowProjectDetailView();
                },
                () => IsApplicationShuttingDown);
            reviewSessionWindow = openedWindow;
            if (recording.SourceKind == "backend" && recording.RecordingId is { } id)
            {
                view.EditRecordingChannels.Visibility = Visibility.Visible;
                view.EditRecordingChannels.Click += async (_, _) =>
                {
                    if (isOpeningReview || !ReferenceEquals(viewModel, recordingReviewViewModel)) return;
                    view.EditRecordingChannels.IsEnabled = false;
                    try
                    {
                        if (viewModel.IsPlaying) viewModel.TogglePlayback();
                        var position = viewModel.PositionSeconds;
                        if (!await RecordingChannelEditor.EditAsync(openedWindow, workspace.ResearchProjectClient, id, true)
                            || !ReferenceEquals(viewModel, recordingReviewViewModel)) return;
                        try { await DisposeRecordingReviewAsync(); }
                        finally { openedWindow.CloseCompletedSession(); }
                        if (IsApplicationShuttingDown) return;
                        await workspace.Projects.RefreshImportedRecordingsAsync();
                        await ShowRecordingReviewViewAsync(recording, profiles);
                        if (recordingReviewViewModel is { } current) await current.SeekAsync(position);
                    }
                    catch (Exception ex) { workspace.Notifications.PublishError(ex.Message); }
                    finally { view.EditRecordingChannels.IsEnabled = true; }
                };
            }
            openedWindow.Show();
            await System.Windows.Threading.Dispatcher.Yield(System.Windows.Threading.DispatcherPriority.Background);
            if (ReferenceEquals(recordingReviewViewModel, viewModel)) await viewModel.InitializeAsync();
        }
        catch
        {
            if (ReferenceEquals(recordingReviewViewModel, viewModel))
            {
                await DisposeRecordingReviewAsync();
                openedWindow?.CloseCompletedSession();
            }
            throw;
        }
    }

    private async Task DisposeRecordingReviewAsync()
    {
        var viewModel = recordingReviewViewModel;
        var loadedRecording = recordingReviewRecording;
        var playback = recordingReviewPlayback;
        recordingReviewViewModel = null;
        recordingReviewRecording = null;
        recordingReviewPlayback = null;

        Exception? firstFailure = null;
        if (viewModel is not null)
        {
            try { await viewModel.DisposeAsync(); }
            catch (Exception exception) { firstFailure ??= exception; }
        }

        if (loadedRecording is not null)
        {
            try { await loadedRecording.DisposeAsync(); }
            catch (Exception exception) { firstFailure ??= exception; }
        }

        if (playback is not null)
        {
            try { playback.Dispose(); }
            catch (Exception exception) { firstFailure ??= exception; }
        }

        if (firstFailure is not null) throw firstFailure;
    }

    /// <summary>
    /// Closes any child session and releases its recording handles before the
    /// application tears down the shared workspace and backend process.
    /// </summary>
    public async Task DisposeActiveSessionsAsync()
    {
        try
        {
            if (DataContext is DesktopWorkspaceViewModel workspace && workspace.Acquisition.CanStop)
            {
                await workspace.Acquisition.FinishAcquisitionAsync();
            }
        }
        catch (Exception exception)
        {
            DesktopLog.Error("acquisition_shutdown_failed", exception);
        }

        try
        {
            await DisposeRecordingReviewAsync();
        }
        catch (Exception exception)
        {
            DesktopLog.Error("recording_review_shutdown_failed", exception);
        }

        if (reviewSessionWindow is { IsLoaded: true } reviewWindow)
        {
            reviewSessionWindow = null;
            reviewWindow.CloseCompletedSession();
        }

        if (acquisitionSessionWindow is { IsLoaded: true } acquisitionWindow)
        {
            acquisitionSessionWindow = null;
            acquisitionWindow.CloseCompletedSession();
        }
    }
}
