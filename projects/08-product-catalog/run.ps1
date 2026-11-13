param([ValidateSet("test", "serve", "bench")][string]$Mode = "test")
$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
try {
    New-Item -ItemType Directory -Force build | Out-Null
    $sources = @("src/Catalog.java", "src/CatalogServer.java", "test/CatalogTest.java", "bench/CatalogBench.java")
    & javac --release 17 -encoding UTF-8 -d build @sources
    if ($LASTEXITCODE -ne 0) { throw "Compilation failed" }
    if ($Mode -eq "test") { & java -cp build CatalogTest }
    elseif ($Mode -eq "bench") {
        $cpu = (Get-CimInstance Win32_Processor | Select-Object -First 1).Name.Trim()
        & java -cp build CatalogBench $cpu results/benchmark.json
    }
    else { & java -cp build CatalogServer }
    if ($LASTEXITCODE -ne 0) { throw "Java execution failed" }
} finally { Pop-Location }