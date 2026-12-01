#!/usr/bin/env python3
"""Assemble curated Contra mod trees for MacPatch.

Load priority is encoded in the numeric BIG prefix: the engine inserts mod archives
ahead of the install and walks them backwards, so 00_ outranks 01_. Contra encodes the
same priority with leading '!' - more '!' sorts earlier in a Windows directory listing,
which is why a patch outranks the base it is installed over. Numbering therefore follows
the ASCII order of the ORIGINAL archive names, and an archive whose original name repeats
in a later layer replaces the earlier one, exactly as copying the patch over the install
would on Windows.

Local edits (custom splash screens, patched textures) live in assets/<mod>/ and are
applied after the archives are linked, so re-running this script never loses them.
"""

import filecmp
import hashlib
import json
import os
import re
import shutil
import struct
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "downloads", "files")
ASSETS = os.path.join(ROOT, "assets")
CATALOG = os.path.join(ROOT, "..", "general_online_zh", "public", "api", "mods.json")
SITE_ARTWORK = os.path.join(os.path.dirname(CATALOG), "mods")
ARTWORK_KINDS = ("banner", "medallion")
RELEASE_BASE = "https://github.com/Okladnoj/GeneralsOnline-MacPatch/releases/latest/download"
BASE_PROFILES = {"zh": "z_generals"}

DRY_RUN = "--dry-run" in sys.argv
EMIT_CATALOG = "--catalog" in sys.argv
TARGETS = [a for a in sys.argv[1:] if not a.startswith("-")]


class Archive:
    def __init__(self, layer_dir, original, name, rank=None):
        self.layer_dir = layer_dir
        self.original = original
        self.name = name
        self.rank = rank or original

    @property
    def source(self):
        return os.path.join(SRC, self.layer_dir, self.original)


class Tree:
    """A mod that ships loose files rather than layered archives.

    Contra packs everything into .ctr archives, so its tree is built by naming and
    ordering them. Apocalptic and Silent Death are installed on Windows by copying a
    folder over the game directory, so the folder itself is the mod: it is linked as
    it stands, minus what cannot work here (Miles Sound System, editor leftovers).

    Renames exist because the engine skips NNN_*.big under a mod - those names belong
    to the community patch overlay. A mod archive that must load gets a two digit name.
    """

    SKIP_NAMES = (".DS_Store", "Thumbs.db", "desktop.ini")

    def __init__(self, source, skip_dirs=(), skip_suffixes=(), rename=None):
        self.source = source
        self.skip_dirs = set(skip_dirs)
        self.skip_suffixes = tuple(skip_suffixes)
        self.rename = rename or {}

    def files(self):
        """Yields (absolute source, path relative to the mod root)."""
        root = os.path.join(SRC, self.source)
        for current, dirs, names in os.walk(root):
            relative_dir = os.path.relpath(current, root)
            dirs[:] = sorted(d for d in dirs if d not in self.skip_dirs)

            for name in sorted(names):
                if name in self.SKIP_NAMES or name.endswith(self.skip_suffixes):
                    continue

                relative = name if relative_dir == "." else os.path.join(relative_dir, name)
                yield os.path.join(current, name), self.rename.get(relative, relative)


class Overlay:
    """Loose files a whole Windows install lays over the archives it loads.

    WW3 ships as a complete Zero Hour folder: the mod's archives plus some 25 000 loose
    files, most of them byte for byte copies of entries those archives already hold. A
    loose file is kept only when it changes what the engine reads - it is new, or it
    differs from the archive entry that would win without it. Paths the engine never
    reads (editor molds, the author's backups) are listed in skip.
    """

    def __init__(self, source, dirs, shadowing, skip=()):
        self.source = source
        self.dirs = dirs
        self.shadowing = shadowing
        self.skip = [re.compile(pattern, re.IGNORECASE) for pattern in skip]

    def files(self):
        """Yields (absolute source, path relative to the mod root)."""
        root = os.path.join(SRC, self.source)
        winners = self.winning_entries(root)

        for directory in self.dirs:
            for current, dirs, names in os.walk(os.path.join(root, directory)):
                dirs.sort()

                for name in sorted(names):
                    path = os.path.join(current, name)
                    relative = os.path.relpath(path, root)
                    if self.is_skipped(relative) or self.is_shadowed(path, relative, winners):
                        continue

                    yield path, relative

    def winning_entries(self, root):
        winners = {}
        for archive in self.shadowing:
            archive_path = os.path.join(root, archive)
            for name, offset, size in big_entries(archive_path):
                winners.setdefault(name.lower().replace("/", "\\"), (archive_path, offset, size))

        return winners

    def is_skipped(self, relative):
        return any(pattern.fullmatch(relative) for pattern in self.skip)

    @staticmethod
    def is_shadowed(path, relative, winners):
        entry = winners.get(relative.lower().replace("/", "\\"))
        if entry is None:
            return False

        archive_path, offset, size = entry
        if size != os.path.getsize(path):
            return False

        with open(archive_path, "rb") as archive, open(path, "rb") as loose:
            archive.seek(offset)
            return archive.read(size) == loose.read()


class Localization:
    def __init__(self, source, english, dirs):
        self.source = source
        self.english = english
        self.dirs = dirs

    def files(self):
        for folder, dest in self.dirs.items():
            english_files = self.files_by_lower_name(os.path.join(SRC, self.english, folder))
            root = os.path.join(SRC, self.source, folder)

            for name in sorted(os.listdir(root)):
                path = os.path.join(root, name)
                if name in Tree.SKIP_NAMES or self.matches_english(path, english_files):
                    continue

                yield path, os.path.join(dest, name)

    @staticmethod
    def files_by_lower_name(root):
        if not os.path.isdir(root):
            return {}

        return {name.lower(): os.path.join(root, name) for name in os.listdir(root)}

    @staticmethod
    def matches_english(path, english_files):
        english = english_files.get(os.path.basename(path).lower())
        if english is None:
            return False

        return filecmp.cmp(path, english, shallow=False)


# Unofficial Control Bar Pro 2.1.1 rebuilt for Contra by Hojjat. Nine leading '!' put it
# ahead of every patch, which is what lets it replace the mod's own control bar layout.
def control_bar_pro_layer():
    return [
        Archive("ControlBarPro_Contra_v2_1_1",
                "!!!!!!!!!ControlBarPro_Contra.big", "ControlBarPro_Contra"),
    ]


CONTROL_BAR_PRO_ZH = "ControlBarProZH_v1.2_1920x1080"
CONTROL_BAR_PRO_ZH_SCHEMES = os.path.join(SRC, CONTROL_BAR_PRO_ZH, "340_ControlBarProData1080ZH.big")


def control_bar_pro_zh_layer():
    originals = [f"340_ControlBarPro{part}.big" for part in ("ZH", "1080ZH", "Data1080ZH", "Art1080ZH")]
    return [
        Archive(CONTROL_BAR_PRO_ZH, original, original[4:-4], rank="!" * 10 + original)
        for original in originals
    ]


CONTRA008_TREE = os.path.relpath(os.path.join(ROOT, "GO_Mac_Mod_Contra008"), SRC)
CONTROL_BAR_PRO_18_SCHEMES = os.path.join(SRC, CONTRA008_TREE, "00_ControlBarPro_Contra.big")


def control_bar_pro_18_buttons_layer():
    contra = control_bar_pro_layer()[0]
    return [
        Archive(CONTRA008_TREE, f"00_{contra.name}.big", contra.name, rank=contra.original),
    ]


PATCH_ASSETS = os.path.relpath(os.path.join(ROOT, "GO_Mac_Patch", "Assets"), SRC)


def control_bar_hd_layer():
    return [
        Archive(PATCH_ASSETS, f"400_ControlBarHD{part}ZH.big", f"ControlBarHD{part}ZH")
        for part in ("Base", "English")
    ]


def contra009_layers():
    final = "Contra009Final"
    p1, p2, p3 = "Contra009FinalPatch1", "Contra009FinalPatch2", "Contra009FinalPatch3"
    hf3 = "Contra009FinalPatch3Hotfix3.1"
    hf4 = "Contra009FinalPatch3Hotfix4"
    return [
        [
            Archive(final, "!Contra009Final.ctr", "Contra009Final"),
            Archive(final, "!Contra009Final_EN.ctr", "Contra009Final_EN"),
            Archive(final, "!Contra009Final_EngVO.ctr", "Contra009Final_EngVO"),
            Archive(final, "!Contra009Final_NewMusic.ctr", "Contra009Final_NewMusic"),
        ],
        [
            Archive(p1, "!!Contra009Final_Patch1.ctr", "Patch1"),
            Archive(p1, "!!Contra009Final_Patch1_EN.ctr", "Patch1_EN"),
            Archive(p1, "!!Contra009Final_Patch1_EngVO.ctr", "Patch1_EngVO"),
        ],
        [
            Archive(p2, "!!!Contra009Final_Patch2.ctr", "Patch2"),
            Archive(p2, "!!!Contra009Final_Patch2_EN.ctr", "Patch2_EN"),
            Archive(p2, "!!!Contra009Final_Patch2_EngVO.ctr", "Patch2_EngVO"),
            Archive(p2, "!!!Contra009Final_Patch2_GameData.ctr", "Patch2_GameData"),
        ],
        [
            Archive(p3, "!!!!Contra009Final_Patch3.ctr", "Patch3"),
            Archive(p3, "!!!!Contra009Final_Patch3_EN_Leikeze.ctr", "Patch3_EN_Leikeze"),
            Archive(p3, "!!!!Contra009Final_Patch3_EngVO.ctr", "Patch3_EngVO"),
            Archive(p3, "!!!!Contra009Final_Patch3_GameData.ctr", "Patch3_GameData"),
        ],
        [
            Archive(hf3, "!!!!!!!Contra009Final_Patch3_Hotfix3.ctr", "Patch3_Hotfix3"),
            Archive(hf3, "!!!!!!!Contra009Final_Patch3_Hotfix3_AI.ctr", "Patch3_Hotfix3_AI"),
            Archive(hf3, "!!!!Contra009Final_Patch3_EN_Leikeze.ctr", "Patch3_EN_Leikeze"),
        ],
        [
            Archive(hf4, "!!!!!!!!Contra009Final_Patch3_Hotfix4.ctr", "Patch3_Hotfix4"),
            Archive(hf4, "!!!!Contra009Final_Patch3_EN_Leikeze.ctr", "Patch3_EN_Leikeze"),
        ],
        control_bar_pro_layer(),
    ]


def contrax_layers():
    base, p1 = "ContraXBeta2", "ContraXBeta2Patch1"
    return [
        [
            Archive(base, "!ContraXBeta2_INI.ctr", "INI"),
            Archive(base, "!ContraXBeta2_AI.ctr", "AI"),
            Archive(base, "!ContraXBeta2_GameData.ctr", "GameData"),
            Archive(base, "!ContraXBeta2_W3D.ctr", "W3D"),
            Archive(base, "!ContraXBeta2_Audio.ctr", "Audio"),
            Archive(base, "!ContraXBeta2_Terrain.ctr", "Terrain"),
            Archive(base, "!ContraXBeta2_Window.ctr", "Window"),
            Archive(base, "!ContraXBeta2_Maps.ctr", "Maps"),
            Archive(base, "!ContraXBeta2_Textures.ctr", "Textures"),
            Archive(base, "!ContraXBeta2_MusicEnhanced.ctr", "MusicEnhanced"),
            Archive(base, "!ContraXBeta2_UnitVoicesEnglish.ctr", "UnitVoicesEnglish"),
            Archive(base, "!ContraXBeta2_HotkeysOriginal_English.ctr", "HotkeysOriginal_English"),
            Archive(base, "!!ContraXBeta2_ControlBarPro.ctr", "ControlBarPro"),
            Archive(base, "!!ContraXBeta2_CameosHD.ctr", "CameosHD"),
        ],
        [
            Archive(p1, "!!ContraXBeta2_Patch1.ctr", "Patch1"),
            Archive(p1, "!ContraXBeta2_Textures.ctr", "Textures"),
            Archive(p1, "!ContraXBeta2_HotkeysOriginal_English.ctr", "HotkeysOriginal_English"),
            Archive(p1, "!!ContraXBeta2_ControlBarPro.ctr", "ControlBarPro"),
            Archive(p1, "!!ContraXBeta2_CameosHD.ctr", "CameosHD"),
            Archive(p1, "!!ContraXBeta2_DisableFogEffects.ctr", "DisableFogEffects"),
        ],
    ]


CONTRAX_TREE = os.path.relpath(os.path.join(ROOT, "GO_Mac_Mod_ContraX"), SRC)


def contrax_brutal_layers():
    merged = {a.original: a for layer in contrax_layers() for a in layer}
    built = [f"{i:02d}_{merged[key].name}.big" for i, key in enumerate(sorted(merged))]
    return [
        [Archive(CONTRAX_TREE, name, name[3:-4]) for name in built],
        [
            Archive(".", "!!!!!ContraXBeta2Patch1BossReplacerv_2.1.13.big", "BossReplacer"),
        ],
    ]


def loose_files(source, dest, rename=None):
    root = os.path.join(SRC, source)
    if not os.path.isdir(root):
        return [(source, dest)]

    rename = rename or {}
    return [
        (os.path.join(source, relative), os.path.join(dest, rename.get(relative, relative)))
        for current, _dirs, names in sorted(os.walk(root))
        for relative in sorted(os.path.relpath(os.path.join(current, name), root) for name in names)
        if os.path.basename(relative) not in Tree.SKIP_NAMES
    ]


TEOD_MOVIES = [
    f"Comp_{general}Gen_{variant}000.bik"
    for general in ("Air", "Demol", "Infantry", "Laser", "Nuke", "Stealth", "Super", "Tank", "Thrax")
    for variant in ("", "inv_")
] + [f"{portrait}{side}.bik" for portrait in ("haf", "ruaf", "smf") for side in ("L", "R")]


SHW_MAP_PACK_RENAMES = {
    "Arctic Base [SHW]/Central Station [SHW].map": "Arctic Base [SHW]/Arctic Base [SHW].map",
    "Arctic Base [SHW]/Central Station [SHW].tga": "Arctic Base [SHW]/Arctic Base [SHW].tga",
    "Arctic Base [SHW]/Central Station [SHW].wak": "Arctic Base [SHW]/Arctic Base [SHW].wak",
    "Blood Match Stadium I [SHW]/Bloodmatch Stadium I [SHW].map": "Bloodmatch Stadium I [SHW]/Bloodmatch Stadium I [SHW].map",
    "Blood Match Stadium I [SHW]/Bloodmatch Stadium I [SHW].tga": "Bloodmatch Stadium I [SHW]/Bloodmatch Stadium I [SHW].tga",
    "Blood Match Stadium II [SHW]/Bloodmatch Stadium II [SHW].map": "Bloodmatch Stadium II [SHW]/Bloodmatch Stadium II [SHW].map",
    "Blood Match Stadium II [SHW]/Bloodmatch Stadium II [SHW].tga": "Bloodmatch Stadium II [SHW]/Bloodmatch Stadium II [SHW].tga",
    "Islands Hopping [SHW]/Islands Hopping [SHW].WAK": "Islands Hopping [SHW]/Islands Hopping [SHW].wak",
    "The Valley of Kings [SHW]/The Valley of Kings [SHW].WAK": "The Valley of Kings [SHW]/The Valley of Kings [SHW].wak",
}


