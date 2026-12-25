# SPDX-License-Identifier: AGPL-3.0-only
"""The launcher's few changes to the game's program: the list PATCHES says each one and why.

Prepare makes the changed program from the player's own untouched ironsight.exe at every start, and keeps that one beside it.

usage: exe_patch.py <ironsight.exe>            patch (keeps ironsight.exe.retail)
       exe_patch.py <ironsight.exe> --restore  put the retail exe back
       exe_patch.py <ironsight.exe> --check    say which one it is
Only the retail exe (its SHA-256 below) is patched. An exe that another launcher changed is made anew from the retail copy; anything
else is refused. The new file is written next to the exe and swapped in, so a failure leaves the game's exe as it was.
"""
from __future__ import annotations

import hashlib
import os
import sys

RETAIL = "BCB600328A1AAC579913C9E1878EFED2CF3C5ADD541AA9DDFA0EF696B5E23A1B"
# what earlier launchers made of it
OLD_PATCHED = {"119A1D923D5CF482F28CFA1C51C71E95D10931778C028979AEAF8B3730F3E0C3",
               "7F0A0851E7D750F65B836C0F703002FD4311432891FD71C6D4935C3C579E52C2",
               "CDC4CD408CE328EFB02CEC326B87230EAD1C6C6DBC139E5CA4A0CC82E9301252",
               "97B33FCE973889F9D3708C3CCD40E807CD30EB304D6A7D072F19AEC91749E77B",
               "64CEFDDF28ADE8D69843D0651F0719AEBAB892BE42E9DFE424B9759A6A041B1C",
               "A6E219A1A2321BF29573998E43BCBAE794B38EDB55A3B95C024CE94A46D702D4",
               "84974D2E0DE4E39821D4EF78D1C9E7201349760B4719AAEFB1D31ED1C5F525B6",
               "64975AF273E002D200517C045DAE12756D6CEC35EF93E965F6FF2F4DB5D5BA6D",
               "ED6424900AA5DEC7B39C039040C0BA7040DA1461E3292F20873A8B027C1C52C2",
               "F24E26E4EFCB4E484D3543C728E722759CBB9C99CDE21D0885DD85CF7AF1720E",
               "0E571D7CEB3F75F8F081CDA7136FC57D115B08F2361BA5C193970A6E58615FE4",
               "F822A33E3D3BFFE9A15986965A89E8B0F5D979EBC26D815262F97D067D4BD316",
               "4E1694F2F8B69C0B956255FFE45C241BB21C2FA0764B435C7777AC8A8853A5FA",
               "697FD313106673FF863C6795199B0C6EC1285CCB0C4B006FE19115A7449367E3",
               "1C4B5AEAB60F86FB2589067493C399F47CAD5E7F00F61570B92DB775D0A01F1C",
               "5610DF65E5C27A11143A882F96C0541967494B596688718D343AF47E8CC6B704",
               "C3F9BD3A9757F2B4BE4282FABE7A5FEE2155EC936B0320F6D08E46D25401CBAD",
               "2A275C5BEE2EE933429DDC0F83853F9F6E9BACD12C24E0A1A84D62C151582437",
               "763810768E4F2E444F477D86636748BA74EA570A85358F86A875CDE50C30D85F",
               "D94CD1479940D6490A84E9D5EA0492F2194F7761A0FFDA2641040E6F31CDBC9C",
               "60C4A0EEF9BBB75C64CDED33B28E9E091D2EE20081E104FFE6A6CEBAAF927B08",
               "ADA46612E624E415CC959F37A9FC1F0C31B4BBD31BED88463848631A2F7534F7",
               "203B77F60EF10FE21CB99A1B484D51455364ABFAD1A89EE6A130D250DA1B0350",
               "92DC892B7B8312E22C4C4A875F8647795C476E470C8599688548ED6BF6B66B2E",
               "AC9285F8501FF4ABE843B84275A324AFCE0ECA53B850ED5A61D197BD6D891313",
               "DDCAB8520B1599FCD9C89364537FB06EF3899A5B08945254761358CAECD13255",
               "C8F7ADA4CE32DE4ED438BE0B15DA97999B381439600E730556E65E332919DBCE",
               "A6D20A15D9152A15FB54E62B95820BD60477F08E8227DF42271F358720448A5C",
               "9F0A5A6442187DDB4F70E51640961121593CDD62CDB44C0BDDC6C430E20117CF",
               "56415C67B930B0623D38A935BCA6924D464877B3B0D84381B6BEB58A5E7206B7",
               "F161FCE2B8A8169CCF8294213CA294AAB1E3D56BCB3CB4DF6E2D451A8CBA2D56",
               "E854B18DC7378ADA098295DE0ED631F9A082F48B1E583DF05F7FEB075F4AAAD4",
               "836391459976690339CC1A92FE0207B1E3357D56C1C3270DE4C2BD6E6A6BFFD6",
               "A40C65F1CD2C97EB4B58A5E0586AC0226AFCE1E940276B998FA2957524D817E6"}
