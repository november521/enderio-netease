param(
    [Parameter(Mandatory)][string]$Upstream,
    [Parameter(Mandatory)][string]$Resources
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$atlas = [Drawing.Bitmap]::new(256, 256, [Drawing.Imaging.PixelFormat]::Format32bppArgb)
$tile = 64
$pixelsPerUnit = 8

function Copy-TextureRegion {
    param([Drawing.Bitmap]$Source, [Drawing.Bitmap]$Target, [double[]]$UV,
          [int]$Left, [int]$Top, [int]$Width, [int]$Height)

    for ($v = 0; $v -lt $Height; $v++) {
        $sourceY = [int][Math]::Floor(($UV[1] + ($UV[3] - $UV[1]) * $v / $Height) * $Source.Height / 16)
        for ($u = 0; $u -lt $Width; $u++) {
            $sourceX = [int][Math]::Floor(($UV[0] + ($UV[2] - $UV[0]) * $u / $Width) * $Source.Width / 16)
            $pixel = $Source.GetPixel($sourceX, $sourceY)
            if ($pixel.A -ne 0) {
                $Target.SetPixel($Left + $u, $Top + $v, $pixel)
            }
        }
    }
}

function Copy-RotatedPatch {
    param([Drawing.Bitmap]$Patch, [int]$Turns, [int]$Left, [int]$Top)

    $rotated = $Patch.Clone()
    try {
        $rotated.RotateFlip([Drawing.RotateFlipType]$Turns)
        Copy-TextureRegion $rotated $atlas @(0, 0, 16, 16) $Left $Top $rotated.Width $rotated.Height
    } finally {
        $rotated.Dispose()
    }
}

try {
    $arm = [Drawing.Bitmap]::new((Join-Path $Resources 'textures/blocks/conduit_bundle.png'))
    try {
        Copy-TextureRegion $arm $atlas @(0, 0, 16, 16) 0 0 $tile $tile
    } finally {
        $arm.Dispose()
    }

    $connector = [Drawing.Bitmap]::new((Join-Path $Upstream 'textures/block/conduit_connector.png'))
    try {
        if ($connector.Width -ne 32 -or $connector.Height -ne 32) {
            throw 'Unexpected upstream connector texture size.'
        }
        for ($turns = 0; $turns -lt 4; $turns++) {
            $left = $tile + ($turns % 2) * $connector.Width
            $top = [int][Math]::Floor($turns / 2) * $connector.Height
            Copy-RotatedPatch $connector $turns $left $top
        }

        $bodyModel = Get-Content -Raw -LiteralPath (Join-Path $Upstream 'models/block/conduit_connection_box.json') | ConvertFrom-Json
        $body = $bodyModel.elements[0]
        $width = [int](($body.to[0] - $body.from[0]) * $pixelsPerUnit)
        $height = [int](($body.to[1] - $body.from[1]) * $pixelsPerUnit)
        $tileIndex = 2
        foreach ($mode in @('input', 'output', 'in_out')) {
            $patch = [Drawing.Bitmap]::new($width, $height, [Drawing.Imaging.PixelFormat]::Format32bppArgb)
            try {
                # All four lateral faces in these upstream models share the north face's layout.
                Copy-TextureRegion $connector $patch $body.faces.north.uv 0 0 $width $height
                $modelFile = Join-Path $Upstream ("models/block/io/{0}.json" -f $mode)
                $model = Get-Content -Raw -LiteralPath $modelFile | ConvertFrom-Json
                foreach ($element in $model.elements) {
                    $face = $element.faces.north
                    if ($null -eq $face) { continue }
                    $texture = $model.textures.($face.texture.Substring(1)).Split(':')[1]
                    $sprite = [Drawing.Bitmap]::new((Join-Path $Upstream ("textures/{0}.png" -f $texture)))
                    try {
                        $left = [int](($element.from[0] - $body.from[0]) * $pixelsPerUnit)
                        $top = [int](($body.to[1] - $element.to[1]) * $pixelsPerUnit)
                        $spriteWidth = [int](($element.to[0] - $element.from[0]) * $pixelsPerUnit)
                        $spriteHeight = [int](($element.to[1] - $element.from[1]) * $pixelsPerUnit)
                        Copy-TextureRegion $sprite $patch $face.uv $left $top $spriteWidth $spriteHeight
                    } finally {
                        $sprite.Dispose()
                    }
                }
                for ($turns = 0; $turns -lt 4; $turns++) {
                    $left = ($tileIndex % 4) * $tile
                    $top = [int][Math]::Floor($tileIndex / 4) * $tile
                    Copy-RotatedPatch $patch $turns $left $top
                    $tileIndex++
                }
            } finally {
                $patch.Dispose()
            }
        }
    } finally {
        $connector.Dispose()
    }
    $directory = Join-Path $Resources 'textures/entity'
    New-Item -ItemType Directory -Path $directory -Force | Out-Null
    $atlas.Save((Join-Path $directory 'enderio_conduit_ports.png'), [Drawing.Imaging.ImageFormat]::Png)
} finally {
    $atlas.Dispose()
}
