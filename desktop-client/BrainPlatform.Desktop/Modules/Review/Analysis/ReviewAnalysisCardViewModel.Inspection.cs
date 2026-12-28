using System.IO;
using System.Windows;
using System.Windows.Input;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using Microsoft.Win32;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

public sealed partial class ReviewAnalysisCardViewModel
{
    private AnalysisExecutionSnapshotDto? executionSnapshot;
    private ReviewSnapshotInspectionState inspectionState = ReviewSnapshotInspectionState.Empty;
    private bool isInspectionOpen;
    private ICommand? toggleInspectionCommand;
    private ICommand? closeInspectionCommand;
    private ICommand? copyInspectionJsonCommand;
    private ICommand? exportInspectionJsonCommand;

    public AnalysisExecutionSnapshotDto? ExecutionSnapshot => executionSnapshot;
    public ReviewSnapshotInspectionState InspectionState
    {
        get => inspectionState;
        private set
        {
            if (SetProperty(ref inspectionState, value))
            {
                RaisePropertyChanged(nameof(HasInspectionSnapshot));
                RaisePropertyChanged(nameof(InspectionStatusLevel));
                RaisePropertyChanged(nameof(InspectionStatusText));
            }
        }
    }

    public bool IsInspectionOpen
    {
        get => isInspectionOpen;
        set
        {
            if (SetProperty(ref isInspectionOpen, value) && value)
                RefreshInspectionDiff();
        }
    }

    public bool HasInspectionSnapshot => inspectionState.HasSnapshot;
    public string InspectionStatusLevel => inspectionState.StatusLevel;
    public string InspectionStatusText => inspectionState.StatusText;

    public ICommand ToggleInspectionCommand => toggleInspectionCommand ??= new RelayCommand(() => IsInspectionOpen = !IsInspectionOpen);
    public ICommand CloseInspectionCommand => closeInspectionCommand ??= new RelayCommand(() => IsInspectionOpen = false);
    public ICommand CopyInspectionJsonCommand => copyInspectionJsonCommand ??= new RelayCommand(CopyInspectionJson);
    public ICommand ExportInspectionJsonCommand => exportInspectionJsonCommand ??= new RelayCommand(ExportInspectionJson);

    internal void SetExecutionSnapshot(AnalysisExecutionSnapshotDto? snapshot)
    {
        executionSnapshot = snapshot;
        RefreshInspectionDiff();
    }

    internal void ApplyExecutionSnapshotFromWindow(WindowPreviewResponse? response)
    {
        if (response is null)
        {
            SetExecutionSnapshot(null);
            return;
        }
        var snap = response.ExecutionSnapshot ?? ExecutionSnapshotParser.TryExtractFromProvenance(response.Provenance);
        if (snap is not null)
            SetExecutionSnapshot(snap);
    }

    internal void RefreshInspectionDiff()
    {
        var current = owner.CaptureCurrentSettingsContext(this);
        InspectionState = ReviewExecutionSnapshotDiff.BuildState(executionSnapshot, current);
    }

    private void CopyInspectionJson()
    {
        if (string.IsNullOrWhiteSpace(inspectionState.RawJson)) return;
        try
        {
            Clipboard.SetText(inspectionState.RawJson);
        }
        catch (Exception ex)
        {
            owner.ReportAnalysisCommandError(ex);
        }
    }

    private void ExportInspectionJson()
    {
        if (executionSnapshot is null || string.IsNullOrWhiteSpace(inspectionState.RawJson)) return;
        try
        {
            var dialog = new SaveFileDialog
            {
                Title = "导出分析执行快照（脱敏 JSON）",
                Filter = "JSON 文件 (*.json)|*.json",
                FileName = $"{executionSnapshot.AlgorithmId}_execution_snapshot.json",
            };
            if (dialog.ShowDialog() == true)
                File.WriteAllText(dialog.FileName, inspectionState.RawJson, System.Text.Encoding.UTF8);
        }
        catch (Exception ex)
        {
            owner.ReportAnalysisCommandError(ex);
        }
    }
}
