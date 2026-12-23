namespace BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

public enum ReviewTimeControl
{
    Independent,
    Locked,
    FollowSource,
    MainCursor,
    Frozen,
}

/// <summary>Owns the lifetime of accepted source notifications within one review session.
/// A late completion may release only the motion that it started.</summary>
internal sealed class ReviewLinkDispatchState
{
    private sealed record Source(long Revision, bool Moving, bool Deferred);
    private readonly Dictionary<string, Source> sources = new(StringComparer.Ordinal);
    private long revision;

    internal long Begin(string id, bool moving)
    {
        sources[id] = new(++revision, moving, false);
        return revision;
    }

    internal bool IsCurrent(string id, long version) =>
        sources.TryGetValue(id, out var source) && source.Revision == version;

    internal bool IsMoving(string id) => sources.GetValueOrDefault(id)?.Moving == true;

    internal string[] Moving => sources.Where(pair => pair.Value.Moving).Select(pair => pair.Key).ToArray();

    internal void EndMotion(string id, long version)
    {
        if (IsCurrent(id, version)) sources[id] = sources[id] with { Moving = false };
    }

    internal void Defer(string id)
    {
        if (!sources.TryGetValue(id, out var current)) current = new(++revision, false, false);
        sources[id] = current with { Deferred = true };
    }

    internal string[] TakeDeferred()
    {
        var ids = sources.Where(pair => pair.Value.Deferred).Select(pair => pair.Key).ToArray();
        foreach (var id in ids) sources[id] = sources[id] with { Deferred = false };
        return ids;
    }

    internal void Invalidate(string id) => sources.Remove(id);
    internal void Reset() => sources.Clear();
}
