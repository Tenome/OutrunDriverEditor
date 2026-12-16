#pragma once

#include <d3d9.h>
#include <array>

#include "extra_characters.h"

// The two textures of the front end's sprite set that hold the drivers' photos and names
struct LicenceSheet {
    int textureIndex;
    int size;           // width and height in the unmodified game; texture packs use multiples
};

constexpr int LicenceSheetCount = 2;
constexpr LicenceSheet LicenceSheets[LicenceSheetCount] = { { 63, 256 }, { 64, 512 } };

// What one driver's place on the licence sheets should show
struct CellArt {
    enum Kind { Original, Extra, Blank };
    Kind kind = Original;
    const LicenceImages* images = nullptr;     // used when kind is Extra
    int character = NobodyPicked;              // tells two Extra cells apart
};

using SheetLayout = std::array<CellArt, LicenceSlotCount>;

// Repaints the licence screen's textures to show the layout; does nothing if they already do
void PaintLicenceSheets(IDirect3DTexture9* const (&sheets)[LicenceSheetCount], const SheetLayout& layout,
                        const std::string& gameFolder);
