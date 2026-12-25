---
name: orphaned-git-processes
description: Decide whether accumulated git processes are actually slowing the machine, and clear only genuine orphans. Read before killing any git process. Old, parentless git.exe is normally one git fsmonitor--daemon per live worktree (core.fsmonitor true), which must never be killed. But daemons far outnumbering your repos means leaked daemons for throwaway worktrees (test fixtures under the temp folder), which ARE killable. Classify each daemon by the worktree in its IPC pipe name, never by command line alone. Use whenever the operator says the machine is slow, crawling, bogged down, dragging, or grinding; that wall-clock time has gotten worse; that builds, tests or agents take longer than they used to; or reports high CPU, memory pressure, low RAM, or fan noise. Also use when asked about orphaned, leaked, zombie, undisposed or accumulating processes, or when Task Manager shows many git.exe. Triggers - everything is slow, the machine is crawling, why is this taking so long, wall-clock time is bad, we are at 90% memory, what is eating my CPU, are there leftover processes, why are there so many git.exe, what is git fsmonitor--daemon, clean up stale git processes, the agents made my machine unusable.
---

# Orphaned Git Processes

Long multi-agent sessions are suspected of leaving `git` processes running after the command that spawned them has
returned. Most long-lived git processes are not leaks: `git fsmonitor--daemon` is a designed persistent daemon, one
per worktree git has run a status in (pattern 6). A daemon count is normal only when it matches the worktrees in
live use; daemons serving throwaway worktrees are leaks (pattern 7). Split daemons by the worktree each one serves,
never by command line alone.

**This is a diagnostic, not a ritual.** It must be able to conclude "git is not the problem" and stop. Killing
processes always produces a satisfying-looking log, which is why the check in step 2 exists.

## Workflow

1. **Measure before touching anything.** Run the measurement script below. It captures `ParentProcessId`,
   `StartTime`, CPU seconds, working set, command line and served worktree for every `git*` process. Killing first
   destroys the only evidence that explains where they come from.
2. **Apply the check.** The script prints a `VERDICT:` line. If it reads `NOT-THE-CAUSE`, report the figure and
   **stop killing git**. The slowdown still needs diagnosing: a clean git verdict ends this skill's kill step, not
   the operator's complaint. Look at dev servers, `node`, dotnet build servers and test hosts, and at two more
   sources:
   - **OneDrive syncing live Claude transcripts.** When `~/.claude` is a junction into OneDrive, each live session
     appends to a `.jsonl` of tens of MB every few seconds, and OneDrive re-examines large, constantly changing
     files. List what OneDrive wrote in the last 15 minutes before blaming anything else. Excluding `projects/`
     from sync is the operator's decision, never a cleanup step.
   - **Playwright browser daemons are not leaks by default.** A `cliDaemon.js <session> --headed --persistent`
     keeps a full Chrome tree alive, and its launching process is always gone because the daemon detaches. That
     shape is usually a browser the operator is signed into for a peer's work. Tell it apart from the operator's
     own Chrome by its `ms-playwright\daemon\...` user-data-dir, count it, and ask every peer who owns it. Never
     close it; that destroys the signed-in profile.
   A handful of git processes holding a few tens of MB is normal.
3. **Kill only the orphans**, using the stop script. It kills exactly what the measurement classified as a
   candidate or a throwaway-worktree daemon. It never touches a GUI application, a young process or a daemon
   serving a live worktree.
4. **Verify after a settle of at least 2 seconds.** Never report from `Stop-Process`'s own output.
5. **Sweep for stale locks and report them.** Do not delete a `.git/index.lock`.
6. **Report the real numbers**: the verdict line, the counts per kind and the working set before and after.

## Rules

- **Never blanket-match `git*`.** `GitHubDesktop` starts with "Git" and is the operator's GUI application. So do
  `git-lfs`, `git-credential-*` and `git-remote-https`, which may be doing real work. Default scope is bare `git`
  plus `git-remote-*` and `git-credential-*` that are old and idle.
- **Never kill a young or busy git process.** One that started seconds ago is running a real command, probably one
  this session started.
