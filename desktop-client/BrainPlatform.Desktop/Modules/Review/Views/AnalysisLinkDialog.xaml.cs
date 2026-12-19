using System.Windows;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class AnalysisLinkDialog : Window
{
    private readonly AnalysisLinkDialogViewModel viewModel;

    public AnalysisLinkDialog(AnalysisLinkDialogViewModel viewModel)
    {
        this.viewModel = viewModel;
        DataContext = viewModel;
        InitializeComponent();
    }

    private async void OnApplyClick(object sender, RoutedEventArgs e)
    {
        if (!string.IsNullOrEmpty(viewModel.OverrideError) || viewModel.SelectedApplicableCount == 0) return;
        IsEnabled = false;
        try
        {
            await viewModel.ApplySelectedAsync();
            DialogResult = true;
        }
        finally
        {
            IsEnabled = true;
        }
    }
}
