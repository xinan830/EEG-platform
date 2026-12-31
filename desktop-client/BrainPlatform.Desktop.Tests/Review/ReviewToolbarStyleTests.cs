using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Shapes;
using System.Xml.Linq;
using BrainPlatform.Desktop.Modules.Review.Views;
using BrainPlatform.Desktop.Tests.Shared;

namespace BrainPlatform.Desktop.Tests.Review;

[Collection("WPF application resources")]
public sealed class ReviewToolbarStyleTests(WpfApplicationFixture fixture)
{
    [Fact]
    public void Toolbar_styles_are_text_only_and_toggle_chevron_and_active_dot()
    {
        fixture.Run(() =>
        {
            var styles = new ResourceDictionary
            {
                Source = new Uri("/BrainPlatform.Desktop;component/Modules/Review/Views/ReviewToolbarStyles.xaml", UriKind.RelativeOrAbsolute),
            };

            var actionButton = new Button
            {
                Content = "算法联动",
                Style = (Style)styles["ReviewToolbarActionButtonStyle"],
            };
            ReviewToolbarButton.SetShowChevron(actionButton, true);
            ReviewToolbarButton.SetIsActive(actionButton, true);
            ReviewToolbarButton.SetActiveTone(actionButton, "Blue");

            actionButton.ApplyTemplate();
            Assert.Null(actionButton.Template.FindName("IconHost", actionButton));
            var chevron = Assert.IsType<System.Windows.Shapes.Path>(actionButton.Template.FindName("ChevronPath", actionButton));
            var activeDot = Assert.IsType<Ellipse>(actionButton.Template.FindName("ActiveDot", actionButton));
            Assert.Equal(Visibility.Visible, chevron.Visibility);
            Assert.Equal(Visibility.Visible, activeDot.Visibility);
            Assert.Equal(Color.FromRgb(0x25, 0x63, 0xEB), Assert.IsType<SolidColorBrush>(activeDot.Fill).Color);

            ReviewToolbarButton.SetActiveTone(actionButton, "Amber");
            actionButton.ApplyTemplate();
            activeDot = Assert.IsType<Ellipse>(actionButton.Template.FindName("ActiveDot", actionButton));
            Assert.Equal(Color.FromRgb(0xD9, 0x77, 0x06), Assert.IsType<SolidColorBrush>(activeDot.Fill).Color);

            var layoutButton = new Button
            {
                Content = "排版布局",
                Style = (Style)styles["ReviewToolbarLayoutButtonStyle"],
            };
            ReviewToolbarButton.SetShowChevron(layoutButton, true);
            layoutButton.ApplyTemplate();
            Assert.Null(layoutButton.Template.FindName("IconHost", layoutButton));
            var layoutChevron = Assert.IsType<System.Windows.Shapes.Path>(layoutButton.Template.FindName("ChevronPath", layoutButton));
            Assert.Equal(Visibility.Visible, layoutChevron.Visibility);
        });
    }

    [Fact]
    public void Review_view_wires_text_only_toolbar_styles_and_preserves_menu_buttons()
    {
        var path = System.IO.Path.Combine(AppContext.BaseDirectory, "Fixtures", "RecordingReviewView.xaml");
        var text = File.ReadAllText(path);
        var doc = XDocument.Parse(text);
        var xName = XName.Get("Name", "http://schemas.microsoft.com/winfx/2006/xaml");

        Assert.Contains("ReviewToolbarStyles.xaml", text, StringComparison.Ordinal);
        Assert.DoesNotContain("ReviewToolbarButton.IconData", text, StringComparison.Ordinal);
        Assert.DoesNotContain(doc.Descendants(), e => (string?)e.Attribute(xName) == "EditRecordingChannels");
        Assert.Contains(doc.Descendants(), e => (string?)e.Attribute(xName) == "ComparisonMenuButton");
        Assert.Contains(doc.Descendants(), e => (string?)e.Attribute(xName) == "LayoutPresetButton");
        Assert.True(File.ReadAllLines(path).Length <= 553);
    }

