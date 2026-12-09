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
        @{ Name = 'gates-help'; Spellings = @('These gates are here to help'); Use = 'These checks are here to help' }
    )
}
