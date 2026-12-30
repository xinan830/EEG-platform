using System.Windows;
using BrainPlatform.Desktop.Modules.Projects.ViewModels;
using BrainPlatform.Desktop.Shared.Dialogs;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

public partial class ProjectTrashDialog : Window
{
    private readonly ProjectWorkspaceViewModel workspace;
    private readonly OperationNotificationCenter? notifications;

    public ProjectTrashDialog(
        ProjectWorkspaceViewModel workspace,
        OperationNotificationCenter? notifications = null)
    {
        this.workspace = workspace;
        this.notifications = notifications;
        InitializeComponent();
        DataContext = workspace;
        Loaded += async (_, _) => await SafeRunAsync(() => workspace.RefreshTrashAsync());
    }

    private async void OnRefreshClick(object sender, RoutedEventArgs e) =>
        await SafeRunAsync(() => workspace.RefreshTrashAsync());

    private async void OnRestoreClick(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { DataContext: ProjectTrashedRecordingRow item }) return;
        await SafeRunAsync(() => workspace.RestoreTrashedRecordingAsync(item));
    }

    private async void OnPurgeClick(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { DataContext: ProjectTrashedRecordingRow item }) return;
        if (!OperationConfirmationDialog.Confirm(this, OperationConfirmationRequest.PermanentlyDeleteTrashedRecording(item.Name)))
            return;
        await SafeRunAsync(() => workspace.PermanentlyDeleteTrashedRecordingAsync(item));
    }

    private async void OnEmptyTrashClick(object sender, RoutedEventArgs e)
    {
        var project = workspace.SelectedProject;
        if (project is null || !workspace.HasTrashedRecordings) return;
        if (!OperationConfirmationDialog.Confirm(this, OperationConfirmationRequest.EmptyProjectTrash(project.Name, workspace.TrashedRecordingsCount)))
            return;
        await SafeRunAsync(() => workspace.EmptyTrashAsync());
    }

    private async Task SafeRunAsync(Func<Task> action)
    {
        try
        {
            await action();
        }
        catch (Exception ex)
        {
            if (notifications is not null)
                notifications.PublishError(ex.Message);
            else
                MessageBox.Show(this, ex.Message, "项目回收站操作失败", MessageBoxButton.OK, MessageBoxImage.Warning);
        }
    }
}
