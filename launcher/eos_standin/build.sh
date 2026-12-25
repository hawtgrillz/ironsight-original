#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 the contributors of this project, AGPL-3.0-only
#
# Builds EOSSDK-Win64-Shipping.dll and test_standin.exe on Linux with zig as
# cross compiler. Needed once:  pip install --target ../tools ziglang==0.17.1
# (any other place is fine: set PYTHONPATH, or set ZIG to a zig program).
# The same source and the same zig version give the same bytes.
set -eu
cd "$(dirname "$0")"
export PYTHONPATH="${PYTHONPATH:-$(cd .. && pwd)/tools}"
ZIG="${ZIG:-python3 -m ziglang}"
export SOURCE_DATE_EPOCH=0

COMMON="-target x86_64-windows-gnu -mcpu=x86_64 -std=c11 -O2 -Wall -Wextra -Werror -fno-sanitize=undefined -s"

# The DLL: no C runtime at all, only KERNEL32.dll. Compiled first and linked
# separately, because zig hides the Windows headers together with the runtime.
$ZIG cc $COMMON -fno-builtin -fno-stack-protector -DEOS_STANDIN_BUILD -c -o eos_standin.o eos_standin.c
$ZIG rc /:auto-includes gnu -- eos_standin.rc eos_standin.res
$ZIG cc -target x86_64-windows-gnu -shared -nostdlib -s -Wl,-e,DllMain \
    -o EOSSDK-Win64-Shipping.dll eos_standin.o eos_standin.res -lkernel32

# The test program: an ordinary console program for Windows 10 and later.
$ZIG cc $COMMON -o test_standin.exe test_standin.c

rm -f eos_standin.o eos_standin.res ./*.lib ./*.pdb
sha256sum EOSSDK-Win64-Shipping.dll test_standin.exe