def shockwave_layers():
    base, hotfix = "ShockWave_1.201", "Shw_1.201_Hotfix_v6"
    spe = "Shockwave_Sinple_Player_Experience_2.1.3"
    return [
        [
            Archive(base, "!0Shwpatch.gib", "Shwpatch"),
            Archive(base, "!Shw2DArt.gib", "2DArt"),
            Archive(base, "!ShwAudio.gib", "Audio"),
            Archive(base, "!ShwTextures.gib", "Textures"),
            Archive(base, "!ShwVoice.gib", "Voice"),
            Archive(base, "!ShwW3D.gib", "W3D"),
            Archive(base, "!Shw_Challenge.gib", "Challenge"),
            Archive(base, "!Shw_ini.gib", "INI"),
            Archive(base, "!Shw_maps.gib", "Maps"),
            Archive(base, "!Shw_scripts.gib", "Scripts"),
            Archive(base, "!Shw_wnd.gib", "Window"),
        ],
        [
            Archive(hotfix, "!!!!!0Shw12HotfixV6-Fixes.big", "HotfixV6_Fixes"),
        ],
        [
            Archive(spe, "!ShwAudio.gib", "Audio"),
            Archive(spe, "!Shw_Challenge.gib", "Challenge"),
            Archive(spe, "!Shw_ini.gib", "INI"),
        ],
        [
            Archive("ControlBarPro_SHW.1", "!!!!!ControlBarPro SHW.big", "ControlBarPro_SHW"),
        ],
    ]


SHW_BASE_MOVIES = (
    "Comp_ArmourGen_000", "Comp_ArmourGen_inv_000",
    "Comp_SalvageGen_000", "Comp_SalvageGen_inv_000",
    "Comp_Shw_LaserGen_000", "Comp_Shw_LaserGen_inv_000",
    "Comp_Shw_StealthGen_000", "Comp_Shw_StealthGen_inv_000",
    "SW_GC_Background", "Shw_Intro",
)


def shockwave_chaos_layers():
    base, hotfix, _singleplayer_experience, control_bar = shockwave_layers()
    chaos = "SHWGoodBalanceModdb"
    challenge_over_hotfix = "!" * 6 + "Shw_Challenge.gib"
    return [
        base,
        hotfix,
        [
            Archive(chaos, "!ChaosArt.big", "ChaosArt"),
            Archive(chaos, "!ChaosAudio.big", "ChaosAudio"),
            Archive(chaos, "!ShwAudio.gib", "Audio"),
            Archive(chaos, "!ShwTextures.gib", "Textures"),
            Archive(chaos, "!Shw_Challenge.gib", "Challenge", rank=challenge_over_hotfix),
            Archive(chaos, "!Shw_ini.gib", "INI"),
        ],
        control_bar,
    ]


def rotr_layers():
    base, patch = "ROTR_1.85", "ROTR_1.86"
    return [
        [
            Archive(base, "!!Rotr_Patch.gib", "Patch"),
            Archive(base, "!Rotr_2D.gib", "2D"),
            Archive(base, "!Rotr_AI.gib", "AI"),
            Archive(base, "!Rotr_Audio.gib", "Audio"),
            Archive(base, "!Rotr_Blckr.gib", "Blocker"),
            Archive(base, "!Rotr_English.gib", "English"),
            Archive(base, "!Rotr_INI.gib", "INI"),
            Archive(base, "!Rotr_Maps.gib", "Maps"),
            Archive(base, "!Rotr_Music.gib", "Music"),
            Archive(base, "!Rotr_Terrain.gib", "Terrain"),
            Archive(base, "!Rotr_Textures.gib", "Textures"),
            Archive(base, "!Rotr_Voice.gib", "Voice"),
            Archive(base, "!Rotr_W3D.gib", "W3D"),
            Archive(base, "!Rotr_Window.gib", "Window"),
        ],
        [
            Archive(patch, "!!Rotr_Patch.gib", "Patch"),
            Archive(patch, "!Rotr_AI.gib", "AI"),
            Archive(patch, "!Rotr_English.gib", "English"),
            Archive(patch, "!Rotr_INI.gib", "INI"),
        ],
        [
            Archive(".", "!!!!!ROTR_ControlBarPro.gib", "ControlBarPro_RotR"),
        ],
    ]


ROTR_TREE = os.path.relpath(os.path.join(ROOT, "GO_Mac_Mod_RotR"), SRC)
ROTR_187 = "ROTR_187_PB_2_0/extracted"
ROTR_187_UNUSED_BASE = {"!Rotr_AI.gib", "!Rotr_INI.gib", "!!!!!ROTR_ControlBarPro.gib"}
PACIFIC_ALLIANCE = "ROTREPA_Beta0.9.13_2"
PACIFIC_ALLIANCE_MUSIC = "ROTRJapanFactionsMusic"
PACIFIC_ALLIANCE_UNCACHED_MAPS = [
    f"Maps/{name}/{name}.map"
    for name in ("Burning Crusade [EPA ROTR] [BO]", "Lonely Mountain [EPA ROTR][BO]")
]


def rotr_tree_archives(skipped):
    merged = {a.original: a for layer in rotr_layers() for a in layer}
    built = {original: f"{i:02d}_{merged[original].name}.big" for i, original in enumerate(sorted(merged))}
    return [
        Archive(ROTR_TREE, built[original], merged[original].name, rank=original)
        for original in sorted(merged)
        if original not in skipped
    ]


def pacific_alliance_layers():
    return [
        rotr_tree_archives(ROTR_187_UNUSED_BASE),
        [
            Archive(ROTR_187, "!!Rotr_Intrnl_Main.gib", "Rotr187_Main"),
            Archive(ROTR_187, "!!Rotr_Intrnl_INI.gib", "Rotr187_INI"),
            Archive(ROTR_187, "!!Rotr_Intrnl_AI.gib", "Rotr187_AI"),
            Archive(ROTR_187, "!!Rotr_Intrnl_Eng.gib", "Rotr187_English"),
        ],
        [
            Archive(PACIFIC_ALLIANCE, f"!!!!!!!!!!ROTRJapan{part}.big", f"EPA_{part}")
            for part in ("2BPack1", "2BPack2", "2BPack3", "Scripts")
        ],
        [
            Archive(PACIFIC_ALLIANCE_MUSIC, "!!!!!!!!!!!!!!ROTRJapanFactionsMusic.big", "EPA_FactionsMusic"),
        ],
    ]


WW3_ARCHIVES = [f"00PMBeta{number}.big" for number in range(993, 1000)]
ZH_ARCHIVES = [
    "AudioEnglishZH.big", "AudioZH.big", "EnglishZH.big", "GensecZH.big", "INIZH.big",
    "MapsZH.big", "Music.big", "MusicZH.big", "ShadersZH.big", "SpeechEnglishZH.big",
    "SpeechZH.big", "TerrainZH.big", "TexturesZH.big", "W3DEnglishZH.big", "W3DZH.big",
    "WindowZH.big",
]


def ww3_overlay():
    return Overlay(
        "WW3_Mod",
        dirs=["Art", "Audio", "Data", "Maps", "Window"],
        shadowing=WW3_ARCHIVES + ZH_ARCHIVES,
        skip=[
            r"Data/Editor/.+",
            r"Data/Scripts/.+/.+",
            r"Data/English/(?!generals\.csf$).+",
            r"Data/Audio/Sounds/rus-.+\.wav",
            r"Maps/[^/]+\.ini",
            r".+\.(txt|lnk)",
        ],
    )


RAPTOR_WC = "Project_Raptor_War_Commanders_9.1.27_ENG_Voice/Command and Conquer Generals Zero Hour"
RAPTOR_WC_RUSSIAN = "Project Raptor 9.1.27/extracted/app/Generals ZeroHour"
RAPTOR_WC_RUSSIAN_DIRS = {
    "Data/Audio/Speech/English": "Data/Audio/Speech/Russian",
    "Data/Audio/Sounds/English": "Data/Audio/Sounds/Russian",
    "Data/English/Movies": "Data/Russian/Movies",
}


def raptor_wc_overlay():
    return Overlay(
        RAPTOR_WC,
        dirs=["Art", "Data", "Maps", "Window"],
        shadowing=["PatchZH.big"] + ZH_ARCHIVES,
        skip=[
            r"Data/Scripts/.+/.+",
            r"Data/Scripts/SkirmishScripts .+\.scb",
            r"Data/English/(?!generals\.csf$)[^/]+\.csf",
            r"(.+/)?desktop\.ini",
            r".+\.(txt|sfk|psd)",
        ],
    )


VGO = "VGO_Hydra/extracted/VGO/Mod Files"
VGO_PATCH = "VGO_Patch_2.1"


def vgo_layers():
    return [
        [Archive(VGO, f"0VGO_{part}.vgo", part) for part in ("Art", "Audio", "Code", "Maps")]
        + [Archive(VGO, "0VGO_NVA_Shell.shell", "NVAShell")],
        [Archive(VGO_PATCH, f"0VGO_99_{part}_v2-1.vgo", f"{part}21") for part in ("Art", "Code")],
    ]


RA_REDUX = "CCRARDX_1_0_5"
RA_REDUX_ADDONS = "CCRARDX_addons"
RA_REDUX_PARTS = ("AI", "Art", "Audio", "INI", "Language", "Maps", "Shaders", "Shaders2", "Terrain", "Window")


def ra_redux_layers():
    return [
        [Archive(RA_REDUX, f"00_CCRARDX{part.upper()}.big", part) for part in RA_REDUX_PARTS],
        [
            Archive(RA_REDUX_ADDONS, "!!!RARDX_ControlBarPro.gib", "ControlBarPro"),
            Archive(RA_REDUX_ADDONS, "!!!RARDX_ClassicHCSkins.gib", "ClassicHCSkins"),
        ],
    ]


SILENT_KILLER = "SilentKiller"


def silent_killer_layers():
    return [
        [Archive(SILENT_KILLER, f"ALWADI{part.upper()}.big", part) for part in ("Art", "Data")],
        control_bar_pro_zh_layer(),
    ]


# Modern Warfare's own game.dat loads every *.wav under the game folder as an archive and never
# loads a *.big: the real archives hide among the sounds, and the 0*.big files are decoys
# without a BIGF header. That game.dat skips the Zero Hour archives too, so the loose copies of
# Zero Hour and Generals files are the whole base on Windows; here the installs provide it.
MODERN_WARFARE = "Modern Warfare/cnc"
MODERN_WARFARE_PATCH = "MV06_patch7"
MODERN_WARFARE_LAN = "LAN_GAME_patch"
MODERN_WARFARE_MISSION = "MUnanhaiA"
MODERN_WARFARE_LANGUAGES = ["English", "German"]
MODERN_WARFARE_LOCALIZED_TEXTURES = [
    "Defeated.tga", "GameOver.tga", "loadpageuserinterface.tga", "Mp_Loaduserinterface.tga",
    "ReturnLoadPageuserinterface.tga", "SCGenChallengeSelect512_001.tga", "Skirmish_Loaduserinterface.tga",
    "TitleScreenuserinterface.tga", "victorious.tga",
] + [f"SAUserInterface512_{number:03d}.tga" for number in range(1, 6)] + [
    f"SCShellUserInterface512_{number:03d}.tga" for number in range(1, 7)
] + [f"scshelluserinterface512_{number:03d}.tga" for number in range(7, 11)] + [
    f"SNUserInterface512_{number:03d}.tga" for number in range(1, 5)
] + [f"SSUserInterface512_{number:03d}.tga" for number in range(1, 3)] + [
    f"SUUserInterface512_{number:03d}.tga" for number in range(1, 5)
]
ZH_BASE = "ZH_Base"
GENERALS_BASE = "Generals_Base"
GENERALS_ARCHIVES = [
    "Audio.big", "AudioEnglish.big", "English.big", "INI.big", "Music.big", "Patch.big",
    "Speech.big", "SpeechEnglish.big", "Terrain.big", "Textures.big", "W3D.big", "Window.big",
    "gensec.big", "maps.big", "shaders.big",
]


def windows_load_rank(relative):
    return relative.replace("/", "\\").lower()


def archives_disguised_as_wav(source):
    root = os.path.join(SRC, source)
    found = []
    for current, dirs, names in os.walk(root):
        dirs.sort()
        for name in names:
            path = os.path.join(current, name)
            if name.lower().endswith(".wav") and is_big_archive(path):
                found.append(os.path.relpath(path, root))

    return sorted(found, key=windows_load_rank)


def is_big_archive(path):
    with open(path, "rb") as handle:
        return handle.read(4) == b"BIGF"


def disguised_archive_name(relative):
    folder, stem = os.path.split(os.path.splitext(relative)[0])
    return f"{os.path.basename(folder)}_{stem}" if folder else stem


def modern_warfare_layers():
    return [[
        Archive(MODERN_WARFARE, relative, disguised_archive_name(relative), rank=windows_load_rank(relative))
        for relative in archives_disguised_as_wav(MODERN_WARFARE)
    ]]


def base_archives(base, names):
    mod_root = os.path.join(SRC, MODERN_WARFARE)
    return [os.path.relpath(os.path.join(SRC, base, name), mod_root) for name in names]


def modern_warfare_overlay():
    archives = archives_disguised_as_wav(MODERN_WARFARE)
    return Overlay(
        MODERN_WARFARE,
        dirs=["ART", "Data", "Shaders"],
        shadowing=archives + base_archives(ZH_BASE, ZH_ARCHIVES) + base_archives(GENERALS_BASE, GENERALS_ARCHIVES),
        skip=[re.escape(relative) for relative in archives] + [
            r"Data/(Chinese|Debug|Editor|English|INI)/.+",
            r".+\.(txt|doc|rar)",
            r"(.+/)?Thumbs\.db",
        ],
    )


def modern_warfare_localized_textures():
    textures = [(f"{MODERN_WARFARE}/ART/Textures/{name}", name) for name in MODERN_WARFARE_LOCALIZED_TEXTURES]
    textures.append(("ModernWarfare/SCSmShellUserInterface512_001.tga", "SCSmShellUserInterface512_001.tga"))
    return [
        (source, f"Data/{language}/Art/Textures/{name}")
        for language in MODERN_WARFARE_LANGUAGES
        for source, name in textures
    ]


