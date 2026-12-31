using System;
using System.Buffers.Binary;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace BrainPlatform.Desktop.Modules.Review.Cache;

/// <summary>
/// Disposable, completed-only storage for display extrema. It never reads or
/// writes the immutable recording and keeps gap state explicit.
/// </summary>
internal sealed class ReviewDisplayLevelChunkCache
{
    private static readonly byte[] Magic = "BPRVDL02"u8.ToArray();
    private const int BucketBytes = sizeof(long) * 3 + sizeof(int) + sizeof(byte) + sizeof(double) * 2;
    private readonly string root;
    private readonly long maximumBytes;
    private readonly SemaphoreSlim gate = new(1, 1);
    private readonly Dictionary<string, CachedFileMetadata> metadataByPath = new(StringComparer.OrdinalIgnoreCase);
    private long trackedBytes;
    private bool indexLoaded;

    public ReviewDisplayLevelChunkCache(string? root = null, long maximumBytes = 512L * 1024 * 1024)
    {
        if (maximumBytes <= 0) throw new ArgumentOutOfRangeException(nameof(maximumBytes));
        this.root = root ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "BrainPlatform", "review-display-cache");
        this.maximumBytes = maximumBytes;
    }

    public async Task<ReviewDisplayLevelChunk?> TryReadAsync(
        ReviewDisplayLevelChunkKey key, CancellationToken cancellationToken)
    {
        ValidateKey(key);
        var path = GetPath(key);
        if (!File.Exists(path)) return null;

        try
        {
            var data = await File.ReadAllBytesAsync(path, cancellationToken);
            var span = data.AsSpan();
            if (span.Length < Magic.Length + sizeof(int)) return null;
            if (!span[..Magic.Length].SequenceEqual(Magic)) return null;

            var offset = Magic.Length;
            var headerLength = BinaryPrimitives.ReadInt32LittleEndian(span.Slice(offset, sizeof(int)));
            offset += sizeof(int);
            if (headerLength <= 0 || headerLength > 1024 * 1024 || span.Length - offset < headerLength) return null;
            var header = JsonSerializer.Deserialize<ChunkHeader>(span.Slice(offset, headerLength));
            offset += headerLength;
            if (header is null || !string.Equals(header.KeyFingerprint, key.Fingerprint, StringComparison.Ordinal) ||
                header.BucketCount <= 0 || header.BucketCount > 1_000_000 ||
                header.ChunkIndex != key.ChunkIndex || header.ChannelIndex != key.ChannelIndex ||
                span.Length - offset != (long)header.BucketCount * BucketBytes)
                return null;

            var buckets = new List<ReviewDisplayBucket>(header.BucketCount);
            for (var index = 0; index < header.BucketCount; index++)
            {
                var bucket = ReadBucket(span.Slice(offset, BucketBytes));
                offset += BucketBytes;
                if (!IsValid(bucket)) return null;
                buckets.Add(bucket);
            }

            await MarkAccessedAsync(path, cancellationToken);
            return new ReviewDisplayLevelChunk(key.LevelIdentity, key.ChunkIndex, buckets);
        }
        catch (EndOfStreamException) { return null; }
        catch (IOException) { return null; }
        catch (JsonException) { return null; }
    }

    public async Task StoreAsync(
        ReviewDisplayLevelChunkKey key,
        ReviewDisplayLevelChunk chunk,
        CancellationToken cancellationToken)
    {
        ValidateKey(key);
        if (!string.Equals(chunk.LevelIdentity, key.LevelIdentity, StringComparison.Ordinal) ||
            chunk.ChunkIndex != key.ChunkIndex || chunk.Buckets.Count == 0 || chunk.Buckets.Count > 1_000_000 ||
            chunk.Buckets.Any(bucket => !IsValid(bucket)))
            throw new ArgumentException("Display level chunk does not match its key or contains invalid buckets.", nameof(chunk));

        await gate.WaitAsync(cancellationToken);
        try
        {
            var path = GetPath(key);
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            var temporaryPath = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            var headerBytes = JsonSerializer.SerializeToUtf8Bytes(new ChunkHeader(
                key.Fingerprint, key.ChunkIndex, key.ChannelIndex, chunk.Buckets.Count));
            try
            {
                var payloadLength = Magic.Length + sizeof(int) + headerBytes.Length + chunk.Buckets.Count * BucketBytes;
                var payload = new byte[payloadLength];
                var span = payload.AsSpan();
                Magic.CopyTo(span);
                var offset = Magic.Length;
                BinaryPrimitives.WriteInt32LittleEndian(span.Slice(offset, sizeof(int)), headerBytes.Length);
                offset += sizeof(int);
                headerBytes.CopyTo(span.Slice(offset, headerBytes.Length));
                offset += headerBytes.Length;
                foreach (var bucket in chunk.Buckets)
                {
                    WriteBucket(span.Slice(offset, BucketBytes), bucket);
                    offset += BucketBytes;
                }
                await File.WriteAllBytesAsync(temporaryPath, payload, cancellationToken);
                File.Move(temporaryPath, path, overwrite: true);
            }
            finally
            {
                if (File.Exists(temporaryPath)) File.Delete(temporaryPath);
            }
            EnsureIndexLoaded();
            UpdateMetadataAfterStore(path);
            EnforceBounds();
        }
        finally
        {
            gate.Release();
        }
    }

    private async Task MarkAccessedAsync(string path, CancellationToken cancellationToken)
    {
        await gate.WaitAsync(cancellationToken);
        try
        {
            EnsureIndexLoaded();
            if (metadataByPath.TryGetValue(path, out var metadata))
                metadataByPath[path] = metadata with { LastAccessUtc = DateTime.UtcNow };
        }
        finally { gate.Release(); }
    }

    private void EnsureIndexLoaded()
    {
        if (indexLoaded) return;
        if (Directory.Exists(root))
        {
            foreach (var path in Directory.EnumerateFiles(root, "*.bprvd", SearchOption.AllDirectories))
            {
                var info = new FileInfo(path);
                if (!info.Exists) continue;
                metadataByPath[path] = new CachedFileMetadata(
                    path, info.Length, info.LastAccessTimeUtc, info.LastWriteTimeUtc);
                trackedBytes += info.Length;
            }
        }
        indexLoaded = true;
    }

    private void UpdateMetadataAfterStore(string path)
    {
        if (metadataByPath.Remove(path, out var removed)) trackedBytes -= removed.Length;
        var info = new FileInfo(path);
        metadataByPath[path] = new CachedFileMetadata(path, info.Length, DateTime.UtcNow, DateTime.UtcNow);
        trackedBytes += info.Length;
    }

    private void EnforceBounds()
    {
        if (trackedBytes <= maximumBytes) return;
        foreach (var metadata in metadataByPath.Values
                     .OrderBy(item => item.LastAccessUtc)
                     .ThenBy(item => item.LastWriteUtc)
                     .ToArray())
        {
            if (trackedBytes <= maximumBytes) break;
            try
            {
                if (File.Exists(metadata.Path)) File.Delete(metadata.Path);
            }
            catch (IOException) { continue; }
            if (File.Exists(metadata.Path)) continue;
            metadataByPath.Remove(metadata.Path);
            trackedBytes -= metadata.Length;
        }
    }

    private sealed record CachedFileMetadata(
        string Path, long Length, DateTime LastAccessUtc, DateTime LastWriteUtc);

    private string GetPath(ReviewDisplayLevelChunkKey key) => Path.Combine(
        root, key.Fingerprint[..2], key.Fingerprint + ".bprvd");

    private static void ValidateKey(ReviewDisplayLevelChunkKey key)
    {
        ArgumentNullException.ThrowIfNull(key);
        if (string.IsNullOrWhiteSpace(key.LevelIdentity))
            throw new ArgumentException("Display level identity is required.", nameof(key));
        ArgumentOutOfRangeException.ThrowIfNegative(key.ChunkIndex);
        ArgumentOutOfRangeException.ThrowIfNegative(key.ChannelIndex);
    }

    private static bool IsValid(ReviewDisplayBucket bucket)
    {
        if (bucket.IsGap)
        {
            return bucket.MinSampleCounter < 0 && bucket.MaxSampleCounter < 0 &&
                double.IsNaN(bucket.MinVolts) && double.IsNaN(bucket.MaxVolts);
        }

        if (bucket.SampleCount <= 0 || bucket.FirstSampleCounter > long.MaxValue - bucket.SampleCount)
            return false;
        var endExclusive = bucket.FirstSampleCounter + bucket.SampleCount;
        return bucket.MinSampleCounter >= bucket.FirstSampleCounter &&
            bucket.MaxSampleCounter >= bucket.FirstSampleCounter &&
            bucket.MinSampleCounter < endExclusive && bucket.MaxSampleCounter < endExclusive &&
            double.IsFinite(bucket.MinVolts) && double.IsFinite(bucket.MaxVolts) &&
            bucket.MinVolts <= bucket.MaxVolts;
    }

    private static void WriteBucket(Span<byte> target, ReviewDisplayBucket bucket)
    {
        BinaryPrimitives.WriteInt64LittleEndian(target[..8], bucket.FirstSampleCounter);
        BinaryPrimitives.WriteInt32LittleEndian(target.Slice(8, 4), bucket.SampleCount);
        target[12] = bucket.IsGap ? (byte)1 : (byte)0;
        BinaryPrimitives.WriteInt64LittleEndian(target.Slice(13, 8), bucket.MinSampleCounter);
        BinaryPrimitives.WriteInt64LittleEndian(target.Slice(21, 8), bucket.MaxSampleCounter);
        BinaryPrimitives.WriteDoubleLittleEndian(target.Slice(29, 8), bucket.MinVolts);
        BinaryPrimitives.WriteDoubleLittleEndian(target.Slice(37, 8), bucket.MaxVolts);
    }

    private static ReviewDisplayBucket ReadBucket(ReadOnlySpan<byte> source) =>
        new(BinaryPrimitives.ReadInt64LittleEndian(source[..8]),
            BinaryPrimitives.ReadInt32LittleEndian(source.Slice(8, 4)),
            source[12] != 0,
            BinaryPrimitives.ReadInt64LittleEndian(source.Slice(13, 8)),
            BinaryPrimitives.ReadInt64LittleEndian(source.Slice(21, 8)),
            BinaryPrimitives.ReadDoubleLittleEndian(source.Slice(29, 8)),
            BinaryPrimitives.ReadDoubleLittleEndian(source.Slice(37, 8)));

    private sealed record ChunkHeader(string KeyFingerprint, int ChunkIndex, int ChannelIndex, int BucketCount);
}

internal sealed record ReviewDisplayLevelChunkKey(string LevelIdentity, int ChunkIndex, int ChannelIndex = 0)
{
    public string Fingerprint { get; } = Convert.ToHexString(SHA256.HashData(
        Encoding.UTF8.GetBytes($"review-display-level-chunk-v2|{LevelIdentity}|{ChunkIndex}|{ChannelIndex}"))).ToLowerInvariant();
}

internal sealed record ReviewDisplayLevelChunk(
    string LevelIdentity,
    int ChunkIndex,
    IReadOnlyList<ReviewDisplayBucket> Buckets);

internal sealed record ReviewDisplayBucket(
    long FirstSampleCounter,
    int SampleCount,
    bool IsGap,
    long MinSampleCounter,
    long MaxSampleCounter,
    double MinVolts,
    double MaxVolts);