- **Never kill a `git fsmonitor--daemon` that serves a live worktree.** It is long-lived and parentless *by
  design*. Killing it is worse than useless: git restarts one on the next command in that repo, and the replacement
  pays a full cold rescan of the worktree, so the machine gets slower. Classify by `CommandLine`, never by age or
  parentage.
- **A daemon serving a throwaway worktree is a leak, and is killable.** The restart argument above depends on a
  future git command in that worktree. A test fixture under `%TEMP%` never gets one. Find the worktree from the
  daemon's IPC pipe: each daemon serves `\\.\pipe\<worktree with ':' as '_'>\.git\fsmonitor--daemon.ipc`, and
  `GetNamedPipeServerProcessId` on that pipe gives its PID. Both scripts below do this. A daemon whose pipe cannot
  be resolved to a PID stays unclassified and is never killed.
- **Classify by `CommandLine` before counting.** Age and a blank parent do not distinguish a leaked process from a
  daemon that detached on purpose. A count that has not been split by command line is not a finding.
- **An unreadable command line means "do not kill", never "kill".** A process can exit between the CIM snapshot and
  the `Get-Process` lookup, or refuse the read. Both scripts treat null *and* whitespace as unclassifiable and leave
  the process alone, or the measurement's warning is a promise the stop script breaks.
- **Capture parentage before killing, every time.** "Multi-agent runs spawn git and never dispose it" is a
  hypothesis, not an established fact; a fresh capture is the authority, never an earlier figure.
- **Do not run this unprompted** against processes this session did not start, unless the operator has reported a
  slowdown.

## Patterns and traps

### 1. `git*` matches the operator's GUI application

`Get-Process git*` matches `GitHubDesktop`. A run firing on "feels slow" must not close GitHub Desktop. Scope by an
exact name list.

### 2. `Stop-Process` reports success for processes that are still alive

A process `Stop-Process` reported killed can still be listed a moment later, mid-exit. **The kill log is not the
verification.** Re-enumerate after a settle and report from that. `taskkill /F /T` is the fallback for a process
that genuinely will not die.

### 3. Killing the evidence

A `git-remote-https` in the set means a fetch or push is in flight. Without its command line the interrupted
operation cannot be named or resumed, which is why the measurement captures `CommandLine`.

### 4. Stale `.git/index.lock` afterwards

The next git command in an affected repo fails with `Unable to create '.../.git/index.lock': File exists.` This is a
consequence of the fix. Expect it, sweep for it, report it, and let the operator decide. Deleting a lock belonging
to a live process corrupts repository state.

### 5. The count is a timestamp, not a fact

A count against a live process table describes one instant. If asked "is it happening again", re-measure rather than
answering from an earlier figure in the transcript.

### 6. `git fsmonitor--daemon` is the population, and it is not a leak

With `core.fsmonitor = true` in the global git config, git starts one
`git fsmonitor--daemon run --detach --ipc-threads=8` per worktree on first use and keeps it alive to serve later
`git status` calls. The invariant is **one per worktree git has ever run a status in, for as long as the daemon
lives**, and a worktree can be abandoned while its daemon keeps running (pattern 7).

- **`--detach` means the parent is gone on purpose.** The measurement script renders an exited parent as
  `PARENT-GONE`, which reads exactly like an abandoned orphan. It is not one. Do not infer a leak from a missing
  parent.
- **Age is meaningless for a daemon.** A daemon serving a live worktree for days uses a fraction of a CPU-second per
  hour and a few MB; quote its working set as a range across captures, since it moves.

**The classifier, not a constant, drives the verdict.** Run the measurement twice, differing only in the
`fsmonitor--daemon` pattern: with the real pattern the live daemons are excluded; with a non-matching pattern the
same processes reappear as candidates. Re-run that control after any edit to the classification, or the pass means
nothing.

### 7. A test harness that runs real git in temp repos leaks one daemon per repo, per run

A harness that `git init`s throwaway repos under the temp folder and runs `git status` in them, with the global
`core.fsmonitor true`, starts one `fsmonitor--daemon` per fixture repo per run, every one with the same command
line, so a classification that excludes every daemon reads `NOT-THE-CAUSE`. Map each pipe to its worktree: a daemon
serving a temp fixture path is a leak and safe to stop; one serving a live repository is not.