ZHE_ARCHIVES = [
    "!ZHE8Audio_98.big", "!ZHE8Audio_99.big", "!ZHE8CameoHD_99.big", "!ZHE8INI_99.big",
    "!ZHE8IUI_97.big", "!ZHE8Language_99.big", "!ZHE8Maps_99.big", "!ZHE8Music_99.big",
    "!ZHE8Terrain_99.big", "!ZHE8UIFHD_99.big", "!ZHE8VM_99.big", "!ZHE8WTR_97.big",
    "!ZHE8Windows_99.big",
] + [f"!ZHE8W3D_{number}.big" for number in range(88, 100)] + [
    f"!ZHE9Textures_{number}.big" for number in range(89, 100)
]
ZHE_HD_TEXTURES = [f"!ZHE8TexturesBaseHD_{number}.zhe" for number in range(95, 100)] + [
    f"!ZHE8TexturesCivilianHD_{number}.zhe" for number in range(87, 100)
]


def zhe_archive(original):
    """The mod's own launcher switches an option on by renaming its .zhe archive to .big."""
    stem = os.path.splitext(original)[0]
    return Archive("ZHE_BIG100a", original, stem.lstrip("!"), rank=f"{stem}.big")


def zhe_layers():
    return [
        [zhe_archive(original) for original in ZHE_ARCHIVES + ZHE_HD_TEXTURES],
        [
            Archive(".", "!!ZHE8Patch_99.big", "ZHE8Patch_99"),
        ],
    ]


GENERALS2_ARCHIVES = ("Data", "Patch1551")
GENERALS2_CHINESE_TEXT = ("generals.csf", "Language.ini", "HeaderTemplate.ini")


def generals2_layers():
    return [
        [
            Archive("CCG2_155_CN", "!!CCG2 1.55a.big", "Art"),
            Archive("CCG2_155_CN", "!!CCG2 1.55b.big", "Data"),
            Archive("CCG2_1.55.11", "!!CCG2 1.55.1.big", "Patch1551"),
        ],
    ]


def generals2_chinese_text():
    """The Chinese build ships its strings and SimSun fonts as Data\\English; moved to
    Data\\Chinese they serve Chinese players and leave English to the English patch."""
    return [
        (archive, f"Data\\English\\{name}", f"Data\\Chinese\\{name}")
        for archive in GENERALS2_ARCHIVES
        for name in GENERALS2_CHINESE_TEXT
    ]


REVOLUTION = "Rev30"
REVOLUTION_ARCHIVES = {
    "0RTerr.big": "Terr",
    "0RTexures1.big": "Textures1",
    "0RTexures2.big": "Textures2",
    "0RTexures3.big": "Textures3",
    "0RTexures4.big": "Textures4",
    "0RW3D1.big": "W3D1",
    "0RW3D2.big": "W3D2",
    "0RW3D3.big": "W3D3",
    "0RW3D4.big": "W3D4",
}
REVOLUTION_LOOSE_DIRS = {
    "Data/AUDIO": "Data/Audio",
    "Data/Cursors": "Data/Cursors",
    "Data/English": "Data/English",
    "Data/INI": "Data/INI",
    "Data/Movies": "Data/Movies",
    "Data/Scripts": "Data/Scripts",
    "Data/WaterPlane": "Data/WaterPlane",
    "Window": "Window",
    "MAPS": "Maps",
}
REVOLUTION_SKIPPED = {
    "Data/Audio/Tracks/AlbumArtSmall.jpg",
    "Data/Audio/Tracks/Folder.jpg",
    "Data/English/ENG/generals.csf",
    "Data/English/generalsRU.csf",
    "Data/English/Art/Textures/TitleScreenuserinterfaceOLD.tga",
    "Data/English/Movies/Generals Name.txt",
    "Window/Menus/MainMenu Old.wnd",
}
REVOLUTION_CONTROL_BAR = {
    "Data/INI/ControlBarScheme.ini",
    "Window/ControlBarPopupDescription.wnd",
    "Window/GeneralsExpPoints.wnd",
}


def revolution_layers():
    return [
        [Archive(REVOLUTION, original, name) for original, name in REVOLUTION_ARCHIVES.items()],
        control_bar_pro_18_buttons_layer(),
    ]


def revolution_extras():
    """Revolution 3.0 installs as loose files next to nine art archives. Its Russian text
    sits beside the English one as generalsRU.csf; moved to Data/Russian it serves Russian
    players and leaves the mod's English to everyone else. Loose files outrank archives, so
    the mod's own control bar files stay out and Control Bar Pro takes their place.

    The mod numbers its command slots for the seven columns of Zero Hour, while Control Bar
    Pro has nine. Its ControlBar.wnd from assets/ moves slots 11-14 to the last two columns,
    as Contra numbers them, so Sell and Rally Point keep to the right edge and 15-18 fill
    the middle."""
    loose = [
        (source, relative)
        for folder, dest in REVOLUTION_LOOSE_DIRS.items()
        for source, relative in loose_files(f"{REVOLUTION}/{folder}", dest)
        if relative not in REVOLUTION_SKIPPED | REVOLUTION_CONTROL_BAR
    ]
    return [
        (f"{REVOLUTION}/Install_Final.bmp", "Install_Final.bmp"),
        (f"{REVOLUTION}/Data/English/generalsRU.csf", "Data/Russian/generals.csf"),
        ("Revolution/ControlBar.wnd", "Window/ControlBar.wnd"),
    ] + loose


ADVANCED_AI = "AdvancedAIMod v2.8/For ZH 1.04"


ZH_ESCALATED = "ZeroHourEscalated_7.1.2"
ZH_ESCALATED_ARCHIVES = ("SoundEffects",) + tuple(f"ZHE{part}" for part in (
    "America", "ArabLeague", "Armor", "Audio", "BaathIraq", "BlueDragons", "Challenge", "China",
    "CommandButton", "CommandSet", "ControlBarScheme", "Eva", "FXList", "GLA", "GeneralsStr", "Iraq",
    "Israel", "Locomotor", "MappedImagesDefault", "Mouse", "Multiplayer", "NorthKorea",
    "ObjectCreationList", "ParticleSystem", "PlayerTemplate", "Russia", "Science", "Scripts",
    "SpecialPower", "StealthGeneral", "SystemExtra", "Textures", "ToxinTruck", "Ukraine", "Upgrade",
    "Voice", "W3D", "Weapon",
))


ZH_ESCALATED_PLAYER_TEMPLATES = (f"{ZH_ESCALATED}/!!!ZHEPlayerTemplate.big", "\\Data\\INI\\PlayerTemplate.ini")
ZH_ESCALATED_FACTION_BARS = {
    "Arab": ("FactionAmericaLaserGeneral", "AmericaLaserGeneral"),
    "Israel": ("FactionAmericaSuperWeaponGeneral", "AmericaSuperWeaponGeneral"),
    "Iraq": ("FactionGLADemolitionGeneral", "GLADemolitionGeneral"),
    "RU": ("FactionChinaTankGeneral", "ChinaTankGeneral"),
    "KN": ("FactionGLAToxinGeneral", "GLAToxinGeneral"),
}
FACTION_BAR_TEXTURES = ("CommandBarPro_4096_1024", "PowersPro_2048_2048")


def zh_escalated_layers():
    return [
        [Archive(ZH_ESCALATED, f"!!!{name}.big", name) for name in ZH_ESCALATED_ARCHIVES],
        control_bar_pro_zh_layer(),
    ]


def zh_escalated_faction_bar_textures():
    return [
        (f"ZHEscalated/{faction}{texture}.tga", f"Art/Textures/{faction}{texture}.tga")
        for faction in ZH_ESCALATED_FACTION_BARS
        for texture in FACTION_BAR_TEXTURES
    ]


