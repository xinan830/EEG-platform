using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using Microsoft.Win32;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

/// <summary>Owns project-detail navigation and actions; it never opens raw EEG itself.</summary>
public partial class ProjectDetailView : UserControl
{
    public ProjectDetailView() => InitializeComponent();

    private DesktopWorkspaceViewModel Workspace => DataContext as DesktopWorkspaceViewModel
        ?? throw new InvalidOperationException("项目详情页尚未连接工作区。");

    private void OnBackToProjectListClick(object sender, RoutedEventArgs e) =>
        (Window.GetWindow(this) as IDesktopNavigation)?.ShowProjectListView();

    private async void OnEditProjectClick(object sender, RoutedEventArgs e)
    {
        var project = Workspace.Projects.SelectedProject;
        if (project is null || Workspace.Acquisition.CanStop)
        {
            Workspace.Notifications.PublishWarning("采集运行期间不能修改项目设置，请先终止采集。");
            return;
        }

        var dialog = new ProjectEditorDialog(project) { Owner = Window.GetWindow(this) };
        if (dialog.ShowDialog() != true) return;
        try
        {
            var saved = await Workspace.Projects.SaveAsync(dialog.Draft, project);
            if (Workspace.Acquisition.SelectedProject?.Id == saved.Id) Workspace.Acquisition.SelectedProject = saved;
        }
        catch (Exception exception) { Workspace.Notifications.PublishError(exception.Message); }
    }

    private async void OnDeleteProjectClick(object sender, RoutedEventArgs e)
    {
        var project = Workspace.Projects.SelectedProject;
        if (project is null) return;
        if (Workspace.Acquisition.CanStop)
        {
            Workspace.Notifications.PublishWarning("采集运行期间不能移除项目，请先终止采集。");
            return;
        }

        if (!OperationConfirmationDialog.Confirm(
                Window.GetWindow(this),
                OperationConfirmationRequest.RemoveProject(project.Name))) return;
        try
        {
            if (Workspace.Acquisition.SelectedProject?.Id == project.Id) Workspace.Acquisition.SelectedProject = null;
            await Workspace.Projects.DeleteSelectedAsync();
            (Window.GetWindow(this) as IDesktopNavigation)?.ShowProjectListView();
        }
        catch (Exception exception) { Workspace.Notifications.PublishError(exception.Message); }
    }

    private void OnStartAcquisitionClick(object sender, RoutedEventArgs e)
    {
        var project = Workspace.Projects.SelectedProject;
        if (project is null) return;
        if (Workspace.Acquisition.CanStop)
        {
            Workspace.Notifications.PublishWarning("当前已有采集会话，不能切换项目。");
            return;
        }
        Workspace.Acquisition.SelectedProject = project;
        Workspace.Acquisition.SubjectCode = string.Empty;
        Workspace.Acquisition.SubjectName = string.Empty;
        Workspace.Acquisition.SubjectId = null;
        Workspace.Acquisition.SubjectSex = null;
        Workspace.Acquisition.AgeAtRecordingYears = null;
        (Window.GetWindow(this) as IDesktopNavigation)?.ShowAcquisitionPreparationView();
    }

    private async void OnImportRecordingClick(object sender, RoutedEventArgs e)
    {
        var project = Workspace.Projects.SelectedProject;
        if (project is null) return;
        var picker = new OpenFileDialog
        {
            Title = "选择脑电记录",
            Filter = "脑电记录|*.edf;*.bdf;*.mat;*.set|EDF / BDF 录音|*.edf;*.bdf|连续 MAT|*.mat|EEGLAB 单文件 SET|*.set",
            CheckFileExists = true,
            Multiselect = false,
        };
        if (picker.ShowDialog(Window.GetWindow(this)) != true) return;
        var path = picker.FileName;
        string? workingCopy = null;
        try
        {
            System.Text.Json.JsonElement? conversion = null;
            var extension = Path.GetExtension(path).ToLowerInvariant();
            if (extension is ".mat" or ".set")
            {
                var units = new MatUnitDialog(extension == ".set") { Owner = Window.GetWindow(this) };
                if (units.ShowDialog() != true) return;
                var folder = Directory.CreateTempSubdirectory("vepiset-");
                workingCopy = Path.Combine(folder.FullName, Path.GetFileNameWithoutExtension(path) + "." + units.Unit + ".bdf");
                IsEnabled = false;
                try { conversion = await Workspace.Projects.ConvertContinuousAsync(path, workingCopy, units.Unit, units.SourceLayout, CancellationToken.None); }
                finally { IsEnabled = true; }
                path = workingCopy;
            }
            new RecordingImportDialog(Workspace.Projects, path, conversion)
                { Owner = Window.GetWindow(this) }.ShowDialog();
        }
        catch (Exception exception) { Workspace.Notifications.PublishError($"无法导入录音：{exception.Message}"); }
        finally
        {
            if (workingCopy is not null)
            {
                var tempDir = Path.GetDirectoryName(workingCopy);
                if (!string.IsNullOrWhiteSpace(tempDir) && Directory.Exists(tempDir))
                    Directory.Delete(tempDir, recursive: true);
            }
        }
    }

    private void OnOpenProjectDirectoryClick(object sender, RoutedEventArgs e)
    {
        var directory = Workspace.Projects.SelectedProject?.DirectoryPath;
        if (string.IsNullOrWhiteSpace(directory) || !Directory.Exists(directory))
        {
            Workspace.Notifications.PublishWarning("项目目录不存在或当前不可访问。");
            return;
        }

        try
        {
            Process.Start(new ProcessStartInfo { FileName = directory, UseShellExecute = true });
        }
        catch (Exception exception)
        {
            Workspace.Notifications.PublishError($"无法打开项目目录：{exception.Message}");
        }
    }

