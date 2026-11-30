param(
    [Parameter(Mandatory)][string]$ClientJar,
    [Parameter(Mandatory)][string]$Resources
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.IO.Compression.FileSystem

function Get-SourcePixel {
    param([int]$Pixel, [int]$Size, [int]$SourceSize, [int]$Border)

    if ($Pixel -lt $Border) { return $Pixel }
    if ($Pixel -ge ($Size - $Border)) { return ($SourceSize - $Size + $Pixel) }
    return ($Border + ($Pixel - $Border) % ($SourceSize - 2 * $Border))
}

$archive = [IO.Compression.ZipFile]::OpenRead($ClientJar)
try {
    $directory = Join-Path $Resources 'textures/ui/enderio'
    foreach ($name in @('button', 'button_highlighted')) {
        $path = 'assets/minecraft/textures/gui/sprites/widget/' + $name + '.png'
        $entry = $archive.GetEntry($path)
        $metadataEntry = $archive.GetEntry($path + '.mcmeta')
        if ($null -eq $entry -or $null -eq $metadataEntry) {
            throw "The client jar is missing $path or its sprite metadata."
        }
        $reader = [IO.StreamReader]::new($metadataEntry.Open())
        try {
            $scaling = ($reader.ReadToEnd() | ConvertFrom-Json).gui.scaling
        } finally {
            $reader.Dispose()
        }
        $stream = $entry.Open()
        try {
            $source = [Drawing.Bitmap]::new($stream)
            try {
                if ($scaling.type -ne 'nine_slice' -or $source.Width -ne $scaling.width -or $source.Height -ne $scaling.height) {
                    throw "Unexpected nine-slice metadata for $path."
                }
                foreach ($size in @(9, 16, 18)) {
                    $output = [Drawing.Bitmap]::new($size, $size)
                    try {
                        for ($y = 0; $y -lt $size; $y++) {
                            $sy = Get-SourcePixel $y $size $source.Height $scaling.border
                            for ($x = 0; $x -lt $size; $x++) {
                                $sx = Get-SourcePixel $x $size $source.Width $scaling.border
                                $output.SetPixel($x, $y, $source.GetPixel($sx, $sy))
                            }
                        }
                        $output.Save((Join-Path $directory ("${name}_${size}.png")), [Drawing.Imaging.ImageFormat]::Png)
                    } finally {
                        $output.Dispose()
                    }
                }
            } finally {
                $source.Dispose()
            }
        } finally {
            $stream.Dispose()
        }
    }
} finally {
    $archive.Dispose()
}
