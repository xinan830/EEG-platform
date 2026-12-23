using System.Windows;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class AnalysisLinkDialog : Window
{
    private readonly AnalysisLinkDialogViewModel viewModel;
    private bool isApplying;

    public AnalysisLinkDialog(AnalysisLinkDialogViewModel viewModel)
    {
        this.viewModel = viewModel;
        DataContext = viewModel;
        InitializeComponent();
        Closing += (_, e) => e.Cancel = isApplying;
    }

    private async void OnApplyClick(object sender, RoutedEventArgs e)
    {
        if (isApplying || !string.IsNullOrEmpty(viewModel.OverrideError) || viewModel.SelectedApplicableCount == 0) return;
        isApplying = true;
        IsEnabled = false;
        try
        {
            await viewModel.ApplySelectedAsync();
            isApplying = false;
            if (IsVisible && string.IsNullOrEmpty(viewModel.OverrideError)) Close();
        }
        finally
        {
            isApplying = false;
            if (IsVisible) IsEnabled = true;
        }
    }
}
