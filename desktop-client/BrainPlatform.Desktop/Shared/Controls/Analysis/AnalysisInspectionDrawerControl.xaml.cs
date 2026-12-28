using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;

namespace BrainPlatform.Desktop.Shared.Controls.Analysis;

/// <summary>Shared backend-truth self-check drawer hosted by AnalysisPanelShell.</summary>
public partial class AnalysisInspectionDrawerControl : UserControl
{
    public static readonly DependencyProperty StateProperty = DependencyProperty.Register(
        nameof(State), typeof(object), typeof(AnalysisInspectionDrawerControl), new PropertyMetadata(null));

    public static readonly DependencyProperty CloseCommandProperty = DependencyProperty.Register(
        nameof(CloseCommand), typeof(ICommand), typeof(AnalysisInspectionDrawerControl), new PropertyMetadata(null));

    public static readonly DependencyProperty CopyCommandProperty = DependencyProperty.Register(
        nameof(CopyCommand), typeof(ICommand), typeof(AnalysisInspectionDrawerControl), new PropertyMetadata(null));

    public static readonly DependencyProperty ExportCommandProperty = DependencyProperty.Register(
        nameof(ExportCommand), typeof(ICommand), typeof(AnalysisInspectionDrawerControl), new PropertyMetadata(null));

    public static readonly DependencyProperty RecomputeCommandProperty = DependencyProperty.Register(
        nameof(RecomputeCommand), typeof(ICommand), typeof(AnalysisInspectionDrawerControl), new PropertyMetadata(null));

    public AnalysisInspectionDrawerControl()
    {
        InitializeComponent();
    }

    public object? State { get => GetValue(StateProperty); set => SetValue(StateProperty, value); }
    public ICommand? CloseCommand { get => (ICommand?)GetValue(CloseCommandProperty); set => SetValue(CloseCommandProperty, value); }
    public ICommand? CopyCommand { get => (ICommand?)GetValue(CopyCommandProperty); set => SetValue(CopyCommandProperty, value); }
    public ICommand? ExportCommand { get => (ICommand?)GetValue(ExportCommandProperty); set => SetValue(ExportCommandProperty, value); }
    public ICommand? RecomputeCommand { get => (ICommand?)GetValue(RecomputeCommandProperty); set => SetValue(RecomputeCommandProperty, value); }
}
