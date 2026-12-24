# Runs in place of the bash guards on Windows without Git Bash. hooks.json starts it only there.
#
#   ... | powershell -File without-bash.ps1 <guard name>      (the hook event as JSON on stdin)
#
# The full guards read a command the way a shell does. This file only knows the plain spelling of
# the worst cases, and it asks instead of deciding. Everything else goes through, so that a missing
# bash does not stop all work. It says once per session that the protection is reduced.
# If the event cannot be read, exit code 2 blocks the call.
param([string]$Guard = '')

# Each pattern is one line and also valid in Python, where the tests try it. Matched without case,
# except $Keys. Quoted text with a space in it is blanked first, unless it is a path.
$Commands = '(?:^|[\s;&|({])(?:(?:rm|ri|rd|rmdir|del|erase|remove-item)\b(?=[^;|&\r\n]*\s(?:-r|-fr|/s))(?=[^;|&\r\n]*[\s"''](?:[a-z]:[\\/]?\*?|[a-z]:[\\/](?:windows|users|program files[^\\/"'']*|programdata)[\\/]?(?:[^\\/\s"'']+[\\/]?)?|(?:~|\$home|\$env:(?:userprofile|systemdrive|systemroot|windir|appdata|localappdata|programfiles))[\\/]?\*?|\.{1,2}[\\/]?\*?|\*|[\\/]\*?)["'']?(?:[\s;)]|$))|format-volume|clear-disk|initialize-disk|remove-partition|diskpart|format(?:\.com)?\s+[a-z]:)'
$Tools = '(?:^|[\s;&|({])(?:git\s(?:[^;|&\r\n]*\s)?(?:push\s[^;|&\r\n]*(?:--force(?!-with-lease)|-f\b|\s\+)|push\s+(?:--force(?!-with-lease)|-f\b)|reset\s[^;|&\r\n]*--hard|clean\s[^;|&\r\n]*-[a-z]*f|(?:checkout|restore)\s(?:--\s)?\.(?:\s|$)|branch\s[^;|&\r\n]*(?-i:-D)\b|stash\s(?:drop|clear))|(?:terraform|tofu|pulumi|cdk)\s[^;|&\r\n]*(?:\bdestroy\b|-auto-approve)|kubectl\s[^;|&\r\n]*delete\s[^;|&\r\n]*(?:\b(?:ns|namespaces?|pvc?)\b|--all\b)|helm\s+(?:uninstall|delete)\s|docker\s[^;|&\r\n]*(?:system\s+prune\s[^;|&\r\n]*(?:-a|--volumes)|volume\s+(?:rm|prune)|down\s[^;|&\r\n]*(?:-v\b|--volumes))|(?:aws|gcloud|az)\s[^;|&\r\n]*(?:\sdelete\b|\sdelete-(?:db|table|bucket|stack|cluster)|\sterminate-instances|\srb\s|\srm\s[^;|&\r\n]*--recursive)|gh\s+(?:repo|release)\s+delete|(?:npm|pnpm|yarn|cargo)\s+publish(?![^;|&\r\n]*--dry-run)|(?:iwr|irm|curl|wget|invoke-webrequest|invoke-restmethod)\b[^;\r\n]*\|\s*(?:iex|invoke-expression)\b|(?:iex|invoke-expression)\b[^\r\n]*(?:\birm\b|\biwr\b|invoke-(?:web|rest)|downloadstring))'
$Databases = '(?:^|[\s;&|({])(?:psql|mysql|mariadb|sqlcmd|invoke-sqlcmd|sqlite3|redis-cli|mongosh)\b[^\r\n]*(?:\bdrop\s+(?:database|schema|table)\b|\btruncate\s+table\b|\bflush(?:all|db)\b|dropdatabase\()'
$Keys = '(?:AKIA|ASIA)[A-Z0-9]{16}|sk-(?:ant|proj)-[\w-]{24}|gh[pousr]_[A-Za-z0-9]{36}|github_pat_\w{60}|glpat-[\w.-]{20}|xox[bpas]-[\w-]{20}|sk_live_[A-Za-z0-9]{20}|AIza[\w-]{35}|-----BEGIN [A-Z ]*PRIVATE KEY-----\s*[A-Za-z0-9+/=]{40}'
$Files = '(?:^|[\\/\s"''])(?:\.env(?:\.(?:local|dev|development|prod|production|staging))?|\.envrc|id_(?:rsa|dsa|ecdsa|ed25519)|[._]netrc|\.git-credentials|\.pgpass|\.aws[\\/]credentials|\.kube[\\/]config)["'']?(?:$|[\s;|&*)])'
$Printers = '(?:^|[\s;&|({])(?:cat|type|gc|get-content|more|select-string|sls)\s'

