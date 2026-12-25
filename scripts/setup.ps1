# Windows setup. NOT TESTED on a real Windows computer yet; see KNOWN_LIMITATIONS.md.
py -3.12 (Join-Path $PSScriptRoot "setup.py") @args
exit $LASTEXITCODE