    [Fact]
    public void Project_detail_row_menu_styles_render_unclipped_icons_and_include_channel_settings()
    {
        fixture.Run(() =>
        {
            var styles = new ResourceDictionary
            {
                Source = new Uri("/BrainPlatform.Desktop;component/Modules/Projects/Views/ProjectDetailStyles.xaml", UriKind.RelativeOrAbsolute),
            };

            Assert.IsType<Style>(styles["ModernContextMenuStyle"]);
            Assert.IsType<Style>(styles["ModernMenuItemStyle"]);
            Assert.IsType<Style>(styles["ModernDangerMenuItemStyle"]);
            Assert.IsType<Style>(styles["ModernMenuSeparatorStyle"]);

            var item = new MenuItem
            {
                Header = "编辑记录信息",
                Style = (Style)styles["ModernMenuItemStyle"],
                Icon = new Viewbox { Width = 14, Height = 14 },
            };
            item.ApplyTemplate();
            var iconPresenter = Assert.IsType<ContentPresenter>(item.Template.FindName("IconPresenter", item));
            Assert.Equal(new Thickness(0), iconPresenter.Margin);
        });

        var viewPath = System.IO.Path.GetFullPath(System.IO.Path.Combine(
            AppContext.BaseDirectory, "..", "..", "..", "..",
            "BrainPlatform.Desktop", "Modules", "Projects", "Views", "ProjectDetailView.xaml"));
        var viewText = File.ReadAllText(viewPath);
        Assert.Contains("Header=\"编辑记录信息\"", viewText, StringComparison.Ordinal);
        Assert.Contains("Header=\"通道与参考\"", viewText, StringComparison.Ordinal);
        Assert.Contains("Tag=\"ChannelSettings\"", viewText, StringComparison.Ordinal);
        Assert.Contains("Header=\"删除数据记录\"", viewText, StringComparison.Ordinal);
        Assert.True(File.ReadAllLines(viewPath).Length <= 700);
    }

    [Fact]
    public void Review_view_instantiates_and_resolves_all_static_resources()
    {
        fixture.Run(() =>
        {
            var styles = new ResourceDictionary
            {
                Source = new Uri("/BrainPlatform.Desktop;component/Modules/Review/Views/ReviewToolbarStyles.xaml", UriKind.RelativeOrAbsolute),
            };
            Assert.IsType<Style>(styles["ReviewRawMontageHintStyle"]);

            var view = new RecordingReviewView();
            Assert.NotNull(view.ComparisonMenuButton);
            Assert.NotNull(view.LayoutPresetButton);
        });
    }

    [Fact]
    public async Task Review_waveform_rate_selector_changes_only_the_display_sampling_rate()
    {
        using var reader = new ControlledReviewReader(completeImmediately: true, samplingRateHz: 1000);
        await using var model = new RecordingReviewViewModel(reader, ControlledReviewReader.Catalog);
        await model.InitializeAsync();
        var displayed = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        model.PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(model.CurrentFrame) && model.CurrentFrame?.SamplingRateHz == 250)
                displayed.TrySetResult();
        };
        RecordingReviewView? view = null;
        try
        {
            fixture.Run(() =>
            {
                view = new RecordingReviewView { DataContext = model };
                view.Measure(new Size(1440, 900));
                view.Arrange(new Rect(0, 0, 1440, 900));
                view.UpdateLayout();
                var selector = Assert.IsType<ComboBox>(view.FindName("DisplaySamplingSelector"));
                Assert.Equal(1000, selector.SelectedValue);
                selector.SetCurrentValue(ComboBox.SelectedValueProperty, 250);
            });
            await displayed.Task.WaitAsync(TimeSpan.FromSeconds(5));
            Assert.Equal(250, model.SelectedDisplaySamplingRateHz);
            Assert.Equal(1000, model.SamplingRateHz);
        }
        finally { fixture.Run(() => { if (view is not null) view.DataContext = null; }); }
    }
}