$call = $null
try { $call = [Console]::In.ReadToEnd() | ConvertFrom-Json -ErrorAction Stop } catch { }
if ($null -eq $call -or $Guard -notmatch '^block-(destructive-commands|secret-writes|secret-reads)$') {
  [Console]::Error.WriteLine('The APEI guard could not read the call, so it was blocked.')
  exit 2
}

function Answer($decision, $reason) {
  $name = [string]$call.hook_event_name
  if ($decision -eq 'ask' -and $name -eq 'PreSkillShellCommand') {
    $decision = 'deny'
    $reason += ' (Not run while the skill loads, where nobody can be asked. Run it as a normal command to be asked.)'
  }
  @{ hookSpecificOutput = @{ hookEventName = 'PreToolUse'; permissionDecision = $decision; permissionDecisionReason = $reason } } | ConvertTo-Json -Compress
  exit 0
}

$in = $call.tool_input
$shell = @('Bash', 'PowerShell') -contains $call.tool_name
$command = [string]$in.command
$reduced = ' Git Bash is missing, so only a reduced check ran.'

if ($Guard -eq 'block-secret-reads') {
  if (@('1', 'true', 'yes', 'on') -notcontains $env:CLAUDE_PLUGIN_OPTION_GUARD_SECRET_READS) { exit 0 }
  $target = ''
  if ($shell) { if ($command -match $Printers) { $target = $command } }
  elseif ($call.tool_name -ne 'Grep') { $target = [string]$in.file_path }
  elseif ($in.output_mode -eq 'content') { $target = ([string]$in.path) + "`n" + ([string]$in.glob) }
  if ($target -match $Files) { Answer 'deny' ('This would print a file with live credentials into the conversation. Let the program load the file, or ask the user.' + $reduced) }
  exit 0
}

if ($Guard -eq 'block-secret-writes') {
  $text = ''
  if (-not $shell) { $text = @($in.content, $in.new_string, $in.new_source) -join "`n" }
  elseif ($command -match '>|set-content|add-content|out-file|tee') { $text = $command }
  foreach ($found in [regex]::Matches($text, $Keys)) {
    if ($found.Value -match 'EXAMPLE|xxxxxx|000000|123456') { continue }
    if (([string]$in.old_string).Contains($found.Value)) { continue }
    Answer 'ask' ('This writes what looks like a live credential into a file. Use an environment variable or a file that git ignores.' + $reduced)
  }
  exit 0
}

$plain = [regex]::Replace($command, '(?s)@([''"])\r?\n.*?\n\1@|(["''])(?![a-z]:|[\\/~$])[^"''\r\n]*\s[^"''\r\n]*\2', '""', 'IgnoreCase')
$folder = ([string]$call.cwd).TrimEnd('\', '/')
$whole = $folder -ne '' -and $plain -match '\s(-r|-fr|/s)' -and $plain -match ('(?:remove-item|rm|ri|rd|rmdir|del)\s[^;|&\r\n]*' + [regex]::Escape($folder) + '[\\/]?\*?["'']?(?:[\s;]|$)')
if ($whole -or $plain -match $Commands -or $plain -match $Tools -or $command -match $Databases) {
  Answer 'ask' ('This looks like a command that is hard or impossible to undo. Confirm the exact target first.' + $reduced)
}

# Once per session, so that nobody takes the reduced check for the full one.
if ($env:CLAUDE_PLUGIN_DATA -and $call.session_id -match '^[\w-]+$') {
  $mark = Join-Path $env:CLAUDE_PLUGIN_DATA ('without-bash-' + $call.session_id)
  if (-not (Test-Path -LiteralPath $mark)) {
    try {
      New-Item -ItemType File -Path $mark -Force | Out-Null
      @{ systemMessage = 'APEI: Git Bash was not found, so the safety hooks run a reduced check. Install Git for Windows for the full one, then start a new session.' } | ConvertTo-Json -Compress
    } catch { }
  }
}
exit 0
