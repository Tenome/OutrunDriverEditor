// Adds pages of extra characters to the licence screen's driver picker.
//
// Pressing down on the picker's bottom row turns to the next page, up on the top row turns
// back. The plugin sits in front of the screen's two button handlers, which the game calls
// every frame, and repaints the screen's textures to match what the picker shows.

#define NOMINMAX
#include <algorithm>
#include <cstring>

#include "licence_art.h"

namespace {

constexpr uintptr_t RowsCallRva = 0xDE59F;          // call that handles buttons on the licence rows
constexpr uintptr_t PickerCallRva = 0xDE5F7;        // call that handles buttons in the driver picker
constexpr uintptr_t RowsHandlerRva = 0xDDC50;
constexpr uintptr_t PickerHandlerRva = 0xDDEF0;
constexpr uintptr_t HighlightCellRva = 0xDDA40;
constexpr uintptr_t SpriteSetTableRva = 0x556D88;

constexpr int FrontEndSpriteSet = 68;             // spr_sprani_sumo_fe_cvt
constexpr int SpriteSetStride = 0x2C;
constexpr int SpriteSetLoaded = 2;
constexpr int PickerMode = 3;

enum Button { NoButton = -1, Accept = 0, Cancel = 1, Up = 2, Left = 3, Down = 4, Right = 5 };

struct LicenceScreen {
    uint8_t unknown[0x38];
    int mode;
    int selectedRow;
    int pickerCell;         // 0 to 5, two columns by three rows
};

using ButtonHandler = void(__thiscall*)(LicenceScreen*, int button);

int page = 0;               // page 0 is the game's own six drivers

int PageCount()
{
    return 1 + (static_cast<int>(ExtraCharacters().size()) + LicenceSlotCount - 1) / LicenceSlotCount;
}

int CellsOnPage(int shownPage)
{
    if (shownPage == 0)
        return LicenceSlotCount;
    const int remaining = static_cast<int>(ExtraCharacters().size()) - (shownPage - 1) * LicenceSlotCount;
    return std::min(remaining, LicenceSlotCount);
}

int CharacterInCell(int cell)
{
    return (page - 1) * LicenceSlotCount + cell;
}

CellArt ShowCharacter(int index)
{
    return { CellArt::Extra, &ExtraCharacters()[index].images, index };
}

SheetLayout PickerPageLayout()
{
    SheetLayout layout;
    if (page > 0)
        for (int cell = 0; cell < LicenceSlotCount; cell++)
            layout[cell] = cell < CellsOnPage(page) ? ShowCharacter(CharacterInCell(cell))
                                                    : CellArt{ CellArt::Blank };
    return layout;
}

// With the picker closed only the licence card shows a driver
SheetLayout LicenceCardLayout()
{
    SheetLayout layout;
    const int picked = PickedCharacter();
    if (picked != NobodyPicked && ExtraCharacters()[picked].base->licenceSlot == ChosenLicenceSlot())
        layout[ChosenLicenceSlot()] = ShowCharacter(picked);
    return layout;
}

bool IsLicenceSheet(IDirect3DTexture9* texture, const LicenceSheet& sheet)
{
    D3DSURFACE_DESC description;
    return !IsBadReadPtr(texture, sizeof(void*)) && texture->GetType() == D3DRTYPE_TEXTURE &&
           SUCCEEDED(texture->GetLevelDesc(0, &description)) && description.Width == description.Height &&
           description.Width % sheet.size == 0;
}

bool FindLicenceSheets(IDirect3DTexture9* (&sheets)[LicenceSheetCount])
{
    const uint8_t* spriteSet = GameAddress(SpriteSetTableRva) + FrontEndSpriteSet * SpriteSetStride;
    if (*reinterpret_cast<const int*>(spriteSet) != SpriteSetLoaded)
        return false;
    const auto textures = *reinterpret_cast<IDirect3DTexture9** const*>(spriteSet + 8);
    for (int i = 0; i < LicenceSheetCount; i++) {
        const int index = LicenceSheets[i].textureIndex;
        if (IsBadReadPtr(textures + index, sizeof(void*)) || !IsLicenceSheet(textures[index], LicenceSheets[i]))
            return false;
        sheets[i] = textures[index];
    }
    return true;
}

void Paint(const SheetLayout& layout)
{
    static bool reportedMissing = false;
    IDirect3DTexture9* sheets[LicenceSheetCount];
    if (FindLicenceSheets(sheets)) {
        PaintLicenceSheets(sheets, layout, GameFolder());
    } else if (!reportedMissing) {
        Log("the licence screen's textures were not where expected");
        reportedMissing = true;
    }
}

void MoveCursor(LicenceScreen* screen, int cell)
{
    using HighlightCell = void(__thiscall*)(LicenceScreen*, int cell);
    screen->pickerCell = cell;
    reinterpret_cast<HighlightCell>(GameAddress(HighlightCellRva))(screen, cell);
}

// Starts the picker on the page and cell of the current character
void OpenPicker(LicenceScreen* screen)
{
    const int picked = PickedCharacter();
    const bool wearingExtra =
        picked != NobodyPicked && ExtraCharacters()[picked].base->licenceSlot == ChosenLicenceSlot();
    page = wearingExtra ? 1 + picked / LicenceSlotCount : 0;
    if (wearingExtra)
        MoveCursor(screen, picked % LicenceSlotCount);
    Paint(PickerPageLayout());
}

// Returns the button the game's own handler should still see
int HandlePickerButton(LicenceScreen* screen, int button)
{
    const int cell = screen->pickerCell;
    const int column = cell % 2;

    if (button == Down && cell >= 4 && page + 1 < PageCount()) {
        page++;
        MoveCursor(screen, column < CellsOnPage(page) ? column : 0);
        return NoButton;
    }
    if (button == Up && cell <= 1 && page > 0) {
        page--;
        const int bottomRow = 4 + column;
        MoveCursor(screen, std::min(bottomRow, CellsOnPage(page) - 1));
        return NoButton;
    }
    const bool movesPastLastCharacter = (button == Down && cell + 2 >= CellsOnPage(page)) ||
                                        (button == Right && column == 0 && cell + 1 >= CellsOnPage(page));
    if (movesPastLastCharacter)
        return NoButton;

    if (button == Accept) {
        if (page == 0) {
            PickCharacter(NobodyPicked);
        } else {
            PickCharacter(CharacterInCell(cell));
            // The game saves the licence slot, so it only ever sees one of its own six
            screen->pickerCell = ExtraCharacters()[PickedCharacter()].base->licenceSlot;
        }
    }
    if (button == Cancel)
        screen->pickerCell = ChosenLicenceSlot();
    return button;
}

void __fastcall OnRowButton(LicenceScreen* screen, void*, int button)
{
    Paint(LicenceCardLayout());
    reinterpret_cast<ButtonHandler>(GameAddress(RowsHandlerRva))(screen, button);
    if (screen->mode == PickerMode)
        OpenPicker(screen);
}

void __fastcall OnPickerButton(LicenceScreen* screen, void*, int button)
{
    const int remainingButton = HandlePickerButton(screen, button);
    reinterpret_cast<ButtonHandler>(GameAddress(PickerHandlerRva))(screen, remainingButton);
    Paint(screen->mode == PickerMode ? PickerPageLayout() : LicenceCardLayout());
}

bool CallTargets(uintptr_t callRva, uintptr_t targetRva)
{
    const uint8_t* call = GameAddress(callRva);
    int32_t offset;
    memcpy(&offset, call + 1, sizeof offset);
    return call[0] == 0xE8 && call + 5 + offset == GameAddress(targetRva);
}

void RedirectCall(uintptr_t callRva, const void* replacement)
{
    uint8_t* call = GameAddress(callRva);
    const int32_t offset = static_cast<int32_t>(static_cast<const uint8_t*>(replacement) - (call + 5));
    DWORD oldProtection;
    VirtualProtect(call + 1, sizeof offset, PAGE_EXECUTE_READWRITE, &oldProtection);
    memcpy(call + 1, &offset, sizeof offset);
    VirtualProtect(call + 1, sizeof offset, oldProtection, &oldProtection);
    FlushInstructionCache(GetCurrentProcess(), call, 5);
}

}

bool InstallLicenceMenu()
{
    if (!CallTargets(RowsCallRva, RowsHandlerRva) || !CallTargets(PickerCallRva, PickerHandlerRva))
        return false;
    RedirectCall(RowsCallRva, reinterpret_cast<const void*>(&OnRowButton));
    RedirectCall(PickerCallRva, reinterpret_cast<const void*>(&OnPickerButton));
    return true;
}
