namespace BrainPlatform.Desktop.Tests.Algorithms;

public sealed class AlgorithmRunModuleTests
{
    [Theory]
    [InlineData("psd", true, false)]
    [InlineData("stft", true, false)]
    [InlineData("peak_frequency", true, true)]
    [InlineData("rbp", true, true)]
    [InlineData("iapf", true, true)]
    [InlineData("faa", true, true)]
    [InlineData("band_ratio", true, true)]
    [InlineData("theta_beta", true, true)]
    [InlineData("brainbeat", true, true)]
    public void RegisteredModules_KeepExistingResultAndNotchCapabilities(string id, bool notch, bool scalar)
    {
        var module = AlgorithmRunResultHandlerRegistry.For(id);
        Assert.Equal(id, module.AlgorithmId);
        Assert.Equal(notch, module.SupportsNotch);
        Assert.Equal(scalar, module.UsesDynamicScalarSeries);
    }

    [Theory]
    [InlineData("peak_frequency", "peak_frequency_hz")]
    [InlineData("iapf", "iapf_hz")]
    [InlineData("band_ratio", "ratio")]
    [InlineData("theta_beta", "theta_beta")]
    public void ScalarFullPreview_UsesSharedDeclarativeMetricSpec(string id, string valueField)
    {
        var module = AlgorithmRunResultHandlerRegistry.For(id);

        Assert.NotNull(module.FullRunMetricWindowSpec);
        Assert.Equal(valueField, module.FullRunMetricWindowSpec!.ValueField);
        Assert.True(module.SupportsFullRunMetricWindowPreview);
    }

    [Fact]
    public void RbpV3FullPreview_UsesStructuredWindowProjection()
    {
        var spec = AlgorithmRunResultHandlerRegistry.For("rbp").FullRunMetricWindowSpec;

        Assert.Null(spec);
        Assert.True(AlgorithmRunResultHandlerRegistry.For("rbp").SupportsFullRunWindowPreview);
        Assert.False(AlgorithmRunResultHandlerRegistry.For("rbp").SupportsFullRunMetricWindowPreview);
    }

    [Theory]
    [InlineData("faa")]
    [InlineData("brainbeat")]
    public void PairedAlgorithms_DoNotClaimFullPreviewWithoutPairProvenance(string id)
    {
        var module = AlgorithmRunResultHandlerRegistry.For(id);

        Assert.Null(module.FullRunMetricWindowSpec);
        Assert.False(module.SupportsFullRunMetricWindowPreview);
    }

    [Fact]
    public void UnregisteredAlgorithm_CannotFallBackToAnotherResultType()
    {
        Assert.False(AlgorithmRunResultHandlerRegistry.Contains("unknown_algorithm"));
        Assert.Throws<InvalidOperationException>(() => AlgorithmRunResultHandlerRegistry.For("unknown_algorithm"));
    }

    [Theory]
    [InlineData("psd")]
    [InlineData("stft")]
    [InlineData("peak_frequency")]
    public void FrequencyModules_ValidateNyquistAndPreserveRequestedBand(string id)
    {
        var module = AlgorithmRunResultHandlerRegistry.For(id);
        var parameters = module.ParseParameters(Inputs());
        Assert.Equal(new AlgorithmRunConfiguration.FrequencyBand(1, 50), parameters.FrequencyBand);
        Assert.Throws<InvalidOperationException>(() => module.ParseParameters(Inputs() with { SamplingRateHz = 100 }));
    }

    [Theory]
    [InlineData("关闭", 0)]
    [InlineData("50 Hz", 50)]
    [InlineData("60 Hz", 60)]
    public void SpectralModules_UseSelectedNotchInBothModes(string text, double expected)
    {
        foreach (var id in new[] { "psd", "stft" })
            Assert.Equal(expected, AlgorithmRunResultHandlerRegistry.For(id)
                .ParseParameters(Inputs() with { NotchFrequency = text }).NotchHz);
    }

    [Fact]
    public void Faa_AutomaticallyResolvesDistinctRolesAndIgnoresManualOverrides()
    {
        var module = AlgorithmRunResultHandlerRegistry.For("faa");
        Assert.Equal("F4", module.ParseParameters(Inputs()).F4Channel);
        Assert.Equal("F4", module.ParseParameters(Inputs() with { F4Channel = "missing" }).F4Channel);
        Assert.Equal("F3", module.ParseParameters(Inputs() with { Channel = "F4", F4Channel = "F3" }).PrimaryChannel);
        Assert.Throws<InvalidOperationException>(() => module.ParseParameters(Inputs() with { Channels = ["F3", "F7"] }));
    }

    [Fact]
    public void Stft_RejectsShortRangeWithoutChangingOtherAlgorithms()
    {
        var inputs = Inputs() with { Range = new TimeRange(0, 3) };
        Assert.Throws<InvalidOperationException>(() => AlgorithmRunResultHandlerRegistry.For("stft").ParseParameters(inputs));
        Assert.NotNull(AlgorithmRunResultHandlerRegistry.For("psd").ParseParameters(inputs));
    }

    [Fact]
    public void BandRatio_ValidatesBothBandsAndKeepsTheirRoles()
    {
        var module = AlgorithmRunResultHandlerRegistry.For("band_ratio");
        var bands = module.ParseParameters(Inputs()).RatioBands;
        Assert.Equal(new AlgorithmRunConfiguration.FrequencyBand(4, 8), bands?.Numerator);
        Assert.Equal(new AlgorithmRunConfiguration.FrequencyBand(8, 13), bands?.Denominator);
        Assert.Throws<InvalidOperationException>(() => module.ParseParameters(Inputs() with { NumeratorHighText = "2" }));
        Assert.Throws<InvalidOperationException>(() => module.ParseParameters(Inputs() with { DenominatorHighText = "8" }));
    }

    private static AlgorithmRunInputs Inputs() => new(new TimeRange(0, 20), "F3", "F4", ["F3", "F4"],
        2000, "1", "50", "4", "8", "8", "13", "50 Hz");
}
