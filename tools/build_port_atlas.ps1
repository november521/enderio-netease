param(
    [Parameter(Mandatory)][string]$Upstream,
    [Parameter(Mandatory)][string]$Resources
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$tile = 64
$baseAtlas = [Drawing.Bitmap]::new(256, 256, [Drawing.Imaging.PixelFormat]::Format32bppArgb)

# Java 1.21.1 DyeColor#getTextureDiffuseColor, as used by ConduitFacadeColor.
$dyeColors = @{
    white = 0xF9FFFE; orange = 0xF9801D; magenta = 0xC74EBD; light_blue = 0x3AB3DA
    yellow = 0xFED83D; lime = 0x80C71F; pink = 0xF38BAA; gray = 0x474F52
    light_gray = 0x9D9D97; cyan = 0x169C9C; purple = 0x8932B8; blue = 0x3C44AA
    brown = 0x835432; green = 0x5E7C16; red = 0xB02E26; black = 0x1D1D21
}

function Copy-TextureRegion {
    param([Drawing.Bitmap]$Source, [Drawing.Bitmap]$Target, [double[]]$UV,
          [int]$Left, [int]$Top, [int]$Width, [int]$Height, [int]$Tint = 0xFFFFFF)

    $red = ($Tint -shr 16) -band 255
    $green = ($Tint -shr 8) -band 255
    $blue = $Tint -band 255

    for ($v = 0; $v -lt $Height; $v++) {
        $sourceY = [int][Math]::Floor(($UV[1] + ($UV[3] - $UV[1]) * $v / $Height) * $Source.Height / 16)
        for ($u = 0; $u -lt $Width; $u++) {
            $sourceX = [int][Math]::Floor(($UV[0] + ($UV[2] - $UV[0]) * $u / $Width) * $Source.Width / 16)
            $pixel = $Source.GetPixel($sourceX, $sourceY)
            if ($pixel.A -ne 0) {
                $tinted = [Drawing.Color]::FromArgb($pixel.A,
                    [int][Math]::Floor($pixel.R * $red / 255),
                    [int][Math]::Floor($pixel.G * $green / 255),
                    [int][Math]::Floor($pixel.B * $blue / 255))
                $Target.SetPixel($Left + $u, $Top + $v, $tinted)
            }
        }
    }
}

function Copy-RotatedPatch {
    param([Drawing.Bitmap]$Patch, [Drawing.Bitmap]$Target, [int]$Turns, [int]$Left, [int]$Top, [int]$Tint = 0xFFFFFF)

    $rotated = $Patch.Clone()
    try {
        $rotated.RotateFlip([Drawing.RotateFlipType]$Turns)
        Copy-TextureRegion $rotated $Target @(0, 0, 16, 16) $Left $Top $rotated.Width $rotated.Height $Tint
    } finally {
        $rotated.Dispose()
    }
}

try {
    $arm = [Drawing.Bitmap]::new((Join-Path $Resources 'textures/blocks/conduit_bundle.png'))
    try {
        Copy-TextureRegion $arm $baseAtlas @(0, 0, 16, 16) 0 0 $tile $tile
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
            Copy-RotatedPatch $connector $baseAtlas $turns $left $top
        }
    } finally {
        $connector.Dispose()
    }
    $directory = Join-Path $Resources 'textures/entity'
    New-Item -ItemType Directory -Path $directory -Force | Out-Null
    $baseAtlas.Save((Join-Path $directory 'enderio_conduit_ports.png'), [Drawing.Imaging.ImageFormat]::Png)
} finally {
    $baseAtlas.Dispose()
}

$arrowDirectory = Join-Path $directory 'conduit_arrows'
New-Item -ItemType Directory -Path $arrowDirectory -Force | Out-Null
$glyphs = @('item_conduit_in', 'item_conduit_out', 'item_conduit_in_out_in', 'item_conduit_in_out_out')
foreach ($dye in $dyeColors.GetEnumerator()) {
    $atlas = [Drawing.Bitmap]::new(128, 128, [Drawing.Imaging.PixelFormat]::Format32bppArgb)
    try {
        for ($row = 0; $row -lt $glyphs.Length; $row++) {
            $source = [Drawing.Bitmap]::new((Join-Path $Upstream ('textures/block/' + $glyphs[$row] + '.png')))
            try {
                if ($source.Width -ne 24 -or $source.Height -ne 24) {
                    throw "Unexpected glyph size for $($glyphs[$row])."
                }
                for ($turns = 0; $turns -lt 4; $turns++) {
                    Copy-RotatedPatch $source $atlas $turns ($turns * 32) ($row * 32) $dye.Value
                }
            } finally {
                $source.Dispose()
            }
        }
        $atlas.Save((Join-Path $arrowDirectory ($dye.Key + '.png')), [Drawing.Imaging.ImageFormat]::Png)
    } finally {
        $atlas.Dispose()
    }
}

$flipbook = @(Get-Content -LiteralPath (Join-Path $Resources 'textures/flipbook_textures.json') -Raw | ConvertFrom-Json)
$frames = @($flipbook[0].frames | Sort-Object -Unique)
$stripPath = Join-Path $Resources ($flipbook[0].flipbook_texture + '.png')
$strip = [Drawing.Bitmap]::new($stripPath)
try {
    if ($strip.Width -ne $tile -or $strip.Height -ne (($frames[-1] + 1) * $tile)) {
        throw 'Unexpected conduit animation strip size.'
    }
    $armDirectory = Join-Path $directory 'conduit_arms'
    New-Item -ItemType Directory -Path $armDirectory -Force | Out-Null
    # Frame zero is already present as the terrain texture.
    foreach ($frame in $frames | Where-Object { $_ -gt 0 }) {
        $region = [Drawing.Rectangle]::new(0, ($frame * $tile), $tile, $tile)
        $bitmap = $strip.Clone($region, [Drawing.Imaging.PixelFormat]::Format32bppArgb)
        try {
            $bitmap.Save((Join-Path $armDirectory ('{0:00}.png' -f $frame)), [Drawing.Imaging.ImageFormat]::Png)
        } finally {
            $bitmap.Dispose()
        }
    }
} finally {
    $strip.Dispose()
}
