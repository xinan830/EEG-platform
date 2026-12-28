using System.IO;
using System.Text;
using System.Windows;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using Microsoft.Win32;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class SpikeNet2SettingsDialog : Window
{
    private readonly SpikeNet2ReviewViewModel viewModel;

    public SpikeNet2SettingsDialog(SpikeNet2ReviewViewModel viewModel)
    {
        this.viewModel = viewModel;
        InitializeComponent();
        DataContext = viewModel;
    }

    private void OnStartScanClick(object sender, RoutedEventArgs e)
    {
        if (viewModel.StartScanCommand.CanExecute(null))
        {
            viewModel.StartScanCommand.Execute(null);
            DialogResult = true;
            Close();
        }
    }

    private async void OnExportCsvClick(object sender, RoutedEventArgs e) => await ExportAsync(true);

    private async void OnExportJsonClick(object sender, RoutedEventArgs e) => await ExportAsync(false);

    private async Task ExportAsync(bool csv)
    {
        try
        {
            var content = csv ? await viewModel.ExportCsvAsync() : await viewModel.ExportJsonAsync();
            if (content is null) return;
            var ext = csv ? "csv" : "json";
            var dialog = new SaveFileDialog
            {
                FileName = $"spikenet2_ied_export.{ext}",
                Filter = $"{ext.ToUpperInvariant()} (*.{ext})|*.{ext}",
                AddExtension = true,
            };
            if (dialog.ShowDialog(this) == true)
                File.WriteAllText(dialog.FileName, content, new UTF8Encoding(csv));
        }
        catch (Exception ex)
        {
            viewModel.ReportActionError(ex);
        }
    }

    private void OnCloseClick(object sender, RoutedEventArgs e) => Close();
}