MODS = [
    {
        "dest": "GO_Mac_Mod_Contra007",
        "assets": "Contra007",
        "catalog": {"id": "m_contra007", "shortName": "CONTRA 007", "theme": "contra"},
        "layers": [
            [
                Archive("Contra007", "!Contra007.big", "Contra007"),
                Archive("Contra007", "!Contra007-en.big", "Contra007-en"),
                Archive("Contra007", "!Contra006Music.big", "Contra006Music"),
                Archive(".", "!Contra-007-Fix.big", "Contra-007-Fix"),
            ],
            control_bar_pro_layer(),
        ],
        "extras": [
            ("Contra007/ariag.ttf", "ariag.ttf"),
            ("Contra007/Install_Final.bmp", "Install_Final.bmp"),
            ("Contra007/00000000.016", "00000000.016"),
            ("Contra007/00000000.256", "00000000.256"),
            ("Generals Zero Hour/Data/INI/GameData.ini", "Data/INI/GameData.ini"),
            ("Generals Zero Hour/Data/Scripts/SkirmishScripts.scb", "Data/Scripts/SkirmishScripts.scb"),
            ("Maps/MapCache.ini", "Maps/MapCache.ini"),
        ],
        "overrides": [
            ("Contra007", "Data\\English\\Art\\Textures\\TitleScreenuserinterface.tga",
             "overrides/TitleScreenuserinterface.tga"),
        ],
        "config": {
            "id": "contra007",
            "displayName": "Contra 007",
            "version": "0.07.1",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Curated Contra 007 (EN) + Fix + NetFix + Fixed AI scripts + MapFix cache",
            "author": "Contra Mod Team / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 300,
        },
    },
    {
        "dest": "GO_Mac_Mod_Contra008",
        "assets": "Contra008",
        "catalog": {"id": "m_contra008", "shortName": "CONTRA 008", "theme": "contra"},
        "layers": [
            [
                Archive("Contra008FINAL", "!Contra008.ctr", "Contra008"),
                Archive("Contra008FINAL", "!Contra008EN.ctr", "Contra008EN"),
                Archive("Contra008FINAL", "!Contra008VLoc.ctr", "Contra008VLoc"),
                Archive("Contra008FINAL", "!Contra008MNew.ctr", "Contra008MNew"),
            ],
            control_bar_pro_layer(),
        ],
        "extras": [
            ("Contra008FINAL/Install_Final_Contra.bmp", "Install_Final.bmp"),
        ],
        "overrides": [],
        "config": {
            "id": "contra008",
            "displayName": "Contra 008",
            "version": "8.0.0",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Curated Contra 008 Final (EN, localized VO, new music)",
            "author": "Contra Mod Team / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 970,
        },
    },
    {
        "dest": "GO_Mac_Mod_Contra009",
        "assets": "Contra009",
        "catalog": {"id": "m_contra009", "shortName": "CONTRA 009", "theme": "contra"},
        "layers": contra009_layers(),
        "extras": [
            ("Contra009Final/Install_Final_Contra.bmp", "Install_Final.bmp"),
            ("Contra009FinalPatch1/GenArial.ttf", "GenArial.ttf"),
        ],
        "overrides": [],
        "config": {
            "id": "contra009",
            "displayName": "Contra 009",
            "version": "9.0.0-hf4",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Curated Contra 009 Final + Patch1-3 + Hotfix3 (AI) + Hotfix4 (EN Leikeze, EngVO, new music)",
            "author": "Contra Mod Team / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 1800,
        },
    },
    {
        "dest": "GO_Mac_Mod_ContraX",
        "assets": "ContraX",
        "catalog": {"id": "m_contrax", "shortName": "CONTRA X", "theme": "contra"},
        "layers": contrax_layers(),
        "extras": [
            ("ContraXBeta2/GenArial.ttf", "GenArial.ttf"),
            ("ContraXBeta2/Install_Final_Contra.bmp", "Install_Final.bmp"),
        ],
        "overrides": [],
        "config": {
            "id": "contrax",
            "displayName": "Contra X",
            "version": "x-beta2-p1",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Curated Contra X Beta 2 + Patch 1 (EN, Enhanced music, Control Bar Pro)",
            "author": "Contra Mod Team / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 3200,
        },
    },
    {
        "dest": "GO_Mac_Mod_Apocalptic",
        "assets": "Apocalptic",
        "catalog": {"id": "m_apocalptic", "shortName": "APOCALPTIC", "theme": "contra"},
        "tree": Tree(
            "Apocalptic",
            skip_dirs=["MSS"],
            skip_suffixes=[".BAK"],
            rename={
                "340_ControlBarProZH.big": "00_ControlBarProZH.big",
                "340_ControlBarPro1080ZH.big": "01_ControlBarPro1080ZH.big",
                "340_ControlBarProData1080ZH.big": "02_ControlBarProData1080ZH.big",
                "340_ControlBarProArt1080ZH.big": "03_ControlBarProArt1080ZH.big",
            },
        ),
        "layers": [],
        "extras": [],
        "overrides": [],
        "anchors": [
            "00_ControlBarProZH.big",
            "03_ControlBarProArt1080ZH.big",
            "Install_Final.bmp",
            "Data/INI/Object/SupremeCommander.ini",
            "Data/INI/GameData.ini",
            "Art/W3D/12ABLT.W3D",
            "Maps/Ancient Chinese Land/Ancient Chinese Land.map",
        ],
        "config": {
            "id": "apocalptic",
            "displayName": "Apocalptic",
            "version": "unknown",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": False,
            "maskBaseScripts": True,
            "description": "Apocalptic Mod for Zero Hour, curated for macOS",
            "author": "Aloshka Tech Track / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 620,
        },
    },
    {
        "dest": "GO_Mac_Mod_Silent_Death",
        "assets": "Silent_Death",
        "catalog": {"id": "m_silent_death", "shortName": "SILENT DEATH", "theme": "contra"},
        "tree": Tree("Silent_Death"),
        "layers": [],
        "extras": [],
        "overrides": [],
        # One anchor per release part, so a part that never arrived reads as damaged.
        "anchors": [
            "Install_Final.bmp",
            "Data/INI/object/Turkey.ini",
            "00LSF0118.big",
            "Art/Textures/sdprchcm.dds",
            "Art/W3D/sddzr.w3d",
        ],
        "parts": [
            ["config.json", "Install_Final.bmp", "LSFkrInfEngineer.dds", "Data", "Maps", "Window"],
            ["!00EgyPatch.big", "00LSF0118.big", "Art/Terrain"],
            ["Art/Textures"],
            ["Art/W3D"],
        ],
        "config": {
            "id": "silent-death",
            "displayName": "Silent Death",
            "version": "25",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": False,
            "maskBaseScripts": True,
            "description": "Silent Death v25 for Zero Hour, curated for macOS",
            "author": "Silent Death Mod Team / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 5100,
        },
    },
    {
        "dest": "GO_Mac_Mod_ShockWave",
        "assets": "ShockWave",
        "catalog": {"id": "m_shockwave", "shortName": "SHOCKWAVE", "theme": "contra"},
        "layers": shockwave_layers(),
        "extras": [
            ("ShockWave_1.201/Install_Final_shw.bmp", "Install_Final.bmp"),
            ("ShockWave_1.201/Data/Movies/Comp_ArmourGen_000.bik", "Data/Movies/Comp_ArmourGen_000.bik"),
            ("ShockWave_1.201/Data/Movies/Comp_ArmourGen_inv_000.bik", "Data/Movies/Comp_ArmourGen_inv_000.bik"),
            ("ShockWave_1.201/Data/Movies/Comp_SalvageGen_000.bik", "Data/Movies/Comp_SalvageGen_000.bik"),
            ("ShockWave_1.201/Data/Movies/Comp_SalvageGen_inv_000.bik", "Data/Movies/Comp_SalvageGen_inv_000.bik"),
            ("ShockWave_1.201/Data/Movies/Comp_Shw_LaserGen_000.bik", "Data/Movies/Comp_Shw_LaserGen_000.bik"),
            ("ShockWave_1.201/Data/Movies/Comp_Shw_LaserGen_inv_000.bik", "Data/Movies/Comp_Shw_LaserGen_inv_000.bik"),
            ("ShockWave_1.201/Data/Movies/Comp_Shw_StealthGen_000.bik", "Data/Movies/Comp_Shw_StealthGen_000.bik"),
            ("ShockWave_1.201/Data/Movies/Comp_Shw_StealthGen_inv_000.bik", "Data/Movies/Comp_Shw_StealthGen_inv_000.bik"),
            ("ShockWave_1.201/Data/Movies/SW_GC_Background.bik", "Data/Movies/SW_GC_Background.bik"),
            ("ShockWave_1.201/Data/Movies/Shw_Intro.bik", "Data/Movies/Shw_Intro.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/China01_Final_00s.bik", "Data/Movies/China01_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/China02_Final_00s.bik", "Data/Movies/China02_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/China03_Final_00s.bik", "Data/Movies/China03_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/China04_Final_00s.bik", "Data/Movies/China04_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/China05_Final_00s.bik", "Data/Movies/China05_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/China06_Final_00s.bik", "Data/Movies/China06_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/China07_Final_00s.bik", "Data/Movies/China07_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/GLA01_Final_00s.bik", "Data/Movies/GLA01_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/GLA02_Final_00s.bik", "Data/Movies/GLA02_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/GLA03_Final_00s.bik", "Data/Movies/GLA03_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/GLA04_Final_00s.bik", "Data/Movies/GLA04_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/GLA05_Final_00s.bik", "Data/Movies/GLA05_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/GLA06_Final_00s.bik", "Data/Movies/GLA06_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/GLA07_Final_00s.bik", "Data/Movies/GLA07_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/GLA08_Final_00s.bik", "Data/Movies/GLA08_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/USA01_Final_00s.bik", "Data/Movies/USA01_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/USA02_Final_00s.bik", "Data/Movies/USA02_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/USA03_Final_00s.bik", "Data/Movies/USA03_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/USA04_Final_00s.bik", "Data/Movies/USA04_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/USA06_Final_00s.bik", "Data/Movies/USA06_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/USA07_Final_00s.bik", "Data/Movies/USA07_Final_00s.bik"),
            ("Shockwave_Sinple_Player_Experience_2.1.3/Data/Movies/USA08_Final_00s.bik", "Data/Movies/USA08_Final_00s.bik"),
        ] + loose_files("ShwMapPack/extracted/Maps", "Maps", SHW_MAP_PACK_RENAMES),
        "unpacked": [
            ("Shockwave_Sinple_Player_Experience_2.1.3/!Shw_ini.gib", "Data\\INI\\InGameUI.ini", "Data/INI/InGameUI.ini"),
        ],
        "map_cache": ("Shockwave_Sinple_Player_Experience_2.1.3/!Shw_Challenge.gib", "MapCache.generated.ini"),
        "overrides": [],
        "config": {
            "id": "shockwave",
            "displayName": "ShockWave",
            "version": "1.201-hf6-spe2.1.3",
            "packageVersion": 3,
            "baseGame": "zh",
            "online": False,
            "maskBaseScripts": True,
            "description": "ShockWave 1.201 + Hotfix v6 + Singleplayer Experience 2.1.3 (full campaigns, 12 challenges) + Official Map Pack (67 maps), curated for macOS",
            "author": "SWR Productions / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 1060,
        },
    },
    {
        "dest": "GO_Mac_Mod_ShockWave_Chaos",
        "assets": "ShockWave_Chaos",
        "catalog": {"id": "m_shockwave_chaos", "shortName": "SHOCKWAVE CHAOS", "theme": "contra"},
        "layers": shockwave_chaos_layers(),
        "extras": [
            ("SHWGoodBalanceModdb/Install_Final.bmp", "Install_Final.bmp"),
        ] + [
            (f"ShockWave_1.201/Data/Movies/{movie}.bik", f"Data/Movies/{movie}.bik")
            for movie in SHW_BASE_MOVIES
        ],
        "unpacked": [
            ("SHWGoodBalanceModdb/!Shw_ini.gib", "Data\\INI\\InGameUI.ini", "Data/INI/InGameUI.ini"),
        ],
        "overrides": [],
        "config": {
            "id": "shockwave-chaos",
            "displayName": "ShockWave Chaos",
            "version": "1.201-hf6-update49",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "ShockWave Chaos Update 49 over ShockWave 1.201 + Hotfix v6 (new units, own campaigns, reworked challenges), curated for macOS",
            "author": "Splinterus (No Life Studios), SWR Productions / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 900,
        },
    },
    {
        "dest": "GO_Mac_Mod_RotR",
        "assets": "RotR",
        "catalog": {"id": "m_rotr", "shortName": "RISE OF THE REDS", "theme": "contra"},
        "layers": rotr_layers(),
        "extras": [
            ("ROTR_1.86/Install_Final_rotr.bmp", "Install_Final.bmp"),
            ("ROTR_1.85/00000000.016_", "00000000.016"),
            ("ROTR_1.85/00000000.256_", "00000000.256"),
            ("ROTR_1.85/Data/Movies/ROTR_Intro.bik", "Data/Movies/ROTR_Intro.bik"),
        ],
        "overrides": [],
        "config": {
            "id": "rotr",
            "displayName": "Rise of the Reds",
            "version": "1.86",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": False,
            "maskBaseScripts": True,
            "description": "Rise of the Reds 1.85 + Patch 1.86, curated for macOS",
            "author": "SWR Productions / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 1230,
        },
    },
    {
        "dest": "GO_Mac_Mod_Old_Boss_R3",
        "assets": "Old_Boss_R3",
        "catalog": {"id": "m_old_boss_r3", "shortName": "OLD BOSS R3", "theme": "contra"},
        "layers": [
            [
                Archive(".", "0Boss Generals.big", "BossGenerals"),
            ],
            control_bar_pro_zh_layer(),
        ],
        "extras": [
            ("Old_Boss_R3/Install_Final.bmp", "Install_Final.bmp"),
        ],
        "unpacked": [
            ("0Boss Generals.big", "Data\\INI\\InGameUI.ini", "Data/INI/InGameUI.ini"),
        ],
        "overrides": [],
        "config": {
            "id": "old-boss-r3",
            "displayName": "Old Boss R3",
            "version": "R3",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Boss Generals R3 (Boss, CTF and AoD modes) + Control Bar Pro 1.2, curated for macOS",
            "author": "MaD-X Game and Mod Design / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 425,
        },
    },
    {
        "dest": "GO_Mac_Mod_NProject",
        "assets": "NProject",
        "catalog": {"id": "m_nproject", "shortName": "NPROJECT", "theme": "contra"},
        "layers": [
            [
                Archive("n5p29-nprojectbeta-v211", "!npm_art.big", "Art"),
                Archive("n5p29-nprojectbeta-v211", "!npm_art2.big", "Art2"),
                Archive("n5p29-nprojectbeta-v211", "!npm_art3.big", "Art3"),
                Archive("n5p29-nprojectbeta-v211", "!npm_audio.big", "Audio"),
                Archive("n5p29-nprojectbeta-v211", "!npm_data.big", "Data"),
                Archive("n5p29-nprojectbeta-v211", "!npm_maps.big", "Maps"),
            ],
            control_bar_pro_zh_layer(),
        ],
        "extras": [
            ("n5p29-nprojectbeta-v211/Install_Final.bmp", "Install_Final.bmp"),
            ("n5p29-nprojectbeta-v211/00000000.016", "00000000.016"),
            ("n5p29-nprojectbeta-v211/00000000.256", "00000000.256"),
        ],
        "unpacked": [
            ("n5p29-nprojectbeta-v211/!npm_data.big", "Data\\INI\\InGameUI.ini", "Data/INI/InGameUI.ini"),
        ],
        "overrides": [],
        "config": {
            "id": "nproject",
            "displayName": "NProject",
            "version": "2.11",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "NProject 2.11 (bug fixes, rebalance, playable Boss General with AI) + Control Bar Pro 1.2, curated for macOS",
            "author": "n5p29 (Enlima29) / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 650,
        },
    },
    {
        "dest": "GO_Mac_Mod_ContraX_Brutal",
        "assets": "ContraX_Brutal",
        "catalog": {"id": "m_contrax_brutal", "shortName": "CONTRA X BRUTAL", "theme": "contra"},
        "layers": contrax_brutal_layers(),
        "extras": [
            (f"{CONTRAX_TREE}/GenArial.ttf", "GenArial.ttf"),
            (f"{CONTRAX_TREE}/Install_Final.bmp", "Install_Final.bmp"),
            ("ContraX_Brutal/!ReplacerPatch1Fix.ini", "Data/INI/Object/!ReplacerPatch1Fix.ini"),
            ("ContraX_Brutal/Generals.str", "Data/Generals.str"),
        ],
        "overrides": [],
        "parts": [
            ["config.json", "GenArial.ttf", "Install_Final.bmp", "Data",
             "00_BossReplacer.big", "01_CameosHD.big", "02_ControlBarPro.big", "04_Patch1.big",
             "13_Textures.big", "16_Window.big"],
            ["03_DisableFogEffects.big", "05_AI.big", "06_Audio.big", "07_GameData.big",
             "09_INI.big", "11_MusicEnhanced.big"],
            ["08_HotkeysOriginal_English.big", "10_Maps.big", "12_Terrain.big",
             "14_UnitVoicesEnglish.big", "15_W3D.big"],
        ],
        "config": {
            "id": "contrax-brutal",
            "displayName": "Contra X Brutal",
            "version": "x-beta2-p1-boss2.1.13-fix1",
            "packageVersion": 2,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Curated Contra X Beta 2 + Patch 1 + Boss Replacer 2.1.13 with the Patch 1 definitions it dropped restored (EN, Enhanced music, Control Bar Pro)",
            "author": "Contra Mod Team / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 2400,
        },
    },
    {
        "dest": "GO_Mac_Mod_TEOD",
        "assets": "TEOD",
        "catalog": {"id": "m_teod", "shortName": "THE END OF DAYS", "theme": "contra"},
        "layers": [
            [
                Archive("MODDB_Ver11", "!TEOD_English.big", "English"),
                Archive("MODDB_Ver11", "!TEOD_INI.big", "INI"),
                Archive("MODDB_Ver11", "!TEOD_Maps.big", "Maps"),
                Archive("MODDB_Ver11", "!TEOD_Music.big", "Music"),
                Archive("MODDB_Ver11", "!TEOD_Sounds.big", "Sounds"),
                Archive("MODDB_Ver11", "!TEOD_Speech.big", "Speech"),
                Archive("MODDB_Ver11", "!TEOD_Terrain.big", "Terrain"),
                Archive("MODDB_Ver11", "!TEOD_Textures.big", "Textures"),
                Archive("MODDB_Ver11", "!TEOD_Voices.big", "Voices"),
                Archive("MODDB_Ver11", "!TEOD_W3D.big", "W3D"),
                Archive("MODDB_Ver11", "!TEOD_Window.big", "Window"),
            ],
        ],
        "extras": [
            ("MODDB_Ver11/Install_Final.bmp", "Install_Final.bmp"),
            ("MODDB_Ver11/Data/English/generals.csf", "Data/English/generals.csf"),
            ("MODDB_Ver11/Data/Scripts/MultiplayerScripts.scb", "Data/Scripts/MultiplayerScripts.scb"),
            ("MODDB_Ver11/Data/Scripts/Scripts.ini", "Data/Scripts/Scripts.ini"),
            ("MODDB_Ver11/Data/Scripts/SkirmishScripts.scb", "Data/Scripts/SkirmishScripts.scb"),
        ] + [(f"MODDB_Ver11/Data/English/Movies/{movie}", f"Data/English/Movies/{movie}") for movie in TEOD_MOVIES],
        "overrides": [],
        "config": {
            "id": "teod",
            "displayName": "The End of Days",
            "version": "11",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "The End of Days Ver 11 (Russia faction, subfactions bought in-game), curated for macOS",
            "author": "The End of Days Team / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 1100,
        },
    },
    {
        "dest": "GO_Mac_Mod_OFS",
        "assets": "OFS",
        "catalog": {"id": "m_ofs", "shortName": "OPERATION FIRESTORM", "theme": "contra"},
        "layers": [
            [
                Archive("OFS_Beta02_EasyInstall", "!OFS_Art.big", "Art"),
                Archive("OFS_Beta02_EasyInstall", "!OFS_Audio.big", "Audio"),
                Archive("OFS_Beta02_EasyInstall", "!OFS_English.big", "English"),
                Archive("OFS_Beta02_EasyInstall", "!OFS_INI.big", "INI"),
                Archive("OFS_Beta02_EasyInstall", "!OFS_WindowWide.big", "WindowWide"),
            ],
            [
                Archive("OFS_Beta02_Patch01/OFS_Patch_0.2.1_ENGLISH", "!!OFS_PATCH.big", "Patch"),
            ],
            control_bar_pro_18_buttons_layer(),
            control_bar_hd_layer(),
        ],
        "extras": [
            ("OFS_Beta02_EasyInstall/Install_Final.bmp", "Install_Final.bmp"),
            ("OFS_Beta02_EasyInstall/Data/Scripts/MultiplayerScripts.scb", "Data/Scripts/MultiplayerScripts.scb"),
            ("OFS_Beta02_EasyInstall/Data/Scripts/Scripts.ini", "Data/Scripts/Scripts.ini"),
            ("OFS_Beta02_EasyInstall/Data/Scripts/SkirmishScripts.scb", "Data/Scripts/SkirmishScripts.scb"),
            ("OFS/AmericaTechGeneral.ini", "Data/INI/ControlBarScheme/AmericaTechGeneral.ini"),
            ("OFS/MainMenu.wnd", "Window/Menus/MainMenu.wnd"),
            ("OFS/QuitMenu.wnd", "Window/Menus/QuitMenu.wnd"),
            ("OFS/QuitNoSave.wnd", "Window/Menus/QuitNoSave.wnd"),
            ("OFS/QuitWindowPro_1024_1024.tga", "Art/Textures/QuitWindowPro_1024_1024.tga"),
        ] + loose_files("OFS_Beta02_Mappack/OFS_Maps", "Maps"),
        "map_cache": ("Generals Zero Hour/MapsZH.big", "MapCache.generated.ini"),
        "overrides": [],
        "config": {
            "id": "ofs",
            "displayName": "Operation Firestorm",
            "version": "0.2.1",
            "packageVersion": 4,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Operation: Firestorm Beta 02 + Patch 0.2.1 (EN) + map pack + Control Bar Pro 2.1.1 (18 buttons) + Control Bar HD, curated for macOS",
            "author": "Operation: Firestorm Team / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 400,
        },
    },
    {
        "dest": "GO_Mac_Mod_Blitz2",
        "assets": "Blitz2",
        "catalog": {"id": "m_blitz2", "shortName": "BLITZKRIEG II", "theme": "contra"},
        "layers": [
            [
                Archive("BlitzR3", "BlitzArt.Blitz", "Art"),
                Archive("BlitzR3", "BlitzAudio.Blitz", "Audio"),
                Archive("BlitzR3", "BlitzEnglish.blitz", "English"),
                Archive("BlitzR3", "BlitzGerman.blitz", "German"),
                Archive("BlitzR3", "BlitzINI.blitz", "INI"),
                Archive("BlitzR3", "BlitzMaps.blitz", "Maps"),
                Archive("BlitzR3", "BlitzMissions.Blitz", "Missions"),
                Archive("BlitzR3", "BlitzTerrain.Blitz", "Terrain"),
                Archive("BlitzR3", "BlitzWindow.Blitz", "Window"),
            ],
            [
                Archive("BlitzR3_301", "BlitzArt.Blitz", "Art"),
                Archive("BlitzR3_301", "BlitzEnglish.blitz", "English"),
                Archive("BlitzR3_301", "BlitzGerman.blitz", "German"),
                Archive("BlitzR3_301", "BlitzINI.blitz", "INI"),
                Archive("BlitzR3_301", "BlitzMaps.blitz", "Maps"),
            ],
        ],
        "extras": [
            ("BlitzR3/Install_Final.bmp", "Install_Final.bmp"),
        ] + loose_files("BlitzR3/Data/Movies", "Data/Movies"),
        "overrides": [],
        "config": {
            "id": "blitz2",
            "displayName": "Blitzkrieg II: The Finest Hour",
            "version": "3.01",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Blitzkrieg II: The Finest Hour R3 + official Patch 3.01 (EN, DE), curated for macOS",
            "author": "Derelict Studios / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 1100,
        },
    },
    {
        "dest": "GO_Mac_Mod_WW3",
        "assets": "WW3",
        "catalog": {"id": "m_ww3", "shortName": "WORLD WAR 3", "theme": "contra"},
        "layers": [
            [Archive("WW3_Mod", original, original[2:-4]) for original in WW3_ARCHIVES],
            control_bar_pro_zh_layer(),
        ],
        "overlay": ww3_overlay(),
        "extras": [
            ("WW3_Mod/Install_Final.bmp", "Install_Final.bmp"),
        ],
        "scheme_aliases": {
            "America8x6": ["Germany", "Japan", "SouthKorea", "Israel", "UK", "France"],
            "China8x6": ["Russia", "NorthKorea", "India"],
            "GLA8x6": ["Iraq", "Pakistan"],
        },
        "overrides": [],
        "parts": [
            ["config.json", "Install_Final.bmp", "00_ControlBarPro1080ZH.big",
             "01_ControlBarProArt1080ZH.big", "02_ControlBarProData1080ZH.big",
             "03_ControlBarProZH.big", "04_PMBeta993.big"],
            ["06_PMBeta995.big", "07_PMBeta996.big", "08_PMBeta997.big", "09_PMBeta998.big",
             "10_PMBeta999.big"],
            ["05_PMBeta994.big", "Art", "Data", "Maps", "Window"],
        ],
        "config": {
            "id": "ww3",
            "displayName": "World War 3 (Peace Mission Mod)",
            "version": "2024.05",
            "packageVersion": 2,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "World War 3, a sub-mod of Peace Mission: 14 modern factions + Control Bar Pro 1.2, curated for macOS",
            "author": "nappyhairdo; Peace Mission by Lee Shin Fox / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 4600,
        },
    },
    {
        "dest": "GO_Mac_Mod_ZHE",
        "assets": "ZHE",
        "catalog": {"id": "m_zhe", "shortName": "ZERO HOUR ENHANCED", "theme": "contra"},
        "layers": zhe_layers(),
        "extras": [
            ("ZHE_BIG100a/Install_Final.bmp", "Install_Final.bmp"),
            ("ZHE_BIG100a/Karisma.ttf", "Karisma.ttf"),
            ("ZHE_BIG100a/Data/Movies/Intro.bik", "Data/Movies/Intro.bik"),
            ("ZHE/BurstBulletTracerHeroic.ini", "Data/INI/Object/0Generic/BurstBulletTracerHeroic.ini"),
        ] + loose_files("ZHE_BIG100a/Data/Scripts", "Data/Scripts"),
        "overrides": [],
        "parts": [
            ["config.json", "Install_Final.bmp", "Karisma.ttf", "Data",
             "00_ZHE8Patch_99.big", "02_ZHE8Audio_99.big", "03_ZHE8CameoHD_99.big",
             "04_ZHE8INI_99.big", "05_ZHE8IUI_97.big", "06_ZHE8Language_99.big",
             "07_ZHE8Maps_99.big", "09_ZHE8Terrain_99.big"]
            + [f"{index}_ZHE8TexturesBaseHD_{number}.big" for index, number in zip(range(10, 15), range(95, 100))]
            + ["28_ZHE8UIFHD_99.big", "29_ZHE8VM_99.big"]
            + [f"{index}_ZHE8W3D_{number}.big" for index, number in zip(range(30, 42), range(88, 100))]
            + ["42_ZHE8WTR_97.big", "43_ZHE8Windows_99.big"]
            + [f"{index}_ZHE9Textures_{number}.big" for index, number in zip(range(44, 55), range(89, 100))],
            ["08_ZHE8Music_99.big"]
            + [f"{index}_ZHE8TexturesCivilianHD_{number}.big" for index, number in zip(range(15, 22), range(87, 94))],
            ["01_ZHE8Audio_98.big"]
            + [f"{index}_ZHE8TexturesCivilianHD_{number}.big" for index, number in zip(range(22, 28), range(94, 100))],
        ],
        "config": {
            "id": "zhe",
            "displayName": "Zero Hour Enhanced",
            "version": "1.0.0a-2024.03.28",
            "packageVersion": 2,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Zero Hour Enhanced 1.0.0a + patch of 28.03.2024 (EN, HD textures, Restrained AI), curated for macOS",
            "author": "VectorIV / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 5520,
        },
    },
    {
        "dest": "GO_Mac_Mod_Continue",
        "assets": "Continue",
        "catalog": {"id": "m_continue", "shortName": "CONTINUE", "theme": "contra"},
        "layers": [
            [
                Archive("352continue", "!Continue35Art.big", "Art"),
                Archive("352continue", "!Continue35INI.big", "INI"),
                Archive("352continue", "!Continue35Map.big", "Map"),
                Archive("352continue", "!Continue35Sound.big", "Sound"),
                Archive("352continue", "!Continue35Terrain.big", "Terrain"),
                Archive("352continue", "!Continue35windows.big", "Windows"),
                Archive("352continue", "!0351Continueupdata.big", "Update351"),
                Archive("352continue", "!!0352Continueupdata.big", "Update352"),
            ],
            control_bar_pro_18_buttons_layer(),
        ],
        "extras": [
            ("352continue/Install_Final.bmp", "Install_Final.bmp"),
            ("352continue/Data/generals.str", "Data/generals.str"),
            ("Continue/QuitMenu.wnd", "Window/Menus/QuitMenu.wnd"),
            ("Continue/QuitNoSave.wnd", "Window/Menus/QuitNoSave.wnd"),
            ("Continue/QuitWindowPro_1024_1024.tga", "Art/Textures/QuitWindowPro_1024_1024.tga"),
            ("Continue/ConSmShellUserInterface512_001.tga", "Art/Textures/ConSmShellUserInterface512_001.tga"),
        ] + loose_files("352continue/Data/Scripts", "Data/Scripts")
          + loose_files("352continue/Data/Movies", "Data/Movies"),
        "overrides": [],
        "config": {
            "id": "continue",
            "displayName": "Continue",
            "version": "3.52",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Continue 3.52 (Russian faction, naval mode) + Control Bar Pro 2.1.1 (18 buttons), curated for macOS",
            "author": "Generals Continue Production team / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 1740,
        },
    },
    {
        "dest": "GO_Mac_Mod_Generals2",
        "assets": "Generals2",
        "catalog": {"id": "m_generals2", "shortName": "C&C GEN 2", "theme": "contra"},
        "layers": generals2_layers(),
        "extras": [
            ("CCG2_155_CN/Install_Final.bmp", "Install_Final.bmp"),
        ],
        "relocated_entries": generals2_chinese_text(),
        "english_strings": (
            "Generals_2_English_patch_v1.551/Data/English/generals.csf",
            "Generals2_MOD_beta_v1.5EN/Data/English/generals.csf",
        ),
        "overrides": [],
        "config": {
            "id": "generals2",
            "displayName": "C&C Gen 2",
            "version": "1.551",
            "packageVersion": 2,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": False,
            "description": "Command & Conquer: Generals 2 beta 1.551 with the English patch, curated for macOS",
            "author": "\"Command & Conquer: Generals 2\" MOD team; English patch by superfeatheryoshi / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 1210,
        },
    },
    {
        "dest": "GO_Mac_Mod_Reborn",
        "assets": "Reborn",
        "catalog": {"id": "m_reborn", "shortName": "ZH REBORN", "theme": "contra"},
        "layers": [
            [
                Archive("RebornV5.05_English_Bigificated", "!Reborn505_Art.big", "Art"),
                Archive("RebornV5.05_English_Bigificated", "!Reborn505_Audio.big", "Audio"),
                Archive("RebornV5.05_English_Bigificated", "!Reborn505_English.big", "English"),
                Archive("RebornV5.05_English_Bigificated", "!Reborn505_INI.big", "INI"),
                Archive("RebornV5.05_English_Bigificated", "!Reborn505_Maps.big", "Maps"),
                Archive("RebornV5.05_English_Bigificated", "!Reborn505_Scripts.big", "Scripts"),
                Archive("RebornV5.05_English_Bigificated", "!Reborn505_Window.big", "Window"),
            ],
            control_bar_pro_18_buttons_layer(),
        ],
        "extras": [
            ("RebornV5.05_English_Bigificated/Install_Final.bmp", "Install_Final.bmp"),
            ("RebornV5.05_English_Bigificated/GENARIAL.ttf", "GENARIAL.ttf"),
            ("Reborn/QuitMenu.wnd", "Window/Menus/QuitMenu.wnd"),
            ("Reborn/QuitNoSave.wnd", "Window/Menus/QuitNoSave.wnd"),
            ("Reborn/QuitWindowPro_1024_1024.tga", "Art/Textures/QuitWindowPro_1024_1024.tga"),
            ("Reborn/283.tga", "Art/Textures/283.tga"),
        ],
        "overrides": [],
        "config": {
            "id": "reborn",
            "displayName": "Zero Hour Reborn",
            "version": "5.05-en1.05",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Zero Hour Reborn 5.05 \"The Last Stand\" with the English patch 1.05 + Control Bar Pro 2.1.1 (18 buttons), curated for macOS",
            "author": "Nuker; v5.05 by TipaIvan and generals-zh.ru; English patch by Itbankrock and DenGresh / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 830,
        },
    },
    {
        "dest": "GO_Mac_Mod_ZHRetarded",
        "assets": "ZHRetarded",
        "catalog": {"id": "m_zhr", "shortName": "ZH RETARDED", "theme": "contra"},
        "layers": [
            [
                Archive("Zero+Hour+Retarded+4", "0000Retarded4.big", "Retarded4"),
                Archive("Zero+Hour+Retarded+4", "00000RetardedLAG.big", "RetardedLAG"),
            ],
            control_bar_pro_zh_layer(),
        ],
        "extras": [
            ("ZHRetarded/Install_Final.bmp", "Install_Final.bmp"),
            ("ZHRetarded/QuitMenu.wnd", "Window/Menus/QuitMenu.wnd"),
            ("ZHRetarded/QuitNoSave.wnd", "Window/Menus/QuitNoSave.wnd"),
            ("ZHRetarded/QuitWindowPro_1024_2048.dds", "Art/Textures/QuitWindowPro_1024_2048.dds"),
        ],
        "overrides": [],
        "config": {
            "id": "zhr",
            "displayName": "Zero Hour Retarded",
            "version": "4.0-lag",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Zero Hour Retarded V4 with the Retarded Lag Patch + Control Bar Pro 1.2, curated for macOS",
            "author": "TheGunrun / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 135,
        },
    },
    {
        "dest": "GO_Mac_Mod_Revolution",
        "assets": "Revolution",
        "catalog": {"id": "m_revolution", "shortName": "REVOLUTION", "theme": "contra"},
        "layers": revolution_layers(),
        "extras": revolution_extras(),
        "scheme_aliases": {
            "America8x6": ["EEAUkraine", "Japan"],
            "China8x6": ["Eurasian_Russia"],
        },
        "scheme_source": CONTROL_BAR_PRO_18_SCHEMES,
        "overrides": [],
        "anchors": [
            "00_ControlBarPro_Contra.big",
            "01_Terr.big",
            "09_W3D4.big",
            "Install_Final.bmp",
            "Data/INI/GameData.ini",
            "Data/Russian/generals.csf",
            "Maps/MapCache.ini",
        ],
        "config": {
            "id": "revolution",
            "displayName": "Revolution Project",
            "version": "3.0",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Revolution Project 3.0 with English and Russian text + Control Bar Pro 2.1.1 (18 buttons), curated for macOS",
            "author": "Virtual Svit / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 4110,
        },
    },
    {
        "dest": "GO_Mac_Mod_DestructiveForces",
        "assets": "DestructiveForces",
        "catalog": {"id": "m_destructive_forces", "shortName": "DESTRUCTIVE FORCES", "theme": "contra"},
        "layers": [
            [
                Archive("Destructive Forces V1.4", "Destructive_ForcesV1.4.big", "DestructiveForces"),
            ],
            control_bar_pro_zh_layer(),
        ],
        "extras": [
            ("Destructive Forces V1.4/Install_Final.bmp", "Install_Final.bmp"),
        ],
        # The mod archive ships its own ControlBarScheme.ini and InGameUI.ini and outranks
        # Control Bar Pro; loose copies of the Control Bar Pro files outrank every archive.
        "unpacked": [
            (f"{CONTROL_BAR_PRO_ZH}/340_ControlBarProData1080ZH.big", "Data\\INI\\ControlBarScheme.ini", "Data/INI/ControlBarScheme.ini"),
            (f"{CONTROL_BAR_PRO_ZH}/340_ControlBarProData1080ZH.big", "Data\\INI\\InGameUI.ini", "Data/INI/InGameUI.ini"),
        ],
        "scheme_aliases": {
            "America8x6": ["USAGLAGeneral", "MOAC"],
        },
        "overrides": [],
        "config": {
            "id": "destructive-forces",
            "displayName": "Destructive Forces",
            "version": "1.4",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Destructive Forces 1.4 (naval warfare, 14 new generals, AI for every side) + Control Bar Pro 1.2, curated for macOS",
            "author": "XitArS / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 200,
        },
    },
    {
        "dest": "GO_Mac_Mod_RaptorWC",
        "assets": "RaptorWC",
        "catalog": {"id": "m_raptor_wc", "shortName": "WAR COMMANDERS", "theme": "contra"},
        "layers": [
            [Archive(RAPTOR_WC, "PatchZH.big", "RaptorPatch")],
        ],
        "overlay": raptor_wc_overlay(),
        "localizations": [Localization(RAPTOR_WC_RUSSIAN, RAPTOR_WC, RAPTOR_WC_RUSSIAN_DIRS)],
        "extras": [
            (f"{RAPTOR_WC}/Install_Final.bmp", "Install_Final.bmp"),
            (f"{RAPTOR_WC}/Data/INI/ChallengeMode.ini", "Data/INI/ChallengeMode.ini"),
            (f"{RAPTOR_WC_RUSSIAN}/Data/English/generals.csf", "Data/Russian/generals.csf"),
        ],
        "overrides": [],
        "anchors": [
            "00_RaptorPatch.big",
            "Install_Final.bmp",
            "Data/INI/ChallengeMode.ini",
            "Data/Russian/generals.csf",
            "Maps/MapCache.ini",
            "Art/Textures/TDControlBar512.dds",
            "Data/Audio/Speech/Russian/A_927_100.wav",
        ],
        "parts": [
            ["config.json", "Install_Final.bmp", "00_RaptorPatch.big",
             "Data/Cursors", "Data/Dazzle.INI", "Data/Debug", "Data/Editor", "Data/English", "Data/INI",
             "Data/Metals.INI", "Data/Mouse.ini", "Data/Movies", "Data/Russian", "Data/Scripts",
             "Data/WaterPlane", "Maps", "Window"],
            ["Art"],
            ["Data/Audio"],
        ],
        "config": {
            "id": "raptor-wc",
            "displayName": "Project Raptor: War Commanders",
            "version": "9.1.27",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Generals Project Raptor: War Commanders 9.1.27 (General BOSS and Militia factions, long new campaigns) with English and Russian text and voices, curated for macOS",
            "author": "generalszhprojectrap: Vanguard, TipaIvan, DetroyT, GenJohnson, MODoGEN, 927AVIApolk / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 3660,
        },
    },
    {
        "dest": "GO_Mac_Mod_VGO",
        "assets": "VGO",
        "catalog": {"id": "m_vgo", "shortName": "GLORY OBSCURED", "theme": "contra"},
        "layers": vgo_layers(),
        "extras": [
            (f"{VGO}/Install_Final.bmp", "Install_Final.bmp"),
            (f"{VGO}/Batik.ttf", "Batik.ttf"),
            (f"{VGO}/intro_movie.bik", "Data/Movies/intro_movie.bik"),
            (f"{VGO}/SkirmishScripts.scb", "Data/Scripts/SkirmishScripts.scb"),
            (f"{VGO}/MultiplayerScripts.scb", "Data/Scripts/MultiplayerScripts.scb"),
            ("VGO/MainMenu.wnd", "Window/Menus/MainMenu.wnd"),
        ] + loose_files("VGO_Elandslaagte", "Maps/Elandslaagte"),
        "map_cache": (f"{VGO}/0VGO_Maps.vgo", "MapCache.generated.ini"),
        "overrides": [],
        "config": {
            "id": "vgo",
            "displayName": "Vietnam: Glory Obscured",
            "version": "2.1",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Vietnam | Glory Obscured 2.1 \"Hydra\" (USA and North Vietnamese Army, jungle warfare, village occupation), curated for macOS",
            "author": "VGO Mod Dev Team / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 880,
        },
    },
    {
        "dest": "GO_Mac_Mod_RedAlertRedux",
        "assets": "RedAlertRedux",
        "catalog": {"id": "m_red_alert_redux", "shortName": "RED ALERT REDUX", "theme": "contra"},
        "layers": ra_redux_layers(),
        "extras": [
            (f"{RA_REDUX}/Install_Final.bmp", "Install_Final.bmp"),
            (f"{RA_REDUX}/RussellSquare.ttf", "RussellSquare.ttf"),
        ] + loose_files(f"{RA_REDUX}/Data/Movies", "Data/Movies") + loose_files(f"{RA_REDUX}/Data/Cursors", "Data/Cursors"),
        "overrides": [],
        "config": {
            "id": "red-alert-redux",
            "displayName": "C&C Red Alert Redux",
            "version": "1.0.5",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "C&C Red Alert Redux 1.0.5 (Allies and Soviets of the original Red Alert: Tesla Coils, Chronoshift, naval warfare) with the Redux Control Bar Pro and Classic house color skins, curated for macOS",
            "author": "C&C Redux Development Team (sgtmyers88) / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 1470,
        },
    },
    {
        "dest": "GO_Mac_Mod_SilentKiller",
        "assets": "SilentKiller",
        "catalog": {"id": "m_silent_killer", "shortName": "SILENT KILLER", "theme": "contra"},
        "layers": silent_killer_layers(),
        "extras": [
            ("SilentKiller/Install_Final.bmp", "Install_Final.bmp"),
            ("SilentKiller/HelicopterGeneral.ini", "Data/INI/Object/HelicopterGeneral.ini"),
            ("SilentKiller/generals.csf", "Data/English/generals.csf"),
            ("SilentKiller/SCSmShellUserInterface512_001.tga", "Data/English/Art/Textures/SCSmShellUserInterface512_001.tga"),
            ("SilentKiller/QuitMenu.wnd", "Window/Menus/QuitMenu.wnd"),
            ("SilentKiller/QuitNoSave.wnd", "Window/Menus/QuitNoSave.wnd"),
            ("SilentKiller/QuitWindowPro_1024_2048.dds", "Art/Textures/QuitWindowPro_1024_2048.dds"),
        ],
        # The mod archive repeats the stock ZH copies of these files and outranks Control Bar Pro.
        "unpacked": [
            (f"{CONTROL_BAR_PRO_ZH}/340_ControlBarProData1080ZH.big", "Data\\INI\\ControlBarScheme.ini", "Data/INI/ControlBarScheme.ini"),
            (f"{CONTROL_BAR_PRO_ZH}/340_ControlBarProData1080ZH.big", "Data\\INI\\InGameUI.ini", "Data/INI/InGameUI.ini"),
            (f"{CONTROL_BAR_PRO_ZH}/340_ControlBarPro1080ZH.big", "Data\\English\\HeaderTemplate.ini", "Data/English/HeaderTemplate.ini"),
            (f"{CONTROL_BAR_PRO_ZH}/340_ControlBarPro1080ZH.big", "Data\\English\\Language.ini", "Data/English/Language.ini"),
        ],
        "scheme_aliases": {
            "America8x6": ["AmericaAssaultGeneral", "AmericaHelicopterGeneral", "AmericaCommanderInChief"],
            "China8x6": ["ChinaEMPNapalmGeneral", "ChinaArtilleryGeneral"],
            "GLA8x6": ["GLADictatorSaddam", "GLATerrorLeader", "GLAHijackGeneral"],
        },
        "overrides": [],
        "config": {
            "id": "silent-killer",
            "displayName": "Silent Killer",
            "version": "0.5-beta",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Silent Killer 0.5 Beta (nine more generals on top of the Zero Hour roster, NewStar Studio units with HD Projects effects) + Control Bar Pro 1.2, curated for macOS",
            "author": "Dr.Vector (NewStar Studio) / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 1089,
        },
    },
    {
        "dest": "GO_Mac_Mod_ModernWarfare",
        "assets": "ModernWarfare",
        "catalog": {"id": "m_modern_warfare", "shortName": "MODERN WARFARE", "theme": "contra"},
        "layers": modern_warfare_layers(),
        "overlay": modern_warfare_overlay(),
        "extras": [
            (f"{MODERN_WARFARE}/Install_Final.bmp", "Install_Final.bmp"),
            (f"{MODERN_WARFARE}/Data/INI/Game2set.INi", "Data/INI/GameData.ini"),
            (f"{MODERN_WARFARE}/ART/Textures/qsnskyaaa1.dds", "ART/Textures/tscloudmed.dds"),
            (f"{MODERN_WARFARE}/ART/Textures/qsnskyaaa2.dds", "ART/Textures/tsnoiseurb.dds"),
            (f"{MODERN_WARFARE_PATCH}/ART/w3d/UShkmjhull.W3D", "ART/w3d/UShkmjhull.W3D"),
            (f"{MODERN_WARFARE_PATCH}/Data/English/generals.csf", "Data/English/generals.csf"),
            (f"{MODERN_WARFARE_PATCH}/Data/English/generals.csf", "Data/German/generals.csf"),
        ] + loose_files(f"{MODERN_WARFARE_PATCH}/Data/INi", "Data/INI")
          + loose_files(f"{MODERN_WARFARE_PATCH}/maps", "Maps")
          + loose_files(f"{MODERN_WARFARE_LAN}/Data/Scripts", "Data/Scripts")
          + loose_files(f"{MODERN_WARFARE_LAN}/maps", "Maps")
          + loose_files(MODERN_WARFARE_MISSION, f"Maps/{MODERN_WARFARE_MISSION}",
                        rename={f"{MODERN_WARFARE_MISSION}.WAK": f"{MODERN_WARFARE_MISSION}.wak"})
          + modern_warfare_localized_textures(),
        "map_cache": (f"{MODERN_WARFARE}/Data/Audio/Sounds/Chinese/mdanps.wav", "MapCache.generated.ini"),
        "overrides": [],
        "anchors": [
            "00_cncmusic.big",
            "82_Speech_qsjruip.big",
            "Install_Final.bmp",
            "Data/INI/GameData.ini",
            "Data/German/generals.csf",
            "ART/Textures/tscloudmed.dds",
            "Data/Movies/sizzle_review.bik",
            "Maps/MUnanhaiA/MUnanhaiA.map",
        ],
        "config": {
            "id": "modern-warfare",
            "displayName": "Modern Warfare",
            "version": "0.6-beta",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Modern Warfare 0.6 beta + patch7 and the LAN patch (China, USA, GLA and an unfinished Japan; carriers, destroyers and submarines at sea), curated for macOS",
            "author": "QSN / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 2133,
        },
    },
    {
        "dest": "GO_Mac_Mod_AdvancedAI",
        "assets": "AdvancedAI",
        "catalog": {"id": "m_advanced_ai", "shortName": "ADVANCED AI", "theme": "contra"},
        "layers": [
            control_bar_pro_zh_layer(),
        ],
        "extras": [
            ("AdvancedAI/Install_Final.bmp", "Install_Final.bmp"),
            (f"{ADVANCED_AI}/SkirmishScripts.scb", "Data/Scripts/SkirmishScripts.scb"),
        ] + loose_files(f"{ADVANCED_AI}/INI", "Data/INI"),
        "overrides": [],
        "config": {
            "id": "advanced-ai",
            "displayName": "Advanced AI",
            "version": "2.8",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": False,
            "description": "Advanced AI mod 0.98 improved by AEI v2.8 (a far tougher skirmish AI for every Zero Hour general on the 1.04 rules) + Control Bar Pro 1.2, curated for macOS",
            "author": "AEI, on AdvancedAIMod 0.98 by Lion and r42 / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 29,
        },
    },
    {
        "dest": "GO_Mac_Mod_PacificAlliance",
        "assets": "PacificAlliance",
        "catalog": {"id": "m_pacific_alliance", "shortName": "PACIFIC ALLIANCE", "theme": "contra"},
        "layers": pacific_alliance_layers(),
        "extras": [
            (f"{ROTR_TREE}/Install_Final.bmp", "Install_Final.bmp"),
            (f"{ROTR_TREE}/00000000.016", "00000000.016"),
            (f"{ROTR_TREE}/00000000.256", "00000000.256"),
            (f"{ROTR_TREE}/Data/Movies/ROTR_Intro.bik", "Data/Movies/ROTR_Intro.bik"),
        ],
        "uncached_archive_maps": PACIFIC_ALLIANCE_UNCACHED_MAPS,
        "map_cache": (f"{ROTR_187}/!!Rotr_Intrnl_Main.gib", "MapCache.generated.ini"),
        "overrides": [],
        "parts": [
            ["config.json", "Install_Final.bmp", "00000000.016", "00000000.256", "Data", "Maps",
             "00_EPA_FactionsMusic.big", "01_EPA_2BPack1.big", "02_EPA_2BPack2.big", "03_EPA_2BPack3.big",
             "04_EPA_Scripts.big", "05_Rotr187_AI.big", "06_Rotr187_English.big", "07_Rotr187_INI.big",
             "08_Rotr187_Main.big"],
            ["09_Patch.big", "10_2D.big", "11_Audio.big", "12_Blocker.big", "13_English.big", "14_Maps.big",
             "15_Music.big", "16_Terrain.big", "17_Textures.big", "18_Voice.big", "19_W3D.big",
             "20_Window.big"],
        ],
        "config": {
            "id": "pacific-alliance",
            "displayName": "RotR: Empire of the Pacific Alliance",
            "version": "0.9.13+2",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Rise of the Reds: Empire of the Pacific Alliance 0.9.13+2 (a new Asia-Pacific faction) on Rise of the Reds 1.87 Public Beta 2.0, curated for macOS",
            "author": "imperialgerar, on Rise of the Reds by SWR Productions / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 2804,
        },
    },
    {
        "dest": "GO_Mac_Mod_ZHEscalated",
        "assets": "ZHEscalated",
        "catalog": {"id": "m_zh_escalated", "shortName": "ZH ESCALATED", "theme": "contra"},
        "layers": zh_escalated_layers(),
        "extras": [
            (f"{ZH_ESCALATED}/Install_Final.bmp", "Install_Final.bmp"),
            ("ZHEscalated/QuitWindowPro_1024_2048.dds", "Art/Textures/QuitWindowPro_1024_2048.dds"),
            ("ZHEscalated/QuitMenu.wnd", "Window/Menus/QuitMenu.wnd"),
            ("ZHEscalated/QuitNoSave.wnd", "Window/Menus/QuitNoSave.wnd"),
        ] + zh_escalated_faction_bar_textures(),
        "faction_bars": (ZH_ESCALATED_FACTION_BARS, ZH_ESCALATED_PLAYER_TEMPLATES),
        "overrides": [],
        "config": {
            "id": "zh-escalated",
            "displayName": "Zero Hour Escalated",
            "version": "7.1.2",
            "packageVersion": 1,
            "baseGame": "zh",
            "online": True,
            "maskBaseScripts": True,
            "description": "Zero Hour Escalated 7.1.2 (the special generals replaced by new factions: Arab League, Ba'athist Iraq, Israel, North Korea, Russia, Ukraine and the Phoenix Coalition) + Control Bar Pro 1.2 with its own bars for five factions, curated for macOS",
            "author": "LordOfTadhg / curated for macOS",
            "bigGlob": "*.big",
            "approxSizeMB": 282,
        },
    },
]