# (file offset, retail bytes, new bytes): every change, in file order of adding. EXPECTED (below) is the
# result's SHA-256; whoever changes this list writes it anew, here and in the scripts (launcher/pack.py --exe in the
# public repository).
PATCHES = [
    # (Nov 21, the crash at quit: ironsight.exe+34c732 -> tbbmalloc+d773) the
    # exit-time destructor of the Steam callback holder (atexit VA 0x140904250, registered at 0x140099d20; the holder
    # is made once, FUN_14034c760, global 0x140d27a60) unregistered its Steam callback and freed its memory with
    # scalable_free after tbbmalloc had shut down. It now returns at once: the process is ending, nothing is lost.
    (0x903650, bytes.fromhex("488b0d"), bytes.fromhex("c39090")),
]

# The Tutorial: what a video of the original shows, and this version of the game skips.
GAME_FIXES_OFF = ()
GAME_FIXES = {
    # (a newer launcher) the Tutorial (tutorial_exe.s): "Mission Complete!" for 3 s and the Rewards page at its end; 22 01 from the
    # server starts it from the lobby. (328 to 330: the end screen hid itself after 0.1 s; 21 changes.)
    "tutorial": [
        (0x163FD, bytes.fromhex("cccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("4531c9803dab59d00001740341b102c3cccccc")),
        (0x1678D, bytes.fromhex("cccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("4883ec288189d800000000020000e99ca70000")),
        (0x173AC, bytes.fromhex("cccccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("ff154ee58e0083c801e953070000cccccccccccc")),
        (0x17B0D, bytes.fromhex("cccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("890545c5ea00e8a8092100e9800a0000cccccc")),
        (0x1859D, bytes.fromhex("cccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("488b88b000000031d2e9c1050000cccccccccc")),
        (0x18B6C, bytes.fromhex("cccccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("e8cf0f2c004883c428c3cccccccccccccccccccc")),
        (0x18C7C, bytes.fromhex("cccccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("0fbae0090f8364c92e00e9510a0000cccccccccc")),
        (0x196DC, bytes.fromhex("cccccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("833d75a9ea00000f85a4010000e9d3be2e00cccc")),
        (0x1988D, bytes.fromhex("cccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("ff156dc08e002b05bfa7ea00e94f000000cccc")),
        (0x198ED, bytes.fromhex("cccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("3da00f00000f8db5220000e96f000000cccccc")),
        (0x1996C, bytes.fromhex("cccccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("83a7800c000000e9c5070000cccccccccccccccc")),
        (0x1A13D, bytes.fromhex("cccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("83a7d8000000f7e9a1b42e00cccccccccccccc")),
        (0x1BBAD, bytes.fromhex("cccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("8325a484ea0000e993000000cccccccccccccc")),
        (0x1BC4C, bytes.fromhex("cccccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("f687d8000000020f8434030000e99e020000cccc")),
        (0x1BEFC, bytes.fromhex("cccccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("e8ff062e0083481420e983000000cccccccccccc")),
        (0x1BF8D, bytes.fromhex("cccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("8b87d8000000e929962e00cccccccccccccccc")),
        (0x1CFED, bytes.fromhex("cccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("e81ec92b00e994a02b00cccccccccccccccccc")),
        (0x1FF8D, bytes.fromhex("cccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("803d1ebecf00010f8566c62d00e94d000000cc")),
        (0x1FFEC, bytes.fromhex("cccccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("4883ec28e8cb842000e9b30a0000cccccccccccc")),
        (0x20AAD, bytes.fromhex("cccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("488b88b80000008389d800000002e92c000000")),
        (0x20AEC, bytes.fromhex("cccccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("4883c428e90bbb2d00cccccccccccccccccccccc")),
        (0x20F3C, bytes.fromhex("cccccccccccccccccccccccccccccccccccccccc"), bytes.fromhex("83a1d8000000fde96464ffffcccccccccccccccc")),
        (0x37D6D0, bytes.fromhex("41b902000000"), bytes.fromhex("e8288dc9ff90")),
        (0x37D710, bytes.fromhex("8189d800000000020000"), bytes.fromhex("e87890c9ff0f1f440000")),
        (0x3055BB, bytes.fromhex("0fbae0097329"), bytes.fromhex("e9bc36d1ff90")),
        (0x2D5FA4, bytes.fromhex("0f84e1100000"), bytes.fromhex("0f844370d4ff")),
        (0x37D6A4, bytes.fromhex("e857eff7ff"), bytes.fromhex("e8e428caff")),
    ],
}
PATCHES += [p for name, fix in GAME_FIXES.items() if name not in GAME_FIXES_OFF for p in fix]

# The lobby's and the store's banners come from the launcher on this PC (banner_server.py), not from a server that is gone.
PATCHES += [
    (at, old, new + bytes(len(old) - len(new)))
    for at, old, new in (
        (0x9BB900, b'"ironsight-staging.koreacentral.cloudapp.azure.com:65081/banner.aspx?id=lobby"', b'"127.0.0.1:65081/banner.aspx?id=lobby"'),
        (0x9BB950, b'"ironsight-staging.koreacentral.cloudapp.azure.com:65081/banner.aspx?id=shop"', b'"127.0.0.1:65081/banner.aspx?id=shop"'))]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def patched_from(retail: bytes) -> bytes:
    new = bytearray(retail)
    for off, old, rep in PATCHES:
        if retail[off:off + len(old)] != old:
            raise SystemExit("unexpected bytes in ironsight.exe; not patched")
        new[off:off + len(rep)] = rep
    return bytes(new)


def write_atomic(path: str, data: bytes) -> None:
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def retail_copy(exe: str):
    keep = exe + ".retail"
    if os.path.exists(keep):
        data = open(keep, "rb").read()
        if sha(data) == RETAIL:
            return data
    return None


def patch(exe: str, expected: str) -> str:
    data = open(exe, "rb").read()
    have = sha(data)
    if have == expected:
        return "already patched"
    if have != RETAIL:
        # an older build, or another launcher's (Dec 22: known or not): always from the untouched copy, never from it
        data = retail_copy(exe)
        if data is None:
            raise SystemExit("ironsight.exe is an older patched build and its retail copy is missing; not patched"
                             if have in OLD_PATCHED else "ironsight.exe is not the retail build; not patched")
    new = patched_from(data)
    if sha(new) != expected:
        raise SystemExit("patched exe has an unexpected hash; not patched")
    if retail_copy(exe) is None:
        write_atomic(exe + ".retail", data)
    write_atomic(exe, new)
    return "patched"


def restore(exe: str) -> str:
    if sha(open(exe, "rb").read()) == RETAIL:
        return "already retail"
    data = retail_copy(exe)
    if data is None:
        raise SystemExit("no retail copy to restore")
    write_atomic(exe, data)
    return "restored"


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3) or (len(argv) == 3 and argv[2] not in ("--restore", "--check")):
        print(__doc__)
        return 2
    exe = argv[1]
    if len(argv) == 3 and argv[2] == "--restore":
        print(restore(exe))
    elif len(argv) == 3:
        have = sha(open(exe, "rb").read())
        print({RETAIL: "retail", EXPECTED: "patched"}.get(have, "other"))
    else:
        print(patch(exe, EXPECTED))
    return 0


EXPECTED = "DC917F800DB182329792B7FAD3D9FECCE6820FD210E2E681F0AE4F6E2935E3B3"

if __name__ == "__main__":
    sys.exit(main(sys.argv))