- **The fix belongs in the harness, not the kill.** A harness that `git init`s a throwaway repo sets
  `core.fsmonitor false` in it, or this pattern returns.
- **A daemon count far above the number of repos you work in is the signal.** Compare the two before trusting the
  verdict.
- **Old fixture directories still existing does not prove a daemon held them.** Git writes loose objects
  read-only, and `shutil.rmtree(ignore_errors=True)` silently skips a read-only file on Windows, so a harness's temp
  root can pile up with no daemon involved. Its cleanup clears the read-only bit and retries instead of ignoring the
  error.

## Scripts

Write each to the session scratchpad and run with `pwsh -File "<abs path>"`. Never inline them with `-Command`; the
PreToolUse hook rejects operators and separators in a bare command.

### Measure (always first)

```powershell
param([string[]]$ExtraThrowawayRoots = @())

$GuiNames = @('GitHubDesktop')
$MinAgeMinutes = 10
$ThrowawayRoots = @([System.IO.Path]::GetFullPath($env:TEMP)) + $ExtraThrowawayRoots

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class PipeOwner {
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sa, uint disp, uint flags, IntPtr tmpl);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetNamedPipeServerProcessId(IntPtr pipe, out uint pid);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool CloseHandle(IntPtr h);
    public static long ServerPid(string pipe) {
        IntPtr h = CreateFileW(pipe, 0x80000000, 3, IntPtr.Zero, 3, 0, IntPtr.Zero);
        if (h == new IntPtr(-1)) { return -1; }
        try { uint pid; return GetNamedPipeServerProcessId(h, out pid) ? pid : -1; }
        finally { CloseHandle(h); }
    }
}
'@

$worktreeByPid = @{}
foreach ($pipe in ([System.IO.Directory]::GetFiles('\\.\pipe\') | Where-Object { $_ -match 'fsmonitor--daemon\.ipc$' })) {
    $serverPid = [PipeOwner]::ServerPid($pipe)
    if ($serverPid -gt 0) {
        $worktreeByPid[[int]$serverPid] = (($pipe -replace '^\\\\\.\\pipe\\', '') -replace '^([A-Za-z])_', '$1:') -replace '[\\/]\.git[\\/]fsmonitor--daemon\.ipc$', ''
    }
}

$isThrowaway = {
    param($worktree)
    if (-not (Test-Path -LiteralPath $worktree)) { return $true }
    foreach ($root in $ThrowawayRoots) {
        if ($worktree.StartsWith($root.TrimEnd('\') + '\', [System.StringComparison]::OrdinalIgnoreCase)) { return $true }
    }
    return $false
}

$cim = @{}
foreach ($c in (Get-CimInstance Win32_Process -Filter "Name LIKE 'git%'" -ErrorAction SilentlyContinue)) {
    $cim[[int]$c.ProcessId] = $c
}
$parents = @{}
foreach ($c in (Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)) { $parents[[int]$c.ProcessId] = $c.Name }

$rows = foreach ($c in $cim.Values) {
    $p = Get-Process -Id $c.ProcessId -ErrorAction SilentlyContinue
    $short = $c.Name -replace '\.exe$', ''
    $worktree = $worktreeByPid[[int]$c.ProcessId]
    [pscustomobject]@{
        Id           = $c.ProcessId
        Name         = $short
        Kind         = $(if ($GuiNames -contains $short) { 'gui' }
                         elseif ([string]::IsNullOrWhiteSpace($c.CommandLine)) { 'unreadable' }
                         elseif ($c.CommandLine -match 'fsmonitor--daemon') {
                             if ([string]::IsNullOrWhiteSpace($worktree)) { 'fsmonitor-unmapped' }
                             elseif (& $isThrowaway $worktree) { 'fsmonitor-throwaway' }
                             else { 'fsmonitor-live' } }
                         else { 'candidate' })
        AgeMinutes   = $(try { [math]::Round(((Get-Date) - $p.StartTime).TotalMinutes, 1) } catch { 'unknown' })
        CpuSeconds   = $(try { [math]::Round($p.CPU, 2) } catch { 'unknown' })
        WorkingSetMB = $(if ($p) { [math]::Round($p.WorkingSet64 / 1MB, 1) } else { 0 })
        ParentPid    = $c.ParentProcessId
        ParentState  = $(if ($parents.ContainsKey([int]$c.ParentProcessId)) { "alive:$($parents[[int]$c.ParentProcessId])" } else { 'PARENT-GONE' })
        Worktree     = $worktree
        CommandLine  = $c.CommandLine
    }
}

$rows | Sort-Object Kind, Worktree, AgeMinutes | Format-Table Id, Name, Kind, AgeMinutes, WorkingSetMB, ParentState, Worktree -AutoSize
$scratch = Join-Path ($env:CLAUDE_CODE_TMPDIR ?? $env:TEMP) 'claude'
New-Item -ItemType Directory -Force -Path $scratch | Out-Null
$capture = Join-Path $scratch 'git-process-capture.csv'
$rows | Export-Csv -NoTypeInformation -Path $capture
Write-Output "Full capture with command lines and worktrees: $capture"

$sumMB = { param($set) [math]::Round((($set | Measure-Object WorkingSetMB -Sum).Sum), 1) }
$live = @($rows | Where-Object { $_.Kind -eq 'fsmonitor-live' })
$unmapped = @($rows | Where-Object { $_.Kind -eq 'fsmonitor-unmapped' })
$old = { param($r) $r.AgeMinutes -ne 'unknown' -and $r.AgeMinutes -ge $MinAgeMinutes }
$cand = @($rows | Where-Object { ($_.Kind -eq 'candidate' -or $_.Kind -eq 'fsmonitor-throwaway') -and (& $old $_) })
$throwaway = @($cand | Where-Object { $_.Kind -eq 'fsmonitor-throwaway' })

Write-Output ''
Write-Output "Throwaway roots: $($ThrowawayRoots -join '; ')"
Write-Output "fsmonitor daemons serving live worktrees (never kill): $($live.Count)   $(& $sumMB $live) MB   across $(@($live.Worktree | Select-Object -Unique).Count) worktrees"
Write-Output "fsmonitor daemons serving throwaway or deleted worktrees: $($throwaway.Count)   $(& $sumMB $throwaway) MB"
Write-Output "Orphan candidates in total (>= $MinAgeMinutes min, not GUI, not a live daemon): $($cand.Count)   $(& $sumMB $cand) MB"

$unreadable = @($rows | Where-Object { $_.Kind -eq 'unreadable' })
if ($unreadable.Count -gt 0 -or $unmapped.Count -gt 0) {
    Write-Output "WARNING: $($unreadable.Count) unreadable command line(s) and $($unmapped.Count) daemon(s) with no resolvable pipe - unclassifiable, excluded from the verdict, and never killed. PIDs: $((@($unreadable) + @($unmapped)).Id -join ', ')"
}

$candMB = & $sumMB $cand
if ($cand.Count -ge 5 -or $candMB -ge 150) {
    Write-Output "VERDICT: CONTRIBUTOR - $($cand.Count) candidates / $candMB MB. Inspect their command lines and worktrees, then proceed to the stop script."
}
else {
    Write-Output "VERDICT: NOT-THE-CAUSE - $($cand.Count) candidates / $candMB MB. STOP. Do not kill. Look at node, dev servers, dotnet build servers and test hosts."
}
```