def resolve_layers(layers):
    """Later layers replace same-named archives, then ASCII order of originals decides priority."""
    merged = {}
    for layer in layers:
        for archive in layer:
            merged[archive.original] = archive

    return sorted(merged.values(), key=lambda archive: archive.rank)


def link(src, dest):
    if DRY_RUN:
        return

    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if os.path.exists(dest):
        os.remove(dest)

    try:
        os.link(src, dest)
    except OSError:
        shutil.copy2(src, dest)


def read_entry_name(handle):
    name = b""
    while True:
        char = handle.read(1)
        if char in (b"\x00", b""):
            return name.decode("latin-1")
        name += char


def big_entries(path):
    with open(path, "rb") as handle:
        count, _index = struct.unpack(">II", handle.read(16)[8:16])
        for _ in range(count):
            offset, size = struct.unpack(">II", handle.read(8))
            yield read_entry_name(handle), offset, size


def rename_entry(archive_path, entry_name, new_name):
    """Rename one entry in place. Names must be the same length, so the index stays valid."""
    if len(new_name) != len(entry_name):
        raise SystemExit(f"rename length mismatch: {entry_name} -> {new_name}")

    with open(archive_path, "r+b") as handle:
        count = struct.unpack(">I", handle.read(16)[8:12])[0]
        for _ in range(count):
            handle.read(8)
            position = handle.tell()
            if read_entry_name(handle) != entry_name:
                continue

            handle.seek(position)
            handle.write(new_name.encode("latin-1"))
            return

    raise SystemExit(f"rename target not found in archive: {entry_name}")


