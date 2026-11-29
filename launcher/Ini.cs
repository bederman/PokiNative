namespace KarPurLauncher;

// karpur.ini next to karpur.exe, the file the game's own PC settings page writes (runtime/cfg.c): "[section]" lines and
// "key = value" lines, keys in lower case. Changing a value keeps every other line, comment and order as it is.
class Ini
{
    readonly string path;
    readonly List<string> lines;

    public Ini(string path)
    {
        this.path = path;
        lines = File.Exists(path) ? File.ReadAllLines(path).ToList() : new List<string>();
    }

    public string? Get(string key)
    {
        foreach (var l in lines)
        {
            int eq = l.IndexOf('=');
            if (eq > 0 && l[..eq].Trim().Equals(key, StringComparison.OrdinalIgnoreCase)) return l[(eq + 1)..].Trim();
        }
        return null;
    }

    public void Set(string section, string key, string value)
    {
        key = key.ToLowerInvariant();
        for (int i = 0; i < lines.Count; i++)
        {
            int eq = lines[i].IndexOf('=');
            if (eq > 0 && lines[i][..eq].Trim().Equals(key, StringComparison.OrdinalIgnoreCase))
            {
                lines[i] = $"{key} = {value}";
                return;
            }
        }
        Insert(section, key, value);
    }

    // Like Set, but a key the file never had stays out of it unless the value leaves the game's default: the
    // launcher's fallbacks equal the game's own defaults (runtime/cfg.c), so writing them would materialize a
    // player-set line that then shadows what a later build or a device profile ships (a Deck's fps_limit=40 lost
    // to the launcher's written 60, or an older build's run_ahead=0 outranking a new default forever). A line the
    // file already has keeps following the setting, so turning a checkbox back off restores the default.
    public void SetDefault(string section, string key, string? value, bool changed)
    {
        if (value is null) return;
        key = key.ToLowerInvariant();
        for (int i = 0; i < lines.Count; i++)
        {
            int eq = lines[i].IndexOf('=');
            if (eq > 0 && lines[i][..eq].Trim().Equals(key, StringComparison.OrdinalIgnoreCase))
            {
                lines[i] = $"{key} = {value}";
                return;
            }
        }
        if (changed) Insert(section, key, value);
    }

    void Insert(string section, string key, string value)
    {
        int at = lines.FindIndex(l => l.Trim().Equals($"[{section}]", StringComparison.OrdinalIgnoreCase));
        if (at < 0)
        {
            if (lines.Count > 0 && lines[^1].Trim() != "") lines.Add("");
            lines.Add($"[{section}]");
            lines.Add($"{key} = {value}");
            return;
        }
        int end = at + 1;
        while (end < lines.Count && !lines[end].TrimStart().StartsWith('[') && lines[end].Trim() != "") end++;
        lines.Insert(end, $"{key} = {value}");
    }

    public void Save()
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllLines(path, lines);
    }
}
