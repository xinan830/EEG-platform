using System.Windows.Controls;
using BrainPlatform.Desktop.Modules.Acquisition.Analysis;
using BrainPlatform.Desktop.Modules.Acquisition.Views;
using BrainPlatform.Desktop.Tests.Review;
using SciChart.Charting.Visuals;

namespace BrainPlatform.Desktop.Tests.Acquisition;

public sealed class LiveIapfTrendValidityTests
{
    [Theory]
    [InlineData("peak")]
    [InlineData("cog")]
    [InlineData("compare")]
    public void Rejected_diagnostic_cog_remains_a_gap_in_every_display_mode(string mode) =>
        ReviewTimelineNavigatorTests.OnSta(() =>
        {
            var chart = new LiveScalarTrendChart
            {
                AlgorithmId = "iapf",
                IapfDisplayMode = mode,
                Points = new[]
                {
                    new LiveScalarPoint(30, 10.25, "Complete", "clean", 0, 30, null, null, "peak", 10.25, 9.62),
                    new LiveScalarPoint(35, null, "Unavailable", "unavailable", 5, 35, "IAPF_UNAVAILABLE",
                        "model_r2_below_threshold", null, 10.3, 10.12),
                    new LiveScalarPoint(40, 10.4, "Complete", "clean", 10, 40, null, null, "cog", null, 10.4),
                },
            };
            var surface = Assert.IsType<SciChartSurface>(((Grid)chart.Content).Children[0]);
            Assert.Equal(3, surface.RenderableSeries[0].DataSeries.Count);
            Assert.True(double.IsNaN(Convert.ToDouble(surface.RenderableSeries[0].DataSeries.YValues[1])));
            Assert.Equal(9.62, Convert.ToDouble(surface.RenderableSeries[0].DataSeries.YValues[0]));
            Assert.Equal(10.4, Convert.ToDouble(surface.RenderableSeries[0].DataSeries.YValues[2]));
            if (mode == "peak")
            {
                Assert.Equal(10.25, Convert.ToDouble(surface.RenderableSeries[1].DataSeries.YValues[0]));
                Assert.True(double.IsNaN(Convert.ToDouble(surface.RenderableSeries[1].DataSeries.YValues[1])));
                Assert.True(double.IsNaN(Convert.ToDouble(surface.RenderableSeries[1].DataSeries.YValues[2])));
            }
        });

    [Fact]
    public void Default_mode_shows_adopted_peak_with_cog_as_reference() =>
        ReviewTimelineNavigatorTests.OnSta(() =>
        {
            var chart = new LiveScalarTrendChart
            {
                AlgorithmId = "iapf",
                Points = new[]
                {
                    new LiveScalarPoint(30, 10.25, "Complete", "clean", 0, 30, null, null, "peak", 10.25, 9.62),
                },
            };
            var surface = Assert.IsType<SciChartSurface>(((Grid)chart.Content).Children[0]);
            Assert.Equal("peak", chart.IapfDisplayMode);
            Assert.True(surface.RenderableSeries[1].IsVisible);
            Assert.Equal(10.25, Convert.ToDouble(surface.RenderableSeries[1].DataSeries.YValues[0]));
            Assert.Equal(9.62, Convert.ToDouble(surface.RenderableSeries[0].DataSeries.YValues[0]));
        });
}