def detach(path):
    """Break the hardlink first: patching in place would corrupt downloads/."""
    if os.stat(path).st_nlink == 1:
        return path

    temporary = path + ".tmp"
    shutil.copy2(path, temporary)
    os.replace(temporary, path)
    return path


def apply_override(archive_path, entry_name, payload_path):
    """Replace one entry in place. Sizes must match, so the index stays valid."""
    payload = open(payload_path, "rb").read()

    for name, offset, size in big_entries(archive_path):
        if name != entry_name:
            continue

        if size != len(payload):
            raise SystemExit(
                f"override size mismatch for {entry_name}: archive {size}, asset {len(payload)}")

        with open(archive_path, "r+b") as handle:
            handle.seek(offset)
            handle.write(payload)
        return True

    raise SystemExit(f"override target not found in archive: {entry_name}")


def read_entry(archive_path, entry_name):
    for name, offset, size in big_entries(archive_path):
        if name.lower() != entry_name.lower():
            continue

        with open(archive_path, "rb") as handle:
            handle.seek(offset)
            return handle.read(size)

    raise SystemExit(f"entry not found in archive: {entry_name}")


def extract_entry(archive_path, entry_name, dest):
    payload = read_entry(archive_path, entry_name)

    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as handle:
        handle.write(payload)


