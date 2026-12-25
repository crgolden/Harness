@{
    OnePlace = @(
        @{
            Name      = 'account-root'
            Owners    = @('claude_temp.py')
            Spellings = @(
                '(?i)LOCALAPPDATA%?[\s''"\\/,()\[\]]*Temp[\s''"\\/,()\[\]]+(?:\*[\\/]+)?claude\b'
                '(?i)(?<!~[\\/])AppData[\\/]+Local[\\/]+Temp[\\/]+(?:\*[\\/]+)?claude\b'
            )
        }
    )
    Retired  = @(
        @{ Name = 'stop-gate-head'; Spellings = @('STOP GATE:'); Use = 'STOP HOOK:' }
        @{ Name = 'stop-gate'; Spellings = @('\bStop gate\b'); Use = 'Stop hook' }
        @{ Name = 'stop-gate-rules'; Spellings = @('\bstop-gate-rules\b'); Use = 'stop-hook-rules' }
        @{ Name = 'invoke-gate-module'; Spellings = @('\binvoke_\w+_gate\b'); Use = '<name>_check' }
        @{ Name = 'stop-gate-folder'; Spellings = @('\bclaude-stopgate\b'); Use = 'claude-stop-hook' }
        @{ Name = 'triage-gate-head'; Spellings = @('\bTriage gate:', '\bTRIAGE REPORT GATE:'); Use = 'Triage hook: or TRIAGE REPORT HOOK:' }
        @{ Name = 'check-called-a-gate'; Spellings = @('\b(?:goal|artifact|shell|agents-doc|main-checkout|message-display|protected-path|read-scope|session-name) gates?\b'); Use = '<name> check' }
        @{ Name = 'gates-help'; Spellings = @('These gates are here to help'); Use = 'These checks are here to help' }
    )
}
