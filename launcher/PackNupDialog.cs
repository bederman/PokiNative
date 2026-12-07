using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace KarPurLauncher;

/// <summary>Dialog for packing NUP files from base game, update, and optional DLC files.</summary>
class PackNupDialog : Form
{
    private TableLayoutPanel layout;
    private TextBox baseBox, updateBox, outputBox;
    private ListBox dlcListBox;
    private TextBox dlcIdBox;
    private CheckBox compressCheckBox;
    private Button addDlcButton, removeDlcButton, browseBaseButton, browseUpdateButton, browseOutputButton;
    private Button packButton, cancelButton;
    private TextBox logBox;
    private ProgressBar progressBar;
    private Label statusLabel;
    private List<(string Path, ulong TitleId)> dlcFiles = new();
    private CancellationTokenSource? cancellationTokenSource;

    public PackNupDialog()
    {
        Text = "Pack NUP Archive";
        Width = 900;
        Height = 800;
        StartPosition = FormStartPosition.CenterParent;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        MinimizeBox = false;
        BackColor = Theme.Back;
        try { Icon = Icon.ExtractAssociatedIcon(Environment.ProcessPath!); } catch { }

        // Main layout
        layout = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            Padding = new Padding(16),
            ColumnCount = 3,
            RowCount = 12,
            AutoSize = false,
            BackColor = Theme.Back,
        };
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));

        // Base game
        layout.Controls.Add(Theme.Label("Base Game (XCI or NSP):", muted: false), 0, 0);
        var basePanel = new Panel { Dock = DockStyle.Fill, Height = 24, BackColor = Theme.Field, Margin = new Padding(0, 0, 8, 0) };
        baseBox = Theme.TextBox();
        basePanel.Controls.Add(baseBox);
        layout.Controls.Add(basePanel, 1, 0);
        browseBaseButton = Theme.Button("Browse...", glyph: "");
        browseBaseButton.Click += (_, _) => BrowseFile(baseBox, "Game files|*.xci;*.nsp");
        browseBaseButton.Margin = new Padding(4, 0, 0, 0);
        layout.Controls.Add(browseBaseButton, 2, 0);

        // Update
        layout.Controls.Add(Theme.Label("Update (NSP):", muted: false), 0, 1);
        var updatePanel = new Panel { Dock = DockStyle.Fill, Height = 24, BackColor = Theme.Field, Margin = new Padding(0, 0, 8, 0) };
        updateBox = Theme.TextBox();
        updatePanel.Controls.Add(updateBox);
        layout.Controls.Add(updatePanel, 1, 1);
        browseUpdateButton = Theme.Button("Browse...", glyph: "");
        browseUpdateButton.Click += (_, _) => BrowseFile(updateBox, "NSP files|*.nsp");
        browseUpdateButton.Margin = new Padding(4, 0, 0, 0);
        layout.Controls.Add(browseUpdateButton, 2, 1);

        // Output path
        layout.Controls.Add(Theme.Label("Output NUP:", muted: false), 0, 2);
        var outputPanel = new Panel { Dock = DockStyle.Fill, Height = 24, BackColor = Theme.Field, Margin = new Padding(0, 0, 8, 0) };
        outputBox = Theme.TextBox();
        outputPanel.Controls.Add(outputBox);
        layout.Controls.Add(outputPanel, 1, 2);
        browseOutputButton = Theme.Button("Browse...", glyph: "");
        browseOutputButton.Click += (_, _) => BrowseFolder(outputBox);
        browseOutputButton.Margin = new Padding(4, 0, 0, 0);
        layout.Controls.Add(browseOutputButton, 2, 2);

        // DLC section
        layout.Controls.Add(Theme.Label("DLC Files (Optional):", muted: false), 0, 3);

        // DLC list
        layout.Controls.Add(Theme.Label("Added DLC:", muted: false), 0, 4);
        dlcListBox = new ListBox { Height = 100, BackColor = Theme.Card, ForeColor = Theme.Text };
        var dlcListPanel = new TableLayoutPanel { ColumnCount = 1, RowCount = 1, AutoSize = false, Dock = DockStyle.Fill };
        dlcListPanel.Controls.Add(dlcListBox, 0, 0);
        layout.Controls.Add(dlcListPanel, 1, 4);
        layout.SetRowSpan(dlcListPanel, 2);

        // DLC buttons
        var dlcButtonPanel = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.TopDown };
        removeDlcButton = Theme.Button("Remove", glyph: "");
        removeDlcButton.Click += (_, _) => RemoveDlc();
        removeDlcButton.Margin = new Padding(4, 0, 0, 0);
        dlcButtonPanel.Controls.Add(removeDlcButton);
        layout.Controls.Add(dlcButtonPanel, 2, 4);

        // DLC input row
        layout.Controls.Add(Theme.Label("Add DLC NSP:", muted: false), 0, 5);
        var dlcInputPanel = new TableLayoutPanel { ColumnCount = 2, RowCount = 3, AutoSize = false, Dock = DockStyle.Fill };
        dlcInputPanel.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        dlcInputPanel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));

        dlcInputPanel.Controls.Add(Theme.Label("File:", muted: false), 0, 0);
        var dlcPathPanel = new Panel { Dock = DockStyle.Fill, Height = 24, BackColor = Theme.Field, Margin = new Padding(0, 0, 8, 0) };
        var dlcFileBox = Theme.TextBox();
        dlcPathPanel.Controls.Add(dlcFileBox);
        var browseDlcButton = Theme.Button("Browse...", glyph: "");
        browseDlcButton.Click += (_, _) => BrowseFile(dlcFileBox, "NSP files|*.nsp");
        browseDlcButton.Margin = new Padding(4, 0, 0, 0);
        dlcInputPanel.Controls.Add(dlcPathPanel, 1, 0);
        dlcInputPanel.Controls.Add(browseDlcButton, 2, 0);

        dlcInputPanel.Controls.Add(Theme.Label("Title ID (hex):", muted: false), 0, 1);
        dlcIdBox = new TextBox { Text = "0x01008F6008C5F001", Dock = DockStyle.Fill, BackColor = Theme.Field, ForeColor = Theme.Text, BorderStyle = BorderStyle.None, Font = new Font("Segoe UI", 10f) };
        var dlcIdPanel = new Panel { Dock = DockStyle.Fill, Height = 24, BackColor = Theme.Field, Margin = new Padding(0, 0, 8, 0) };
        dlcIdPanel.Controls.Add(dlcIdBox);
        dlcInputPanel.Controls.Add(dlcIdPanel, 1, 1);

        addDlcButton = Theme.Button("Add DLC", glyph: "");
        addDlcButton.Click += (_, _) => AddDlc(dlcFileBox);
        addDlcButton.Margin = new Padding(4, 0, 0, 0);
        dlcInputPanel.Controls.Add(addDlcButton, 2, 1);

        layout.Controls.Add(dlcInputPanel, 1, 5);
        layout.SetColumnSpan(dlcInputPanel, 2);

        // Compression
        layout.Controls.Add(new Label { Text = "", AutoSize = true }, 0, 6);
        compressCheckBox = new CheckBox { Text = "Compress with zstd", AutoSize = true, ForeColor = Theme.Text, BackColor = Theme.Card };
        layout.Controls.Add(compressCheckBox, 1, 6);

        // Log area
        layout.Controls.Add(new Label { Text = "Log:", AutoSize = true }, 0, 7);
        logBox = new TextBox
        {
            Multiline = true,
            ReadOnly = true,
            ScrollBars = ScrollBars.Both,
            WordWrap = false,
            Height = 200,
            BackColor = Theme.Card,
            ForeColor = Theme.Muted,
            BorderStyle = BorderStyle.FixedSingle,
            Font = new Font("Cascadia Mono", 8.5f),
        };
        layout.Controls.Add(logBox, 1, 7);
        layout.SetColumnSpan(logBox, 2);
        layout.SetRowSpan(logBox, 3);

        // Status
        statusLabel = Theme.Label("Ready to pack NUP", 9.5f, muted: true);
        layout.Controls.Add(statusLabel, 0, 10);
        layout.SetColumnSpan(statusLabel, 3);

        // Progress bar
        progressBar = new ProgressBar { Style = ProgressBarStyle.Marquee, Height = 4, Visible = false };
        layout.Controls.Add(progressBar, 0, 11);
        layout.SetColumnSpan(progressBar, 3);

        // Buttons
        var buttonPanel = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.RightToLeft, Dock = DockStyle.Bottom, Padding = new Padding(0, 0, 0, 0) };
        cancelButton = Theme.Button("Cancel", glyph: "");
        cancelButton.Click += (_, _) => Close();
        cancelButton.Margin = new Padding(8, 0, 0, 0);
        packButton = Theme.Button("Pack NUP", true, glyph: "");
        packButton.Click += (_, _) => PackNup();
        packButton.Margin = new Padding(0, 0, 0, 0);
        buttonPanel.Controls.Add(cancelButton);
        buttonPanel.Controls.Add(packButton);
        layout.Controls.Add(buttonPanel, 0, 11);
        layout.SetColumnSpan(buttonPanel, 3);

        Controls.Add(layout);
    }

    private void BrowseFile(TextBox textBox, string filter)
    {
        using var dialog = new OpenFileDialog { Filter = filter };
        if (dialog.ShowDialog(this) == DialogResult.OK)
            textBox.Text = dialog.FileName;
    }

    private void BrowseFolder(TextBox textBox)
    {
        using var dialog = new SaveFileDialog { Filter = "NUP files|*.nup", DefaultExt = "nup" };
        if (dialog.ShowDialog(this) == DialogResult.OK)
            textBox.Text = dialog.FileName;
    }

    private void AddDlc(TextBox fileBox)
    {
        string filePath = fileBox.Text.Trim();
        string idText = dlcIdBox.Text.Trim();

        if (string.IsNullOrEmpty(filePath) || !File.Exists(filePath))
        {
            MessageBox.Show(this, "Please select a valid DLC file", "Invalid DLC", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        if (!ulong.TryParse(idText.Replace("0x", ""), System.Globalization.NumberStyles.HexNumber, null, out var titleId))
        {
            MessageBox.Show(this, "Invalid title ID format (use hex, e.g., 0x01008F6008C5F001)", "Invalid Title ID", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        dlcFiles.Add((filePath, titleId));
        RefreshDlcList();
        fileBox.Clear();
        dlcIdBox.Text = "0x01008F6008C5F001";
    }

    private void RemoveDlc()
    {
        if (dlcListBox.SelectedIndex >= 0)
        {
            dlcFiles.RemoveAt(dlcListBox.SelectedIndex);
            RefreshDlcList();
        }
    }

    private void RefreshDlcList()
    {
        dlcListBox.Items.Clear();
        foreach (var (path, id) in dlcFiles)
            dlcListBox.Items.Add($"{Path.GetFileName(path)} ({id:X016})");
    }

    private void PackNup()
    {
        string basePath = baseBox.Text.Trim();
        string updatePath = updateBox.Text.Trim();
        string outputPath = outputBox.Text.Trim();

        if (string.IsNullOrEmpty(basePath) || !File.Exists(basePath))
        {
            MessageBox.Show(this, "Please select a valid base game file", "Invalid Base Game", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        if (string.IsNullOrEmpty(updatePath) || !File.Exists(updatePath))
        {
            MessageBox.Show(this, "Please select a valid update file", "Invalid Update", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        if (string.IsNullOrEmpty(outputPath))
        {
            MessageBox.Show(this, "Please specify an output file path", "Invalid Output", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        // Disable controls
        packButton.Enabled = false;
        cancelButton.Enabled = false;
        progressBar.Visible = true;
        logBox.Clear();

        // Start packing in background
        cancellationTokenSource = new CancellationTokenSource();
        _ = Task.Run(() => RunPacking(basePath, updatePath, outputPath, compressCheckBox.Checked, cancellationTokenSource.Token));
    }

    private async Task RunPacking(string basePath, string updatePath, string outputPath, bool compress, CancellationToken cancellation)
    {
        try
        {
            Log("Starting NUP packing...");
            
            // Build command line
            var args = new StringBuilder();
            args.Append($"\"{outputPath}\" ");
            args.Append($"--base \"{basePath}\" ");
            args.Append($"--update \"{updatePath}\" ");
            
            if (dlcFiles.Count > 0)
            {
                args.Append("--dlc ");
                foreach (var (path, _) in dlcFiles)
                    args.Append($"\"{path}\" ");
                
                args.Append("--dlc-id ");
                foreach (var (_, id) in dlcFiles)
                    args.Append($"0x{id:X016} ");
            }
            
            if (compress)
                args.Append("--compress ");
            
            // Find Python
            string pythonPath = FindPython();
            if (string.IsNullOrEmpty(pythonPath))
                throw new Exception("Python not found; ensure Python 3.11+ is installed");
            
            string toolPath = Path.Combine(Path.GetDirectoryName(pythonPath) ?? "", "..", "tools", "pack_nup.py");
            if (!File.Exists(toolPath))
                toolPath = "tools/pack_nup.py";
            
            Log($"Python: {pythonPath}");
            Log($"Tool: {toolPath}");
            Log($"Command: {args}");
            Log("");
            
            // Run Python tool
            var psi = new ProcessStartInfo(pythonPath, $"{toolPath} {args}")
            {
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                CreateNoWindow = true,
            };
            
            using var process = Process.Start(psi);
            if (process == null)
                throw new Exception("Failed to start Python process");
            
            using var cancellationRegistration = cancellation.Register(() =>
            {
                try { process.Kill(entireProcessTree: true); }
                catch { }
            });
            
            // Read output line by line
            while (!process.StandardOutput.EndOfStream)
            {
                string? line = process.StandardOutput.ReadLine();
                if (line != null)
                    BeginInvoke(() => logBox.AppendText(line + Environment.NewLine));
            }
            
            string errors = process.StandardError.ReadToEnd();
            if (!string.IsNullOrEmpty(errors))
                BeginInvoke(() => logBox.AppendText(errors + Environment.NewLine));
            
            process.WaitForExit();
            
            BeginInvoke(() =>
            {
                if (process.ExitCode == 0)
                {
                    Log("");
                    Log("✓ NUP packing completed successfully!");
                    statusLabel.Text = "NUP packed successfully";
                    statusLabel.ForeColor = System.Drawing.Color.LimeGreen;
                    
                    // Save log to file
                    string logPath = Path.ChangeExtension(outputPath, ".log");
                    File.WriteAllText(logPath, logBox.Text);
                    Log($"Log saved to: {logPath}");
                }
                else
                {
                    Log("");
                    Log($"✗ Packing failed with exit code {process.ExitCode}");
                    statusLabel.Text = "Packing failed";
                    statusLabel.ForeColor = System.Drawing.Color.Red;
                }
                
                progressBar.Visible = false;
                packButton.Enabled = true;
                cancelButton.Text = "Close";
                cancelButton.Enabled = true;
            });
        }
        catch (OperationCanceledException)
        {
            BeginInvoke(() =>
            {
                Log("Packing cancelled by user");
                statusLabel.Text = "Cancelled";
                progressBar.Visible = false;
                packButton.Enabled = true;
                cancelButton.Enabled = true;
            });
        }
        catch (Exception e)
        {
            BeginInvoke(() =>
            {
                Log($"✗ Error: {e.Message}");
                statusLabel.Text = "Error occurred";
                statusLabel.ForeColor = System.Drawing.Color.Red;
                progressBar.Visible = false;
                packButton.Enabled = true;
                cancelButton.Enabled = true;
            });
        }
    }

    private string? FindPython()
    {
        // Try common Python installations
        var candidates = new[]
        {
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Python314", "python.exe"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Python313", "python.exe"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Python", "Python314", "python.exe"),
            "python",
        };

        foreach (var candidate in candidates)
        {
            if (File.Exists(candidate))
                return candidate;
            
            // Check PATH
            try
            {
                var psi = new ProcessStartInfo("where", candidate) { UseShellExecute = false, RedirectStandardOutput = true, CreateNoWindow = true };
                using var p = Process.Start(psi);
                if (p != null)
                {
                    string result = p.StandardOutput.ReadToEnd().Trim();
                    if (!string.IsNullOrEmpty(result))
                        return result;
                }
            }
            catch { }
        }

        return null;
    }

    private void Log(string message)
    {
        BeginInvoke(() =>
        {
            logBox.AppendText($"[{DateTime.Now:HH:mm:ss}] {message}{Environment.NewLine}");
        });
    }
}