def write_scheme_aliases(aliases, schemes_archive, dest):
    """Control Bar Pro ships schemes for the stock sides only, and a side without one falls
    back to "Default", which no mod defines. Every other side of the mod gets a copy of a stock
    scheme under its own name; the engine reads Data/INI/ControlBarScheme/ after the main file.
    """
    text = read_entry(schemes_archive, "Data\\INI\\ControlBarScheme.ini").decode("latin-1").replace("\r\n", "\n")
    stock = {m.group(1): m.group(0) for m in re.finditer(r"(?ms)^ControlBarScheme\s+(\S+)\n.*?^End\s*$", text)}

    copies = []
    for scheme, sides in aliases.items():
        for side in sides:
            copy = re.sub(r"(?m)^ControlBarScheme\s+\S+", f"ControlBarScheme {side}8x6", stock[scheme], count=1)
            copy = re.sub(r"(?m)^(\s*Side\s*=?\s*)\S+", lambda m: m.group(1) + side, copy, count=1)
            copies.append(copy)

    if DRY_RUN:
        return len(copies)

    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "w", newline="\r\n") as handle:
        handle.write("\n\n".join(copies) + "\n")

    return len(copies)


def faction_art(text, faction):
    return re.sub(r"\b(?:America|Gla|China)(?=Pro\w|CommandBarPro_|PowersPro_)", faction, text)


def read_text_entry(archive_path, entry_name):
    return read_entry(archive_path, entry_name).decode("latin-1")


def dress_side_scheme(schemes, side, faction):
    blocks = [
        block for block in re.finditer(r"(?ms)^ControlBarScheme\s+\S+[^\n]*$.*?^End\s*$", schemes)
        if re.search(rf"(?m)^\s*Side\s*=?\s*{side}\s*$", block.group(0))
    ]
    if len(blocks) != 1:
        raise SystemExit(f"Control Bar Pro has {len(blocks)} schemes for side {side}")

    block = blocks[0]
    base = re.search(r"\b(America|Gla|China)ProCommandBar\b", block.group(0)).group(1)
    return schemes[:block.start()] + faction_art(block.group(0), faction) + schemes[block.end():], base


def faction_mapped_images(base, faction):
    stock = [
        read_text_entry(CONTROL_BAR_PRO_ZH_SCHEMES, f"Data\\INI\\MappedImages\\HandCreated\\{base}{kind}.ini")
        for kind in ("CommandBarPro", "PowersPro")
    ]
    return faction_art("\r\n".join(stock), faction)


def faction_shortcut_layout(templates, template, faction):
    block = re.search(rf"(?ms)^PlayerTemplate\s+{template}\b[^\n]*$.*?^End\s*$", templates)
    if not block:
        raise SystemExit(f"player template not found: {template}")

    stock_layout = re.search(r"(?m)^\s*SpecialPowerShortcutWinName\s*=\s*(\S+)", block.group(0)).group(1)
    layout = f"GenPowersShortcutBar{faction}.wnd"
    window = read_text_entry(CONTROL_BAR_PRO_ZH_SCHEMES, f"Window\\{stock_layout}")
    if f"{stock_layout}:" not in window:
        raise SystemExit(f"window names in {stock_layout} do not carry its file name")

    dressed_block = re.sub(r"(?m)^(\s*SpecialPowerShortcutWinName\s*=\s*)\S+", lambda m: m.group(1) + layout,
                           block.group(0))
    dressed_templates = templates[:block.start()] + dressed_block + templates[block.end():]
    return dressed_templates, layout, faction_art(window.replace(f"{stock_layout}:", f"{layout}:"), faction)


def write_text(dest_dir, relative, text):
    if DRY_RUN:
        return

    path = os.path.join(dest_dir, relative)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(text.encode("latin-1"))


def write_faction_control_bars(factions, player_templates, dest_dir):
    schemes = read_text_entry(CONTROL_BAR_PRO_ZH_SCHEMES, "Data\\INI\\ControlBarScheme.ini")
    templates = read_text_entry(os.path.join(SRC, player_templates[0]), player_templates[1])
    written = []

    for faction, (template, side) in factions.items():
        schemes, base = dress_side_scheme(schemes, side, faction)
        images = f"Data/INI/MappedImages/HandCreated/{faction}Pro.ini"
        write_text(dest_dir, images, faction_mapped_images(base, faction))

        templates, layout, window = faction_shortcut_layout(templates, template, faction)
        write_text(dest_dir, f"Window/{layout}", window)
        written += [(images, f"{side} on {base}"), (f"Window/{layout}", template)]

    write_text(dest_dir, "Data/INI/ControlBarScheme.ini", schemes)
    write_text(dest_dir, "Data/INI/PlayerTemplate.ini", templates)
    return written + [
        ("Data/INI/ControlBarScheme.ini", f"Control Bar Pro, {len(factions)} sides dressed"),
        ("Data/INI/PlayerTemplate.ini", f"{player_templates[0]}, {len(factions)} shortcut bars"),
    ]


def read_csf(path):
    """Returns the header and labels as [name, [[kind, text, extra], ...]]."""
    data = open(path, "rb").read()
    header = data[:24]
    label_count = struct.unpack("<I", header[8:12])[0]
    labels = []
    position = 24

    for _ in range(label_count):
        _magic, string_count, name_length = struct.unpack("<4sII", data[position:position + 12])
        position += 12
        name = data[position:position + name_length].decode("latin-1")
        position += name_length

        strings = []
        for _ in range(string_count):
            kind, length = struct.unpack("<4sI", data[position:position + 8])
            position += 8
            text = bytes(~byte & 0xFF for byte in data[position:position + length * 2]).decode("utf-16-le")
            position += length * 2

            extra = b""
            if kind == b"WRTS":
                extra_length = struct.unpack("<I", data[position:position + 4])[0]
                extra = data[position + 4:position + 4 + extra_length]
                position += 4 + extra_length
            strings.append([kind, text, extra])

        labels.append([name, strings])

    return header, labels


