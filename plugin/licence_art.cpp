// Paints extra characters' portraits and names into the licence screen's two sprite sheets,
// so the game's own menu draws them.

#include "licence_art.h"

#include <cstring>

namespace {

struct Position {
    int left, top;
};

struct DriverAreas {
    Position photo;         // on the first sheet
    Position name;          // on the second sheet
};

constexpr SIZE PhotoSize = { 66, 75 };
constexpr SIZE NameSize = { 179, 16 };

// Indexed by licence slot, in pixels of the unmodified textures
constexpr DriverAreas Areas[LicenceSlotCount] = {
    { { 132, 75 }, { 179, 463 } },   // Alberto
    { { 66, 0 }, { 179, 431 } },     // Sam
    { { 0, 0 }, { 0, 431 } },        // Wolf
    { { 66, 75 }, { 0, 463 } },      // Clarissa
    { { 132, 0 }, { 0, 447 } },      // Jennifer
    { { 0, 75 }, { 179, 447 } },     // Holly
};

constexpr DWORD FilterDefault = 0xFFFFFFFF;

using LoadSurfaceFromFileFn = HRESULT(WINAPI*)(IDirect3DSurface9*, const PALETTEENTRY*, const RECT*, const char*,
                                               const RECT*, DWORD, D3DCOLOR, void*);
using LoadSurfaceFromMemoryFn = HRESULT(WINAPI*)(IDirect3DSurface9*, const PALETTEENTRY*, const RECT*, const void*,
                                                 D3DFORMAT, UINT, const PALETTEENTRY*, const RECT*, DWORD, D3DCOLOR);
using FilterTextureFn = HRESULT(WINAPI*)(IDirect3DBaseTexture9*, const PALETTEENTRY*, UINT, DWORD);

struct D3dx {
    LoadSurfaceFromFileFn loadFromFile;
    LoadSurfaceFromMemoryFn loadFromMemory;
    FilterTextureFn filterTexture;
};

const D3dx& GameD3dx()
{
    static const D3dx d3dx = [] {
        const HMODULE library = LoadLibraryA("d3dx9_29.dll");     // the game already uses it
        return D3dx{
            reinterpret_cast<LoadSurfaceFromFileFn>(GetProcAddress(library, "D3DXLoadSurfaceFromFileA")),
            reinterpret_cast<LoadSurfaceFromMemoryFn>(GetProcAddress(library, "D3DXLoadSurfaceFromMemory")),
            reinterpret_cast<FilterTextureFn>(GetProcAddress(library, "D3DXFilterTexture")),
        };
    }();
    return d3dx;
}

// Stored on each painted texture. A texture the game has just loaded has none.
constexpr GUID PaintedLayoutId = { 0x6f1d3c52, 0x9a1e, 0x4c0b, { 0x8d, 0x41, 0x2b, 0x77, 0x90, 0x5a, 0xe3, 0x14 } };

using LayoutSummary = std::array<int, LicenceSlotCount>;

LayoutSummary Summarise(const SheetLayout& layout)
{
    LayoutSummary summary;
    for (int slot = 0; slot < LicenceSlotCount; slot++) {
        const CellArt& cell = layout[slot];
        summary[slot] = cell.kind == CellArt::Extra ? cell.character : (cell.kind == CellArt::Blank ? -2 : -1);
    }
    return summary;
}

std::vector<uint8_t> pristineSheets[LicenceSheetCount];

bool IsBlockCompressed(D3DFORMAT format)
{
    return format == D3DFMT_DXT1 || format == D3DFMT_DXT3 || format == D3DFMT_DXT5;
}

// Copies the full-size image of a texture into the pristine buffer, or back again
bool CopyPixels(IDirect3DTexture9* texture, std::vector<uint8_t>& pristine, bool restore)
{
    D3DSURFACE_DESC description;
    D3DLOCKED_RECT locked;
    if (FAILED(texture->GetLevelDesc(0, &description)) ||
        FAILED(texture->LockRect(0, &locked, nullptr, restore ? 0 : D3DLOCK_READONLY)))
        return false;

    const UINT rows = IsBlockCompressed(description.Format) ? (description.Height + 3) / 4 : description.Height;
    const size_t size = static_cast<size_t>(locked.Pitch) * rows;
    if (!restore)
        pristine.resize(size);
    if (pristine.size() == size)
        memcpy(restore ? locked.pBits : pristine.data(), restore ? pristine.data() : locked.pBits, size);
    texture->UnlockRect(0);
    return pristine.size() == size;
}

// Texture packs may replace the sheets with larger ones
RECT ScaledRect(const Position& position, const SIZE& size, int scale)
{
    return { position.left * scale, position.top * scale,
             (position.left + size.cx) * scale, (position.top + size.cy) * scale };
}

void PaintArea(IDirect3DSurface9* surface, const RECT& target, const CellArt& cell, const std::string& image,
               const std::string& gameFolder)
{
    if (cell.kind == CellArt::Blank) {
        const uint32_t transparentPixel = 0;
        const RECT onePixel = { 0, 0, 1, 1 };
        GameD3dx().loadFromMemory(surface, nullptr, &target, &transparentPixel, D3DFMT_A8R8G8B8, 4, nullptr, &onePixel,
                                  FilterDefault, 0);
    } else if (cell.kind == CellArt::Extra && !image.empty()) {
        const std::string path = gameFolder + "\\" + image;
        const HRESULT result =
            GameD3dx().loadFromFile(surface, nullptr, &target, path.c_str(), nullptr, FilterDefault, 0, nullptr);
        if (FAILED(result))
            Log("could not paint %s (error 0x%08lx)", image.c_str(), result);
    }
}

void PaintSheet(int sheet, IDirect3DTexture9* texture, const SheetLayout& layout, const std::string& gameFolder)
{
    const LayoutSummary wanted = Summarise(layout);
    LayoutSummary painted;
    DWORD paintedSize = sizeof painted;
    const bool wasPainted = SUCCEEDED(texture->GetPrivateData(PaintedLayoutId, painted.data(), &paintedSize));
    if (wasPainted && painted == wanted)
        return;
    if (!CopyPixels(texture, pristineSheets[sheet], wasPainted)) {
        Log("could not read licence sheet %d", sheet);
        return;
    }

    D3DSURFACE_DESC description;
    IDirect3DSurface9* surface = nullptr;
    if (FAILED(texture->GetLevelDesc(0, &description)) || FAILED(texture->GetSurfaceLevel(0, &surface)))
        return;
    const int scale = description.Width / LicenceSheets[sheet].size;
    const bool holdsPhotos = sheet == 0;
    for (int slot = 0; slot < LicenceSlotCount; slot++) {
        const CellArt& cell = layout[slot];
        const LicenceImages none;
        const LicenceImages& images = cell.images ? *cell.images : none;
        const RECT target = holdsPhotos ? ScaledRect(Areas[slot].photo, PhotoSize, scale)
                                        : ScaledRect(Areas[slot].name, NameSize, scale);
        PaintArea(surface, target, cell, holdsPhotos ? images.thumbnail : images.nameImage, gameFolder);
    }
    surface->Release();

    if (texture->GetLevelCount() > 1)
        GameD3dx().filterTexture(texture, nullptr, 0, FilterDefault);
    texture->SetPrivateData(PaintedLayoutId, wanted.data(), sizeof wanted, 0);
}

}

void PaintLicenceSheets(IDirect3DTexture9* const (&sheets)[LicenceSheetCount], const SheetLayout& layout,
                        const std::string& gameFolder)
{
    for (int sheet = 0; sheet < LicenceSheetCount; sheet++)
        PaintSheet(sheet, sheets[sheet], layout, gameFolder);
}