    private void OnRecordingPageRequested(object sender, PageRequestedEventArgs e) =>
        Workspace.Projects.GoToRecordingPage(e.Page);

    private void OnClearRecordingSearchClick(object sender, RoutedEventArgs e)
    {
        Workspace.Projects.RecordingSearchText = string.Empty;
        RecordingSearchBox.Focus();
    }

    private void OnResetRecordingFiltersClick(object sender, RoutedEventArgs e) =>
        Workspace.Projects.ResetRecordingFilters();

    private void OnToggleRecordingSortDirectionClick(object sender, RoutedEventArgs e) =>
        Workspace.Projects.ToggleRecordingSortDirection();

    private void OnSortColumnHeaderClick(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: string column })
            Workspace.Projects.ToggleRecordingSort(column);
    }

    private void OnOpenProjectTrashClick(object sender, RoutedEventArgs e)
    {
        if (Workspace.Projects.SelectedProject is null) return;
        new ProjectTrashDialog(Workspace.Projects, Workspace.Notifications)
        {
            Owner = Window.GetWindow(this),
        }.ShowDialog();
    }

    private async void OnOpenSelectedReviewClick(object sender, RoutedEventArgs e)
    {
        var recording = Workspace.Projects.SelectedRecording;
        if (recording is null || !recording.CanReview)
        {
            Workspace.Notifications.PublishWarning("请先选择一条已完成或已中止的数据记录。");
            return;
        }

        await OpenReviewAsync(recording);
    }

    private async void OnOpenReviewClick(object sender, RoutedEventArgs e)
    {
        if ((sender as FrameworkElement)?.DataContext is not ProjectRecordingRow recording || !recording.CanReview) return;
        await OpenReviewAsync(recording);
    }

    private async Task OpenReviewAsync(ProjectRecordingRow recording)
    {
        if (!IsEnabled) return;
        IsEnabled = false;
        try
        {
            Workspace.Projects.SelectedRecording = recording;
            if (Window.GetWindow(this) is IDesktopNavigation navigation)
                await navigation.ShowRecordingReviewViewAsync(recording, Workspace.MontageConfigurations.Profiles);
        }
        catch (Exception exception) { Workspace.Notifications.PublishError(exception.Message); }
        finally { IsEnabled = true; }
    }

    private void OnOpenRecordingMoreMenuClick(object sender, RoutedEventArgs e)
    {
        if (sender is Button { ContextMenu: { } menu } button)
        {
            if (button.DataContext is ProjectRecordingRow recording && menu.Items.Count > 0 &&
                menu.Items[0] is MenuItem renameItem)
                renameItem.IsEnabled = recording.CanRename;
            foreach (var item in menu.Items.OfType<MenuItem>().Where(i => i.Tag as string == "ChannelSettings"))
                item.Visibility = button.DataContext is ProjectRecordingRow { SourceKind: "backend" or "wpf", CanReview: true }
                    ? Visibility.Visible : Visibility.Collapsed;
            menu.PlacementTarget = button;
            menu.Placement = System.Windows.Controls.Primitives.PlacementMode.Custom;
            menu.CustomPopupPlacementCallback = (popupSize, targetSize, _) =>
            [
                new(new Point(targetSize.Width - popupSize.Width + 8, targetSize.Height + 2),
                    System.Windows.Controls.Primitives.PopupPrimaryAxis.Horizontal),
                new(new Point(targetSize.Width - popupSize.Width + 8, -popupSize.Height - 2),
                    System.Windows.Controls.Primitives.PopupPrimaryAxis.Horizontal),
            ];
            menu.IsOpen = true;
        }
    }

    private async void OnEditRecordingChannelsClick(object sender, RoutedEventArgs e)
    {
        if (GetRecordingFromMenu(sender) is not { } row) return;
        try
        {
            if (row.SourceKind == "wpf")
            {
                IsEnabled = false;
                try { await DeviceAnalysisCopy.CreateAsync(Window.GetWindow(this), Workspace, row); }
                finally { IsEnabled = true; }
            }
            else if (row.RecordingId is { } id && await RecordingChannelEditor.EditAsync(Window.GetWindow(this), Workspace.ResearchProjectClient, id, false))
                await Workspace.Projects.RefreshImportedRecordingsAsync();
        }
        catch (Exception exception) { Workspace.Notifications.PublishError(exception.Message); }
    }

    private async void OnRenameRecordingClick(object sender, RoutedEventArgs e)
    {
        if (GetRecordingFromMenu(sender) is not { } recording) return;
        var dialog = new RenameRecordingDialog(Workspace.Projects, recording) { Owner = Window.GetWindow(this) };
        if (dialog.ShowDialog() != true) return;
        try { await Workspace.Projects.EditRecordingAsync(recording, dialog.RecordingName, dialog.Subject); }
        catch (Exception exception) { Workspace.Notifications.PublishError(exception.Message); }
    }

    private async void OnDeleteRecordingClick(object sender, RoutedEventArgs e)
    {
        if (GetRecordingFromMenu(sender) is not { } recording) return;
        if (!OperationConfirmationDialog.Confirm(
                Window.GetWindow(this),
                recording.SourceKind == "backend"
                    ? OperationConfirmationRequest.DeleteImportedRecording(recording.Name)
                    : OperationConfirmationRequest.DeleteRecording(recording.Name))) return;
        try { await Workspace.Projects.DeleteRecordingAsync(recording); }
        catch (Exception exception) { Workspace.Notifications.PublishError(exception.Message); }
    }

    private static ProjectRecordingRow? GetRecordingFromMenu(object sender) =>
        sender is MenuItem { Parent: ContextMenu { PlacementTarget: FrameworkElement { DataContext: ProjectRecordingRow recording } } }
            ? recording
            : null;
}
