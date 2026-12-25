@{
    Schema   = 1
    Repo     = 'Harness'
    Workflow = '.github/workflows/ci.yml'
    Sonar    = @{ ProjectKey = 'crgolden_Harness' }
    Probe    = @{ Kind = 'pytest'; Roots = @{ 'tests/' = 'pytest' } }
    Steps    = @(
        @{ Name = 'Install dependencies'; Delivery = $true }
        @{ Name = 'Ruff lint'; Tier = 'Fast'; Run = @('python', '-m', 'ruff', 'check', '.'); Inputs = @('*.py', 'pyproject.toml') }
        @{ Name = 'Ruff format check'; Tier = 'Fast'; Run = @('python', '-m', 'ruff', 'format', '--check', '.'); Inputs = @('*.py', 'pyproject.toml') }
        @{ Name = 'Mypy'; Tier = 'Fast'; Run = @('python', '-m', 'mypy', '--always-true', 'ON_WINDOWS'); Inputs = @('*.py', 'stubs/*', 'pyproject.toml') }
        @{ Name = 'Mypy for Linux'; Tier = 'Fast'; Run = @('python', '-m', 'mypy', '--platform', 'linux', '--always-false', 'ON_WINDOWS', '--cache-dir', '.mypy_cache/linux'); Inputs = @('*.py', 'stubs/*', 'pyproject.toml') }
        @{ Name = 'Import contracts'; Tier = 'Fast'; Run = @('lint-imports'); Inputs = @('*.py', 'pyproject.toml') }
        @{ Name = 'Hook source lint'; Tier = 'Fast'; Run = @('python', '-m', 'harness.entries.hook_source_lint'); Inputs = @('harness/*') }
        @{ Name = 'Stop hook card lint'; Tier = 'Fast'; Volatile = $true; Run = @('python', '-m', 'harness.entries.stop_hook_card_lint'); Inputs = @('harness/*', 'skills/*') }
        @{ Name = 'Hook-status data lint'; Tier = 'Fast'; Volatile = $true; Run = @('python', '-m', 'harness.entries.hook_status_data_lint'); Inputs = @('harness/*', 'skills/*') }
        @{ Name = 'Parking-lot page lint'; Tier = 'Fast'; Volatile = $true; Run = @('python', '-m', 'harness.entries.parking_lot_page_lint'); Inputs = @('harness/*', 'skills/*') }
        @{ Name = 'Skill script lint'; Tier = 'Fast'; Run = @('python', '-m', 'harness.entries.skill_script_lint'); Inputs = @('harness/*', 'skills/*') }
        @{ Name = 'Fixture teardown lint'; Tier = 'Fast'; Run = @('python', '-m', 'harness.entries.fixture_teardown_lint'); Inputs = @('harness/*', 'tests/*', 'integration/*') }
        @{ Name = 'Tree source lint'; Tier = 'Fast'; Run = @('python', '-m', 'harness.entries.tree_source_lint'); Inputs = @('*.py') }
        @{ Name = 'Plugin hooks check'; Tier = 'Fast'; Run = @('python', '-m', 'harness.entries.plugin_hooks_cli', '--check'); Inputs = @('harness/*', 'hooks/*', '.claude-plugin/*') }
        @{ Name = 'Settings sample lint'; Tier = 'Fast'; Run = @('python', '-m', 'harness.entries.settings_sample_lint'); Inputs = @('harness/*', 'settings/*') }
        @{ Name = 'Hook messages export current'; Tier = 'Fast'; Run = @('python', '-m', 'harness.entries.messages_cli', 'current', 'messages/defaults.json'); Inputs = @('harness/*', 'messages/*') }
        @{ Name = 'Repos-audit remedies config lint'; Tier = 'Fast'; Run = @('python', '-m', 'harness.entries.remedies_config_lint'); Inputs = @('harness/*', 'skills/*') }
        @{
            Name   = 'Python unit tests'
            Inputs = @('*', '!integration/*')
            Run    = @('python', '-m', 'pytest', 'tests', '-q', '--cov=harness', '--cov-report=xml:coverage-reports/unit.xml')
        }
        @{
            Name   = 'Cosmic Ray mutation run'
            Needs  = @('Python unit tests')
            Inputs = @('harness/skills/session_audit/*', 'tests/skills/session_audit/*', 'tests/fakes.py', 'harness/shared/mutation_run.py', 'harness/adapters/cosmic_ray_io.py', 'harness/entries/mutation_run_cli.py', 'pyproject.toml')
            Run    = @('python', '-m', 'harness.entries.mutation_run_cli')
        }
        @{
            Name   = 'Python integration tests'
            Inputs = @('*', '!tests/*')
            Run    = @('python', '-m', 'pytest', 'integration', '-v', '--basetemp=.state', '--cov=harness', '--cov-report=xml:coverage-reports/integration.xml')
        }
        @{
            Name   = 'SonarCloud analysis'
            Sonar  = 'scan'
            Inputs = @('*')
            Run    = @(
                'sonar-scanner', '-Dsonar.projectKey={sonarProject}', '-Dsonar.organization=crgolden', '-Dsonar.host.url=https://sonarcloud.io',
                '-Dsonar.sources=harness', '-Dsonar.tests=tests,integration', '-Dsonar.python.version=3.15',
                '-Dsonar.python.coverage.reportPaths=coverage-reports/unit.xml,coverage-reports/integration.xml',
                '-Dsonar.exclusions=**/__pycache__/**,**/*.pyc', '-Dsonar.qualitygate.wait=true', '-Dsonar.scanner.skipJreProvisioning=true',
                '-Dsonar.scm.use.blame.algorithm=GIT_NATIVE_BLAME', '-Dsonar.branch.name={sonarBranch}'
            )
        }
        @{ Name = 'Fail on open Sonar issues'; Sonar = 'issues'; Needs = @('SonarCloud analysis'); Inputs = @('*') }
    )
}
