using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using Microsoft.Win32;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class EntropyReviewAnalysisPanel : UserControl
{
    public EntropyReviewAnalysisPanel()
    {
        InitializeComponent();
        EntropyTopomap.ChannelSelected += (_, channel) =>
        {
            if (DataContext is ReviewAnalysisCardViewModel card)
                card.EntropyAnalysis.SelectedChannel = channel;
        };
    }

    private void OnExportCsvClick(object sender, RoutedEventArgs e)
    {
        if (DataContext is not ReviewAnalysisCardViewModel card) return;
        var csv = card.EntropyAnalysis.BuildCsvContent();
        if (string.IsNullOrEmpty(csv)) return;

        var dialog = new SaveFileDialog
        {
            Title = "导出 EEG 熵值与复杂度 CSV",
            Filter = "CSV 数据文件 (*.csv)|*.csv",
            FileName = $"entropy_{card.EntropyAnalysis.SelectedMetric}_{DateTime.Now:yyyyMMdd_HHmmss}.csv",
        };
        if (dialog.ShowDialog(Window.GetWindow(this)) == true)
            File.WriteAllText(dialog.FileName, csv, new UTF8Encoding(encoderShouldEmitUTF8Identifier: true));
    }
}