**The verdict counts orphan candidates only**: non-daemon git processes that are old enough, plus daemons serving
a throwaway or deleted worktree. GUI processes, young processes and daemons serving live worktrees are excluded
before the threshold is applied. Counting every non-GUI process reads a machine of healthy daemons as a
contributor; excluding every daemon reads a machine of leaked fixture daemons as clean.

**Control for the worktree axis:** run as-is, then with `-ExtraThrowawayRoots "$env:USERPROFILE\source\repos"`,
which plants the live repos as throwaway. The live daemons must move from `fsmonitor-live` to candidates. Re-run
both after any edit to the classification. Do not run the two in parallel; the PreToolUse gate-cadence hook treats
the second as a gate beside the first and denies it.

The `5` / `150 MB` thresholds are a starting point, not a boundary. Print the real figures every time.

### Stop (only after a CONTRIBUTOR verdict)

It kills only what the measurement classified, read back from its capture, so there is exactly one classifier. It
refuses a capture older than 10 minutes, and it skips any PID whose command line no longer matches the capture
(exited, or reused).

```powershell
$MinAgeMinutes = 10
$MaxCaptureAgeMinutes = 10

$capture = Join-Path ($env:CLAUDE_CODE_TMPDIR ?? $env:TEMP) 'claude\git-process-capture.csv'
if (-not (Test-Path $capture)) { Write-Output 'No capture. Run the measurement script first.'; exit 1 }
$captureAge = ((Get-Date) - (Get-Item $capture).LastWriteTime).TotalMinutes
if ($captureAge -gt $MaxCaptureAgeMinutes) { Write-Output ("Capture is {0:N0} min old. Re-run the measurement script." -f $captureAge); exit 1 }

$rows = @(Import-Csv $capture)
$targets = @($rows | Where-Object {
    ($_.Kind -eq 'candidate' -or $_.Kind -eq 'fsmonitor-throwaway') -and
    $_.AgeMinutes -ne 'unknown' -and [double]$_.AgeMinutes -ge $MinAgeMinutes
})
$protected = @($rows | Where-Object { $_.Kind -eq 'fsmonitor-live' })
Write-Output "Targets from capture: $($targets.Count)   protected live daemons: $($protected.Count)   left alone (gui/unreadable/unmapped/young): $($rows.Count - $targets.Count - $protected.Count)"
if ($targets.Count -eq 0) { Write-Output 'Nothing to stop.'; exit 0 }

$live = @{}
foreach ($c in (Get-CimInstance Win32_Process -Filter "Name LIKE 'git%'" -ErrorAction SilentlyContinue)) { $live[[int]$c.ProcessId] = $c.CommandLine }
$beforeCount = $live.Count
$beforeMB = [math]::Round(((Get-Process -Id @($live.Keys) -ErrorAction SilentlyContinue | Measure-Object WorkingSet64 -Sum).Sum / 1MB), 1)

$requested = @()
foreach ($t in $targets) {
    $id = [int]$t.Id
    if ($live[$id] -ne $t.CommandLine) { Write-Output ("  SKIP {0,-8} exited, or PID reused since the capture" -f $id); continue }
    try { Stop-Process -Id $id -Force -ErrorAction Stop; $requested += $id }
    catch { Write-Output ("  FAILED {0,-8} :: {1}" -f $id, $_.Exception.Message) }
}
Write-Output "Stop requested: $($requested.Count)"

Start-Sleep -Seconds 3

$afterIds = @(Get-CimInstance Win32_Process -Filter "Name LIKE 'git%'" -ErrorAction SilentlyContinue | ForEach-Object { [int]$_.ProcessId })
$afterMB = [math]::Round(((Get-Process -Id $afterIds -ErrorAction SilentlyContinue | Measure-Object WorkingSet64 -Sum).Sum / 1MB), 1)
$survivors = @($requested | Where-Object { $afterIds -contains $_ })
$protectedAlive = @($protected | Where-Object { $afterIds -contains [int]$_.Id })

Write-Output ''
Write-Output "VERIFIED after settle: git* $beforeCount -> $($afterIds.Count); $beforeMB MB -> $afterMB MB"
Write-Output "Protected live daemons still running: $($protectedAlive.Count) of $($protected.Count)"
if ($survivors.Count -gt 0) {
    Write-Output "SURVIVORS ($($survivors.Count)) - retry with: taskkill /F /T /PID <id>   (see pattern 2): $($survivors -join ', ')"
}
else { Write-Output 'All targeted processes confirmed gone.' }
```

### Stale lock sweep (report only)

```powershell
$root = $env:HARNESS_WORKSPACE
$locks = @(Get-ChildItem -Path $root -Recurse -Force -Depth 4 -Filter 'index.lock' -File -ErrorAction SilentlyContinue |
    Where-Object { $_.DirectoryName -like '*\.git' })

Write-Output "Stale .git/index.lock candidates: $($locks.Count)"
foreach ($l in $locks) { Write-Output ("  {0}   (written {1})" -f $l.FullName, $l.LastWriteTime) }
Write-Output ''
Write-Output 'REPORT ONLY. A lock may belong to a live git process.'
```