def write_csf(header, labels, dest):
    chunks = [header]
    for name, strings in labels:
        encoded_name = name.encode("latin-1")
        chunks.append(struct.pack("<4sII", b" LBL", len(strings), len(encoded_name)) + encoded_name)

        for kind, text, extra in strings:
            encoded = text.encode("utf-16-le")
            chunks.append(struct.pack("<4sI", kind, len(encoded) // 2))
            chunks.append(bytes(~byte & 0xFF for byte in encoded))
            if kind == b"WRTS":
                chunks.append(struct.pack("<I", len(extra)) + extra)

    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as handle:
        handle.write(b"".join(chunks))


def is_chinese(text):
    return any("一" <= char <= "鿿" for char in text)


def write_english_strings(translation, earlier_release, dest):
    """A fan translation that stopped at the mod's own strings: whatever it left in Chinese
    takes the wording of the mod's earlier English release. The engine adopts mod English
    over a localized install only where it differs from the install's English."""
    header, labels = read_csf(os.path.join(SRC, translation))
    _header, earlier_labels = read_csf(os.path.join(SRC, earlier_release))
    earlier = {name.lower(): strings[0][1] for name, strings in earlier_labels if strings}

    filled = 0
    for name, strings in labels:
        wording = earlier.get(name.lower())
        if not strings or not is_chinese(strings[0][1]) or wording is None or is_chinese(wording):
            continue

        strings[0][1] = wording
        filled += 1

    if not DRY_RUN:
        write_csf(header, labels, dest)

    return filled


MAP_CACHE_ENTRY = re.compile(r"(?ms)^MapCache (\S+)\r?\n.*?^END\r?\n")


def map_cache_key(name):
    return re.sub(r"_([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), name).lower()


def added_map_keys(mod):
    """Maps the authors' cache misses: loose ones from extras, plus maps a mod archive ships
    without a cache entry (named in "uncached_archive_maps")."""
    loose = [relative for _source, relative in mod["extras"]
             if relative.startswith("Maps/") and relative.lower().endswith(".map")]
    return {
        relative.replace("/", "\\").lower()
        for relative in loose + mod.get("uncached_archive_maps", [])
    }


def write_map_cache(mod, dest):
    mod_cache_archive, generated_cache = mod["map_cache"]
    added_maps = added_map_keys(mod)

    generated = open(os.path.join(ASSETS, mod["assets"], generated_cache), encoding="latin-1").read()
    added_entries = [
        entry.group(0).replace("\r\n", "\n")
        for entry in MAP_CACHE_ENTRY.finditer(generated)
        if map_cache_key(entry.group(1)) in added_maps
    ]
    if len(added_entries) != len(added_maps):
        raise SystemExit(
            f"map cache: {len(added_entries)} generated entries for {len(added_maps)} added maps")

    if DRY_RUN:
        return len(added_entries)

    mod_cache = read_entry(os.path.join(SRC, mod_cache_archive), "Maps\\MapCache.ini").decode("latin-1")
    mod_cache_without_added_maps = MAP_CACHE_ENTRY.sub(
        lambda entry: "" if map_cache_key(entry.group(1)) in added_maps else entry.group(0),
        mod_cache.replace("\r\n", "\n"))

    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "w", encoding="latin-1", newline="\r\n") as handle:
        handle.write(mod_cache_without_added_maps.rstrip("\n") + "\n\n")
        handle.write("\n".join(added_entries))

    return len(added_entries)


def missing_sources(mod):
    tree = mod.get("tree")
    if tree and not os.path.isdir(os.path.join(SRC, tree.source)):
        return f"downloads/files/{tree.source}/"

    overlay = mod.get("overlay")
    if overlay and not os.path.isdir(os.path.join(SRC, overlay.source)):
        return f"downloads/files/{overlay.source}/"

    for archive in overlay.shadowing if overlay else ():
        path = os.path.normpath(os.path.join(SRC, overlay.source, archive))
        if not os.path.exists(path):
            return os.path.relpath(path, ROOT)

    for localization in mod.get("localizations", []):
        if not os.path.isdir(os.path.join(SRC, localization.source)):
            return f"downloads/files/{localization.source}/"

    for archive in resolve_layers(mod["layers"]):
        if not os.path.exists(archive.source):
            return f"{archive.layer_dir}/{archive.original}"

    for source, relative in mod["extras"]:
        override = os.path.join(ASSETS, mod["assets"], os.path.basename(relative))
        if not os.path.exists(override) and not os.path.exists(os.path.join(SRC, source)):
            return source

    for source, _entry_name, _relative in mod.get("unpacked", []):
        if not os.path.exists(os.path.join(SRC, source)):
            return source

    for source in mod.get("english_strings", ()):
        if not os.path.exists(os.path.join(SRC, source)):
            return source

    faction_bars = mod.get("faction_bars")
    if faction_bars and not os.path.exists(os.path.join(SRC, faction_bars[1][0])):
        return faction_bars[1][0]

    map_cache = mod.get("map_cache")
    if map_cache:
        mod_cache_archive, generated_cache = map_cache
        if not os.path.exists(os.path.join(SRC, mod_cache_archive)):
            return mod_cache_archive
        if not os.path.exists(os.path.join(ASSETS, mod["assets"], generated_cache)):
            return f"assets/{mod['assets']}/{generated_cache}"

    return None


def build(mod):
    dest_dir = os.path.join(ROOT, mod["dest"])
    asset_dir = os.path.join(ASSETS, mod["assets"])

    print(f"==> {mod['dest']}")

    # downloads/files is wiped whenever un_zip.sh runs for another mod, and a built tree
    # is the only copy left once its sources are gone. Rebuilding starts by deleting the
    # tree, so a missing source must stop us before that, not halfway through.
    missing = missing_sources(mod)
    if missing:
        print(f"    SKIPPED: source missing ({missing})", file=sys.stderr)
        return []

    if not DRY_RUN:
        shutil.rmtree(dest_dir, ignore_errors=True)
        os.makedirs(dest_dir, exist_ok=True)

    names = []
    tree = mod.get("tree")

    if tree:
        for source, relative in tree.files():
            names.append(relative)
            link(source, os.path.join(dest_dir, relative))
        print(f"    {len(names)} files <- downloads/files/{tree.source}/")

        # A layered mod names its local edits in "extras"; a tree has no such list, so
        # whatever sits in assets/<mod>/ simply wins over the file of the same name.
        for name in sorted(os.listdir(asset_dir) if os.path.isdir(asset_dir) else []):
            override = os.path.join(asset_dir, name)
            if not os.path.isfile(override):
                continue

            print(f"    {name:<34} <- assets/{mod['assets']}/{name}")
            link(override, os.path.join(dest_dir, name))
            if name not in names:
                names.append(name)

    for index, archive in enumerate(resolve_layers(mod["layers"])):
        filename = f"{index:02d}_{archive.name}.big"
        names.append(filename)
        print(f"    {filename:<34} <- {archive.layer_dir}/{archive.original}")
        link(archive.source, os.path.join(dest_dir, filename))

    overlay = mod.get("overlay")
    if overlay:
        loose = 0
        for source, relative in overlay.files():
            loose += 1
            link(source, os.path.join(dest_dir, relative))
        print(f"    {loose} loose files <- downloads/files/{overlay.source}/")

    for localization in mod.get("localizations", []):
        localized = 0
        for source, relative in localization.files():
            localized += 1
            link(source, os.path.join(dest_dir, relative))
        print(f"    {localized} localized files <- downloads/files/{localization.source}/")

    for source, relative in mod["extras"]:
        override = os.path.join(asset_dir, os.path.basename(relative))
        if os.path.exists(override):
            print(f"    {relative:<34} <- assets/{mod['assets']}/{os.path.basename(relative)}")
            link(override, os.path.join(dest_dir, relative))
            continue

        print(f"    {relative:<34} <- {source}")
        link(os.path.join(SRC, source), os.path.join(dest_dir, relative))

    for source, entry_name, relative in mod.get("unpacked", []):
        print(f"    {relative:<34} <- {source} :: {entry_name}")
        if not DRY_RUN:
            extract_entry(os.path.join(SRC, source), entry_name, os.path.join(dest_dir, relative))

    scheme_aliases = mod.get("scheme_aliases")
    if scheme_aliases:
        relative = f"Data/INI/ControlBarScheme/{mod['assets']}Sides.ini"
        schemes_archive = mod.get("scheme_source", CONTROL_BAR_PRO_ZH_SCHEMES)
        count = write_scheme_aliases(scheme_aliases, schemes_archive, os.path.join(dest_dir, relative))
        print(f"    {relative:<34} <- {count} Control Bar Pro schemes for the mod's own sides")

    faction_bars = mod.get("faction_bars")
    if faction_bars:
        for relative, origin in write_faction_control_bars(*faction_bars, dest_dir):
            print(f"    {relative:<34} <- {origin}")

    map_cache = mod.get("map_cache")
    if map_cache:
        relative = "Maps/MapCache.ini"
        count = write_map_cache(mod, os.path.join(dest_dir, relative))
        print(f"    {relative:<34} <- {map_cache[0]} + {count} entries of assets/{mod['assets']}/{map_cache[1]}")

    english_strings = mod.get("english_strings")
    if english_strings:
        relative = "Data/English/generals.csf"
        count = write_english_strings(*english_strings, os.path.join(dest_dir, relative))
        print(f"    {relative:<34} <- {english_strings[0]} + {count} strings of {english_strings[1]}")

    for archive_name, entry_name, asset_relative in mod["overrides"]:
        target = next(n for n in names if n.endswith(f"_{archive_name}.big"))
        payload = os.path.join(asset_dir, asset_relative)
        print(f"    patch {target} :: {entry_name}")

        if DRY_RUN:
            continue

        apply_override(detach(os.path.join(dest_dir, target)), entry_name, payload)

    for archive_name, entry_name, new_name in mod.get("relocated_entries", []):
        target = next(n for n in names if n.endswith(f"_{archive_name}.big"))
        print(f"    rename {target} :: {entry_name} -> {new_name}")

        if DRY_RUN:
            continue

        rename_entry(detach(os.path.join(dest_dir, target)), entry_name, new_name)

    if not DRY_RUN:
        with open(os.path.join(dest_dir, "config.json"), "w") as handle:
            json.dump(mod["config"], handle, indent=2)
            handle.write("\n")

    return names


def catalog_markers(mod):
    """Files the launcher checks to call a mod installed; it adds config.json itself."""
    # A loose mod holds thousands of files; the launcher checks a chosen few instead,
    # one per release part, which is what catches a part that never arrived.
    if mod.get("anchors"):
        return list(mod["anchors"])

    names = [f"{i:02d}_{a.name}.big" for i, a in enumerate(resolve_layers(mod["layers"]))]
    extras = [relative for _source, relative in mod["extras"]]
    unpacked = [relative for _source, _entry_name, relative in mod.get("unpacked", [])]

    return names + extras + unpacked


def release_zips(mod):
    """A mod ships as <dest>.zip, or as <dest>.1.zip, <dest>.2.zip ... once split."""
    single = f"{mod['dest']}.zip"
    if os.path.exists(os.path.join(ROOT, single)):
        return [single]

    parts = []
    while os.path.exists(os.path.join(ROOT, f"{mod['dest']}.{len(parts) + 1}.zip")):
        parts.append(f"{mod['dest']}.{len(parts) + 1}.zip")

    if not parts:
        raise SystemExit(f"no release zip for {mod['dest']}: run pack_upload.sh --no-upload first")

    return parts


def size_mb(paths):
    return round(sum(os.path.getsize(path) for path in paths) / 1024 ** 2)


def catalog_entry(mod):
    dest_dir = os.path.join(ROOT, mod["dest"])
    if not os.path.isdir(dest_dir):
        raise SystemExit(f"tree not built: {mod['dest']}")

    zips = release_zips(mod)
    config = mod["config"]
    tree_files = (os.path.join(current, name) for current, _dirs, names in os.walk(dest_dir) for name in names)

    return {
        "id": mod["catalog"]["id"],
        "baseGame": BASE_PROFILES[config["baseGame"]],
        "displayName": config["displayName"],
        "shortName": mod["catalog"]["shortName"],
        "theme": mod["catalog"]["theme"],
        "dirName": mod["dest"].removeprefix("GO_Mac_Mod_"),
        "packageVersion": config["packageVersion"],
        "urls": [f"{RELEASE_BASE}/{name}" for name in zips],
        "downloadSizeMB": size_mb(os.path.join(ROOT, name) for name in zips),
        "diskSizeMB": size_mb(tree_files),
        "markers": catalog_markers(mod),
        **publish_artwork(mod),
    }


def publish_artwork(mod):
    """assets/<mod>/banner.png and medallion.png go to the site under a content hash, so a new picture gets a new URL."""
    shutil.rmtree(os.path.join(SITE_ARTWORK, mod["catalog"]["id"]), ignore_errors=True)

    published = {}
    for kind in ARTWORK_KINDS:
        source = os.path.join(ASSETS, mod["dest"].removeprefix("GO_Mac_Mod_"), f"{kind}.png")
        if not os.path.isfile(source):
            continue

        with open(source, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()[:12]

        relative = f"mods/{mod['catalog']['id']}/{kind}-{digest}.png"
        destination = os.path.join(os.path.dirname(CATALOG), relative)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        shutil.copyfile(source, destination)
        published[kind] = relative

    return published


def write_catalog():
    """public/api/mods.json of the site: the launcher's mod list, in switcher order."""
    if not os.path.isdir(os.path.dirname(CATALOG)):
        raise SystemExit(f"site repository not found: {os.path.dirname(CATALOG)}")

    if TARGETS:
        update_catalog(selected_mods())
        return

    shutil.rmtree(SITE_ARTWORK, ignore_errors=True)
    catalog = {"version": 1, "mods": [catalog_entry(mod) for mod in MODS]}
    save_catalog(catalog)

    print(f"==> {os.path.relpath(CATALOG, ROOT)}: {len(MODS)} mods")


def update_catalog(mods):
    """Rewrite only the named mods' entries. Published mods keep theirs: their trees and zips are gone after cleanup."""
    with open(CATALOG) as handle:
        catalog = json.load(handle)

    entries = {entry["id"]: entry for entry in catalog["mods"]}
    for mod in mods:
        entries[mod["catalog"]["id"]] = catalog_entry(mod)

    switcher_order = [mod["catalog"]["id"] for mod in MODS]
    catalog["mods"] = sorted(
        entries.values(),
        key=lambda entry: switcher_order.index(entry["id"]) if entry["id"] in switcher_order else len(switcher_order),
    )
    save_catalog(catalog)

    names = ", ".join(mod["catalog"]["id"] for mod in mods)
    print(f"==> {os.path.relpath(CATALOG, ROOT)}: updated {names}, {len(catalog['mods'])} mods")


def save_catalog(catalog):
    with open(CATALOG, "w") as handle:
        json.dump(catalog, handle, indent=2)
        handle.write("\n")


def write_contrax_parts(names):
    """pack_upload.sh sources these arrays; keep each release zip under 2 GiB."""
    dest_dir = os.path.join(ROOT, "GO_Mac_Mod_ContraX")
    limit = 2 * 1024 ** 3 - 64 * 1024 ** 2

    parts = [[], [], []]
    sizes = [0, 0, 0]

    fixed = ["config.json", "GenArial.ttf", "Install_Final.bmp"]
    parts[0].extend(fixed)

    for name in sorted(names, key=lambda n: -os.path.getsize(os.path.join(dest_dir, n))):
        index = min(range(3), key=lambda i: sizes[i])
        size = os.path.getsize(os.path.join(dest_dir, name))

        if sizes[index] + size > limit:
            raise SystemExit(f"cannot fit {name} into any release part")

        parts[index].append(name)
        sizes[index] += size

    lines = [
        "#!/bin/bash",
        "# Shared ContraX release-part file lists (relative to GO_Mac_Mod_ContraX/).",
        "# Generated by assemble_mods.py - do not edit by hand.",
        "# Rules: no overlap; config.json only in part 1; each zip stays under 2 GiB.",
        "",
    ]

    for number, part in enumerate(parts, start=1):
        lines.append(f"CONTRAX_PART{number}=(")
        lines.extend(f"  {entry}" for entry in sorted(part))
        lines.append(")")
        lines.append("")

    if not DRY_RUN:
        with open(os.path.join(ROOT, "contrax_parts.sh"), "w") as handle:
            handle.write("\n".join(lines))

    for number, size in enumerate(sizes, start=1):
        print(f"    part {number}: {size / 1024 ** 3:.2f} GiB")


def write_tree_parts(mod):
    """Emit the release-part lists of a loose mod: whole directories, not file lists.

    ContraX splits by archive because it has a dozen of them. A loose mod has
    thousands of files, so the parts are cut along top level directories and zip is
    handed those directly.
    """
    dest_dir = os.path.join(ROOT, mod["dest"])
    prefix = mod["config"]["id"].replace("-", "_").upper()
    lines = [
        "#!/bin/bash",
        f"# {mod['dest']} release-part lists (relative to {mod['dest']}/).",
        "# Generated by assemble_mods.py - do not edit by hand.",
        "# Rules: no overlap; config.json only in part 1; each zip stays under 2 GiB.",
        "",
    ]

    for number, entries in enumerate(mod["parts"], start=1):
        size = sum(
            os.path.getsize(os.path.join(current, name))
            for entry in entries
            for current, _dirs, names in os.walk(os.path.join(dest_dir, entry))
            for name in names
        ) + sum(
            os.path.getsize(os.path.join(dest_dir, entry))
            for entry in entries
            if os.path.isfile(os.path.join(dest_dir, entry))
        )

        print(f"    part {number}: {size / 1024 ** 3:.2f} GiB")
        lines.append(f"{prefix}_PART{number}=(")
        lines.extend(f'  "{entry}"' for entry in entries)
        lines.append(")")
        lines.append("")

    if not DRY_RUN:
        script = os.path.join(ROOT, f"{mod['config']['id'].replace('-', '_')}_parts.sh")
        with open(script, "w") as handle:
            handle.write("\n".join(lines))


def verify(mod):
    """Every .big must really be a BIG archive, and a mod is unusable without config.json."""
    dest_dir = os.path.join(ROOT, mod["dest"])
    failures = 0
    total = 0

    for current, _dirs, files in os.walk(dest_dir):
        for name in files:
            path = os.path.join(current, name)
            total += os.path.getsize(path)

            if not name.endswith(".big"):
                continue

            with open(path, "rb") as handle:
                if handle.read(4) != b"BIGF":
                    print(f"    WARN not BIGF: {name}", file=sys.stderr)
                    failures += 1

    if not os.path.exists(os.path.join(dest_dir, "config.json")):
        print(f"    WARN missing config.json in {mod['dest']}", file=sys.stderr)
        failures += 1

    print(f"--- {mod['dest']}: {total / 1024 ** 3:.2f} GiB, "
          f"{sum(len(f) for _r, _d, f in os.walk(dest_dir))} files"
          f"{'' if failures == 0 else f', {failures} PROBLEMS'}")

    return failures


def selected_mods():
    """No arguments means every mod; a name picks one, matching either id or folder."""
    if not TARGETS:
        return MODS

    chosen = []
    for target in TARGETS:
        wanted = target.lower().replace("-", "").replace("_", "")
        matches = [m for m in MODS
                   if wanted in (m["config"]["id"].replace("-", ""), m["dest"].lower().replace("go_mac_mod_", ""))]
        if not matches:
            raise SystemExit(f"unknown mod: {target} "
                             f"(known: {', '.join(m['config']['id'] for m in MODS)})")
        chosen.extend(matches)

    return chosen


def main():
    if EMIT_CATALOG:
        write_catalog()
        return

    if DRY_RUN:
        print("(dry run: nothing is written)\n")

    contrax_names = []
    mods = selected_mods()

    for mod in mods:
        names = build(mod)
        if mod["dest"] == "GO_Mac_Mod_ContraX":
            contrax_names = names
        print()

    if contrax_names and not DRY_RUN:
        print("==> ContraX release parts")
        write_contrax_parts(contrax_names)

    for mod in mods:
        if mod.get("parts"):
            print(f"==> {mod['dest']} release parts")
            write_tree_parts(mod)
            print()

    if DRY_RUN:
        print("\nDone.")
        return

    print("\n==> Summary")
    failures = sum(verify(mod) for mod in mods)

    if failures:
        raise SystemExit(f"\n{failures} problem(s) found.")

    print("\nDone.")


if __name__ == "__main__":
    main()
