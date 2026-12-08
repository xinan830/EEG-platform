using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using BrainPlatform.Desktop.Modules.Projects.Api;
using BrainPlatform.Desktop.Modules.Projects.ViewModels;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

/// <summary>Compact subject picker that opens a modal dialog for creating or editing subjects.</summary>
public partial class SubjectSelector : UserControl
{
    private CancellationTokenSource lifetime = new();
    private BackendResearchSubject? lastNonNewSelection;
    private bool suppressSelectionPrompt;

    public SubjectSelectorViewModel Model { get; } = new();

    public SubjectSelector()
    {
        InitializeComponent();
        ContentPanel.DataContext = Model;
        Unloaded += (_, _) => lifetime.Cancel();
    }

    public async Task InitializeAsync(ProjectWorkspaceViewModel workspace, RecordingSubject initial, ProjectRecordingRow? recording = null)
    {
        lifetime.Cancel();
        lifetime.Dispose();
        lifetime = new();
        IsEnabled = true;
        suppressSelectionPrompt = true;
        try
        {
            await Model.InitializeAsync(workspace, initial, lifetime.Token, recording);
            if (Model.Selected is { } current && !Model.IsNew)
                lastNonNewSelection = current;
        }
        catch (OperationCanceledException) { }
        catch (Exception exception) { Model.Error = $"读取受试者失败：{exception.Message}"; IsEnabled = false; }
        finally { suppressSelectionPrompt = false; }
    }

    public Task<RecordingSubject> ResolveAsync() => Model.ResolveAsync(lifetime.Token);

    private void OnSubjectsSelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (suppressSelectionPrompt) return;
        if (Model.IsNew)
        {
            if (IsLoaded && Window.GetWindow(this)?.IsVisible == true)
            {
                Dispatcher.BeginInvoke(DispatcherPriority.Normal, new Action(() =>
                {
                    if (Model.IsNew)
                        OpenSubjectDialog(isEdit: false, revertOnCancel: true);
                }));
            }
            return;
        }

        if (Model.Selected is { } selected)
            lastNonNewSelection = selected;
    }

    private void OnCreateClick(object sender, RoutedEventArgs e) =>
        OpenSubjectDialog(isEdit: false, revertOnCancel: false);

    private void OnEditClick(object sender, RoutedEventArgs e)
    {
        if (Model.CanManage)
            OpenSubjectDialog(isEdit: true, revertOnCancel: false);
    }

    private async void OnDeleteClick(object sender, RoutedEventArgs e)
    {
        if (Model.IsBusy || !Model.CanManage || !OperationConfirmationDialog.Confirm(Window.GetWindow(this),
                new("删除受试者", "删除后只解除所有记录的受试者关联，不删除脑电数据。是否继续？", "删除受试者"))) return;
        try
        {
            suppressSelectionPrompt = true;
            await Model.DeleteAsync(lifetime.Token);
            lastNonNewSelection = Model.Selected;
        }
        catch (OperationCanceledException) { }
        catch (Exception exception) { Model.Error = exception.Message; }
        finally { suppressSelectionPrompt = false; }
    }

    private void OpenSubjectDialog(bool isEdit, bool revertOnCancel)
    {
        if (Model.IsBusy) return;
        var owner = Window.GetWindow(this);
        var dialog = new SubjectEditorDialog(Model, isEdit);
        if (owner is not null && owner.IsVisible)
            dialog.Owner = owner;

        var confirmed = dialog.ShowDialog() == true;
        if (confirmed)
        {
            if (Model.Selected is { } saved && !Model.IsNew)
                lastNonNewSelection = saved;
            return;
        }

        if (revertOnCancel && Model.IsNew)
        {
            suppressSelectionPrompt = true;
            try { Model.Selected = lastNonNewSelection ?? Model.Subjects.FirstOrDefault(); }
            finally { suppressSelectionPrompt = false; }
        }
    }
}
