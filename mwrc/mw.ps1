param([Parameter(ValueFromRemainingArguments = $true)]$Rest)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$py = Join-Path $PSScriptRoot '..\third_party\mwrc-main\.venv\Scripts\python.exe'
& $py (Join-Path $PSScriptRoot 'mw.py') @Rest
exit $LASTEXITCODE