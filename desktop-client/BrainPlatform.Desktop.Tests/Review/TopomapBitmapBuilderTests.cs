using System.Windows;
using System.Windows.Media;
using BrainPlatform.Desktop.Shared.Controls.Topomap;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class TopomapBitmapBuilderTests
{
    [Fact]
    public void BuildPixelBuffer_BleedsOutsideHeadRimWithoutLeakingIntoInteriorConvexHullNulls()
    {
        const int size = 65;
        var grid = new List<IReadOnlyList<double?>>(size);
        for (var r = 0; r < size; r++)
        {
            var y = -1.0 + 2.0 * r / (size - 1);
            var row = new double?[size];
            for (var c = 0; c < size; c++)
            {
                var x = -1.0 + 2.0 * c / (size - 1);
                // Full circle except an explicit interior masked hole at y > 0.35 (simulating sparse convex-hull mask)
                if (x * x + y * y <= 1.0 + 1e-9 && y <= 0.35)
                    row[c] = 1.0;
            }
            grid.Add(row);
        }

        var pixels = TopomapBitmapBuilder.BuildPixelBuffer(grid, size, size, _ => Colors.Red, alpha: 255);

        // Rim outside-head pixels adjacent to (row=0, col=32) must be filled so bilinear scaling has no white gaps
        Assert.Equal(255, pixels[(0 * size + 31) * 4 + 3]);
        Assert.Equal(255, pixels[(0 * size + 33) * 4 + 3]);

        // Inside-head masked null cell at (x=0, y=0.5 -> row=48, col=32) must stay strictly transparent
        Assert.Equal(0, pixels[(48 * size + 32) * 4 + 3]);
    }

    [Fact]
    public void ComputeAlignedImageRect_ExpandsByHalfGridStepToAlignEdgeCenters()
    {
        var head = new Rect(100, 100, 128, 128);
        var aligned = TopomapBitmapBuilder.ComputeAlignedImageRect(head, 65, 65);
        // step = 128 / 64 = 2.0; half-step = 1.0
        Assert.Equal(99.0, aligned.X, 6);
        Assert.Equal(99.0, aligned.Y, 6);
        Assert.Equal(130.0, aligned.Width, 6);
        Assert.Equal(130.0, aligned.Height, 6);
    }
}
