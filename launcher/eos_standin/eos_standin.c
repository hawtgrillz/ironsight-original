/* SPDX-License-Identifier: AGPL-3.0-only */
/* Copyright (C) 2026 the contributors of this project, AGPL-3.0-only */
/*
 * Ironsight offline EOS stand-in
 *
 * Ironsight does not start without EOSSDK-Win64-Shipping.dll, the library of
 * Epic Online Services (EOS). The game's official servers are gone and Epic's
 * service does nothing for it any more. This stand-in has the 36 functions the
 * game asks for and answers them on the spot, so that the installed game can be
 * played on a fan server.
 *
 * It is not made by Epic and contains nothing of Epic's library. There is no
 * anti-cheat in it: the functions with that name exist because the game looks
 * for them, and they say "there is no session".
 *
 * It has no network code, no thread of its own and no settings, and it changes
 * nothing in the game. It uses only KERNEL32.dll. It writes a file only if the
 * environment variable IRONSIGHT_EOS_LOG names one.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include "eos_standin.h"

/* ---- Text helpers (this library is built without the C runtime) ---------- */

/* The compiler may turn loops and structure copies into calls to these two. */
void *memset(void *to, int value, size_t count)
{
    volatile unsigned char *p = to;
    while (count--) *p++ = (unsigned char)value;
    return to;
}

void *memcpy(void *to, const void *from, size_t count)
{
    volatile unsigned char *p = to;
    const unsigned char *q = from;
    while (count--) *p++ = *q++;
    return to;
}

static BOOL text_equal(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}

/* A line that is being put together. What does not fit is left out. */
typedef struct { char text[160]; DWORD length; } log_line;

static void add_text(log_line *line, const char *text)
{
    while (*text && line->length < sizeof(line->text) - 2) line->text[line->length++] = *text++;
}

static void add_number(log_line *line, unsigned number)
{
    char digits[11];
    int i = 10;
    digits[10] = 0;
    do { digits[--i] = (char)('0' + number % 10); number /= 10; } while (number);
    add_text(line, digits + i);
}

static void add_hex(log_line *line, uint64_t number, int min_digits)
{
    char digits[17];
    int i = 16;
    digits[16] = 0;
    do {
        digits[--i] = "0123456789ABCDEF"[number & 15];
        number >>= 4;
    } while (number || 16 - i < min_digits);
    add_text(line, digits + i);
}

/* ---- Log (only if IRONSIGHT_EOS_LOG names a file) -------------------------- */

static INIT_ONCE log_once = INIT_ONCE_STATIC_INIT;
static HANDLE log_file = INVALID_HANDLE_VALUE;
static void *crash_observer;

/* One line is one write to a file opened for appending, so lines of different
 * threads do not mix and no lock is needed. Errors are ignored. */
static void write_line(log_line *line)
{
    DWORD written;
    line->text[line->length++] = '\r';
    line->text[line->length++] = '\n';
    WriteFile(log_file, line->text, line->length, &written, NULL);
}

/* ---- Crash lines, only together with the log -------------------------------- */

#define CRASH_LINES_MAX 20
static volatile LONG crash_lines;
static volatile LONG crash_busy;
static HMODULE game_module;
static char game_name[64];      /* file name of the running program */

/* The name a module carries in its own export table, or null. It is read
 * straight from memory: asking Windows for the name could wait for a lock that
 * the crashed thread holds. */
static const char *module_own_name(const BYTE *base)
{
    const IMAGE_DOS_HEADER *dos = (const IMAGE_DOS_HEADER *)base;
    const IMAGE_NT_HEADERS64 *nt;
    const IMAGE_DATA_DIRECTORY *exports;
    DWORD name;

    if (dos->e_magic != IMAGE_DOS_SIGNATURE || dos->e_lfanew < 0 || dos->e_lfanew > 0x800) return NULL;
    nt = (const IMAGE_NT_HEADERS64 *)(base + dos->e_lfanew);
    if (nt->Signature != IMAGE_NT_SIGNATURE || nt->OptionalHeader.Magic != IMAGE_NT_OPTIONAL_HDR64_MAGIC) return NULL;
    exports = &nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_EXPORT];
    if (!exports->VirtualAddress || exports->VirtualAddress >= nt->OptionalHeader.SizeOfImage
        || exports->Size < sizeof(IMAGE_EXPORT_DIRECTORY)) return NULL;
    name = ((const IMAGE_EXPORT_DIRECTORY *)(base + exports->VirtualAddress))->Name;
    if (!name || name >= nt->OptionalHeader.SizeOfImage) return NULL;
    return (const char *)(base + name);
}

/*
 * Windows calls this when an error happens anywhere in the program, before the
 * program's own handlers. It notes the place and passes on: the return value
 * means "I did nothing about it". The game deals with some errors itself, so a
 * line here does not have to mean a crash.
 */
static LONG CALLBACK observe_crash(EXCEPTION_POINTERS *event)
{
    DWORD code = event->ExceptionRecord->ExceptionCode;
    DWORD last_error;
    LONG number;

    if (code != EXCEPTION_ACCESS_VIOLATION && code != EXCEPTION_ILLEGAL_INSTRUCTION
        && code != EXCEPTION_STACK_OVERFLOW) return EXCEPTION_CONTINUE_SEARCH;
    if (crash_lines >= CRASH_LINES_MAX) return EXCEPTION_CONTINUE_SEARCH;
    /* Never wait, and never look at an error of our own in here: if a line is
     * just being written, this one is left out. */
    if (InterlockedExchange(&crash_busy, 1)) return EXCEPTION_CONTINUE_SEARCH;

    last_error = GetLastError();
    number = InterlockedIncrement(&crash_lines);
    if (number <= CRASH_LINES_MAX) {
        const BYTE *place = event->ExceptionRecord->ExceptionAddress;
        const BYTE *base = NULL;
        const char *name = NULL;
        MEMORY_BASIC_INFORMATION memory;
        log_line line;

        if (VirtualQuery(place, &memory, sizeof(memory)) && memory.Type == MEM_IMAGE
            && memory.State == MEM_COMMIT) {
            base = memory.AllocationBase;
            name = base == (const BYTE *)game_module ? game_name : module_own_name(base);
        }
        line.length = 0;
        add_text(&line, "crash#");
        add_number(&line, (unsigned)number);
        add_text(&line, " code=");
        add_hex(&line, code, 8);
        add_text(&line, " at=");
        add_text(&line, name ? name : "unknown");
        add_text(&line, "+");
        add_hex(&line, (uint64_t)(place - base), 1);
        write_line(&line);
    }
    SetLastError(last_error);
    InterlockedExchange(&crash_busy, 0);
    return EXCEPTION_CONTINUE_SEARCH;
}

/* Runs once, at the first call of any function. */
static BOOL CALLBACK start_log(PINIT_ONCE once, PVOID parameter, PVOID *context)
{
    static wchar_t path[32768];
    const DWORD room = sizeof(path) / sizeof(path[0]);
    DWORD n = GetEnvironmentVariableW(L"IRONSIGHT_EOS_LOG", path, room);
    DWORD from;
    log_line line = { .length = 0 };
    (void)once; (void)parameter; (void)context;

    if (n == 0 || n >= room) return TRUE;
    log_file = CreateFileW(path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (log_file == INVALID_HANDLE_VALUE) return TRUE;
    add_text(&line, "Ironsight offline EOS stand-in 1.0, not made by Epic, no EasyAntiCheat");
    write_line(&line);

    /* Remember the program's file name now, so that a crash line need not ask. */
    game_module = GetModuleHandleW(NULL);
    n = GetModuleFileNameW(NULL, path, room);
    if (n >= room) n = 0;
    for (from = n; from && path[from - 1] != L'\\'; from--) {}
    for (DWORD i = 0; from < n && i < sizeof(game_name) - 1; i++, from++)
        game_name[i] = path[from] > ' ' && path[from] < 127 ? (char)path[from] : '?';
    crash_observer = AddVectoredExceptionHandler(0, observe_crash);
    return TRUE;
}

#define NUMBER_OF(name) CALL_##name,
enum { EOS_ALL_FUNCTIONS(NUMBER_OF) CALLS };
#define TEXT_OF(name) #name,
static const char *const call_names[CALLS] = { EOS_ALL_FUNCTIONS(TEXT_OF) };
static volatile LONG call_seen[CALLS];

static void note_first_call(int call)
{
    DWORD last_error = GetLastError();
    if (!InterlockedExchange(&call_seen[call], 1)) {
        InitOnceExecuteOnce(&log_once, start_log, NULL, NULL);
        if (log_file != INVALID_HANDLE_VALUE) {
            log_line line = { .length = 0 };
            add_text(&line, "first call: ");
            add_text(&line, call_names[call]);
            write_line(&line);
        }
    }
    SetLastError(last_error);
}

/* First line of every function. After the first call it is one comparison. */
#define NOTE(name) do { if (!call_seen[CALL_##name]) note_first_call(CALL_##name); } while (0)

/* Nothing to do when Windows loads us. Only if the library is unloaded while
 * the program goes on (the game never does that), the log's two leftovers have
 * to go, because Windows would otherwise call code that is no longer there. */
BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, LPVOID program_ends)
{
    (void)module;
    if (reason == DLL_PROCESS_DETACH && !program_ends) {
        if (crash_observer) RemoveVectoredExceptionHandler(crash_observer);
        if (log_file != INVALID_HANDLE_VALUE) CloseHandle(log_file);
    }
    return TRUE;
}

/* ---- Handles and the one user ----------------------------------------------- */

/* The game only stores these and hands them back; each needs its own address. */
static char platform_object, auth_object, connect_object, anticheat_object;

/* The same for everybody, and recognisably not an id from Epic. The game keeps
 * the text; nobody checks it. The user's handle is the address of the text. */
static char user_id[EOS_USER_ID_TEXT_MAX + 1] = "00000000000000000000000000000001";

/* ---- Start and helpers -------------------------------------------------------- */

/* The game ends with an error message if this is not 0 (14012D7A2). */
eos_result EOS_Initialize(const void *options)
{
    NOTE(EOS_Initialize);
    (void)options;
    return EOS_R_SUCCESS;
}

/* Must be 0 as well (14012D7B7). The callback is never called. */
eos_result EOS_Logging_SetCallback(eos_any_fn callback)
{
    NOTE(EOS_Logging_SetCallback);
    (void)callback;
    return EOS_R_SUCCESS;
}

eos_result EOS_Logging_SetLogLevel(int32_t category, int32_t level)
{
    NOTE(EOS_Logging_SetLogLevel);
    (void)category; (void)level;
    return EOS_R_SUCCESS;
}

/* Never null: the game measures the text without looking (14034A3D5). */
const char *EOS_EResult_ToString(eos_result result)
{
    NOTE(EOS_EResult_ToString);
    return result == EOS_R_SUCCESS ? "EOS_Success" : "Not available (EOS stand-in)";
}

int32_t EOS_EResult_IsOperationComplete(eos_result result)
{
    NOTE(EOS_EResult_IsOperationComplete);
    (void)result;
    return 1;
}

/* Bytes as hexadecimal text with a 0 at the end. "size" comes in as the room
 * and goes out as the number of characters written, the 0 included. */
eos_result EOS_ByteArray_ToString(const uint8_t *bytes, uint32_t count, char *out, uint32_t *size)
{
    uint64_t needed = (uint64_t)count * 2 + 1;
    NOTE(EOS_ByteArray_ToString);
    if (!bytes || !out || !size) return EOS_R_INVALID_PARAMETERS;
    if (*size < needed) return EOS_R_LIMIT_EXCEEDED;
    for (uint32_t i = 0; i < count; i++) {
        *out++ = "0123456789ABCDEF"[bytes[i] >> 4];
        *out++ = "0123456789ABCDEF"[bytes[i] & 15];
    }
    *out = 0;
    *size = (uint32_t)needed;
    return EOS_R_SUCCESS;
}

/* ---- Answers that come later --------------------------------------------------- */

/* Epic's rule, on which the game relies: the answer to a sign-in never comes
 * during the call but from EOS_Platform_Tick, which the game calls once per
 * frame. The game asks once per start; 64 open requests are far more than it
 * can have. Request number 65 would get no answer. */
typedef struct { eos_sign_in_fn done; void *client_data; } request;

#define REQUESTS_MAX 64
static SRWLOCK requests_lock = SRWLOCK_INIT;
static request requests[REQUESTS_MAX];          /* a ring */
static unsigned requests_first;
static volatile unsigned requests_count;

static void answer_later(eos_sign_in_fn done, void *client_data)
{
    if (!done) return;
    AcquireSRWLockExclusive(&requests_lock);
    if (requests_count < REQUESTS_MAX) {
        request *r = &requests[(requests_first + requests_count) % REQUESTS_MAX];
        r->done = done;
        r->client_data = client_data;
        requests_count++;
    }
    ReleaseSRWLockExclusive(&requests_lock);
}

/* Delivers what was waiting when it began. What a callback asks for in turn
 * comes with the next frame, so this always ends. The lock is free while the
 * game's code runs, because that code calls back into this library. */
void EOS_Platform_Tick(eos_handle platform)
{
    unsigned waiting = requests_count;
    NOTE(EOS_Platform_Tick);
    (void)platform;
    while (waiting--) {
        request r = { NULL, NULL };
        AcquireSRWLockExclusive(&requests_lock);
        if (requests_count) {
            r = requests[requests_first];
            requests_first = (requests_first + 1) % REQUESTS_MAX;
            requests_count--;
        }
        ReleaseSRWLockExclusive(&requests_lock);
        if (r.done) {
            eos_sign_in_info info = { EOS_R_SUCCESS, r.client_data, user_id, NULL };
            r.done(&info);
        }
    }
}

/* ---- Platform -------------------------------------------------------------------- */

/* "out" stays as it is (null in the game); then there is nothing to release. */
eos_result EOS_IntegratedPlatform_CreateIntegratedPlatformOptionsContainer(const void *options, eos_handle *out)
{
    NOTE(EOS_IntegratedPlatform_CreateIntegratedPlatformOptionsContainer);
    (void)options; (void)out;
    return EOS_R_SUCCESS;
}

void EOS_IntegratedPlatformOptionsContainer_Release(eos_handle container)
{
    NOTE(EOS_IntegratedPlatformOptionsContainer_Release);
    (void)container;
}

/* Must not be null (14034BF78). The options are not looked at. */
eos_handle EOS_Platform_Create(const void *options)
{
    NOTE(EOS_Platform_Create);
    (void)options;
    return &platform_object;
}

eos_handle EOS_Platform_GetAuthInterface(eos_handle platform)
{
    NOTE(EOS_Platform_GetAuthInterface);
    (void)platform;
    return &auth_object;
}

eos_handle EOS_Platform_GetConnectInterface(eos_handle platform)
{
    NOTE(EOS_Platform_GetConnectInterface);
    (void)platform;
    return &connect_object;
}

/* Must not be null (14022290B), although there is nothing behind it. */
eos_handle EOS_Platform_GetAntiCheatClientInterface(eos_handle platform)
{
    NOTE(EOS_Platform_GetAntiCheatClientInterface);
    (void)platform;
    return &anticheat_object;
}

/* ---- User ids ---------------------------------------------------------------------- */

eos_result EOS_ProductUserId_ToString(eos_handle user, char *out, int32_t *size)
{
    NOTE(EOS_ProductUserId_ToString);
    if (user != user_id || !out || !size) return EOS_R_INVALID_PARAMETERS;
    if (*size < (int32_t)sizeof(user_id)) return EOS_R_LIMIT_EXCEEDED;
    memcpy(out, user_id, sizeof(user_id));
    *size = (int32_t)sizeof(user_id);
    return EOS_R_SUCCESS;
}

/* There is one user, so every other text is nobody (null). */
eos_handle EOS_ProductUserId_FromString(const char *text)
{
    NOTE(EOS_ProductUserId_FromString);
    return text && text_equal(text, user_id) ? user_id : NULL;
}

eos_result EOS_EpicAccountId_ToString(eos_handle account, char *out, int32_t *size)
{
    NOTE(EOS_EpicAccountId_ToString);
    (void)account; (void)out; (void)size;
    return EOS_R_NOT_FOUND;
}

/* ---- Connect: the step with Steam ------------------------------------------------------ */

/* The options hold the player's Steam ticket; they are not looked at. Everybody
 * is "signed in" as the one user. Who may play is decided by the game's server,
 * which learns nothing from this. */
void EOS_Connect_Login(eos_handle connect, const void *options, void *client_data, eos_sign_in_fn done)
{
    NOTE(EOS_Connect_Login);
    (void)connect; (void)options;
    answer_later(done, client_data);
}

void EOS_Connect_CreateUser(eos_handle connect, const void *options, void *client_data, eos_sign_in_fn done)
{
    NOTE(EOS_Connect_CreateUser);
    (void)connect; (void)options;
    answer_later(done, client_data);
}

int32_t EOS_Connect_GetLoggedInUsersCount(eos_handle connect)
{
    NOTE(EOS_Connect_GetLoggedInUsersCount);
    (void)connect;
    return 0;
}

eos_handle EOS_Connect_GetLoggedInUserByIndex(eos_handle connect, int32_t index)
{
    NOTE(EOS_Connect_GetLoggedInUserByIndex);
    (void)connect; (void)index;
    return NULL;
}

int32_t EOS_Connect_GetLoginStatus(eos_handle connect, eos_handle user)
{
    NOTE(EOS_Connect_GetLoginStatus);
    (void)connect; (void)user;
    return 0;
}

/* Only Epic can sign such a token. There is none here. */
eos_result EOS_Connect_CopyIdToken(eos_handle connect, const void *options, void **out)
{
    NOTE(EOS_Connect_CopyIdToken);
    (void)connect; (void)options;
    if (out) *out = NULL;
    return EOS_R_NOT_CONFIGURED;
}

void EOS_Connect_IdToken_Release(void *token)
{
    NOTE(EOS_Connect_IdToken_Release);
    (void)token;
}

/* ---- Epic accounts: nobody is signed in, and nobody can be ------------------------------ */

int32_t EOS_Auth_GetLoggedInAccountsCount(eos_handle auth)
{
    NOTE(EOS_Auth_GetLoggedInAccountsCount);
    (void)auth;
    return 0;
}

eos_handle EOS_Auth_GetLoggedInAccountByIndex(eos_handle auth, int32_t index)
{
    NOTE(EOS_Auth_GetLoggedInAccountByIndex);
    (void)auth; (void)index;
    return NULL;
}

int32_t EOS_Auth_GetLoginStatus(eos_handle auth, eos_handle account)
{
    NOTE(EOS_Auth_GetLoginStatus);
    (void)auth; (void)account;
    return 0;
}

eos_result EOS_Auth_CopyUserAuthToken(eos_handle auth, const void *options, eos_handle account, void **out)
{
    NOTE(EOS_Auth_CopyUserAuthToken);
    (void)auth; (void)options; (void)account;
    if (out) *out = NULL;
    return EOS_R_NOT_CONFIGURED;
}

void EOS_Auth_Token_Release(void *token)
{
    NOTE(EOS_Auth_Token_Release);
    (void)token;
}

/* The next three would answer through a callback. The game only reaches them
 * from an Epic account sign-in, which it cannot start here; no answer is given. */
void EOS_Auth_LinkAccount(eos_handle auth, const void *options, void *client_data, eos_any_fn done)
{
    NOTE(EOS_Auth_LinkAccount);
    (void)auth; (void)options; (void)client_data; (void)done;
}

void EOS_Auth_Logout(eos_handle auth, const void *options, void *client_data, eos_any_fn done)
{
    NOTE(EOS_Auth_Logout);
    (void)auth; (void)options; (void)client_data; (void)done;
}

void EOS_Auth_DeletePersistentAuth(eos_handle auth, const void *options, void *client_data, eos_any_fn done)
{
    NOTE(EOS_Auth_DeletePersistentAuth);
    (void)auth; (void)options; (void)client_data; (void)done;
}

/* ---- Anti-cheat session: there is none ----------------------------------------------------- */

/* 0 means "not possible"; the game then begins no session (1402E11E7). */
uint64_t EOS_AntiCheatClient_AddNotifyMessageToServer(eos_handle anticheat, const void *options, void *client_data, eos_any_fn handler)
{
    NOTE(EOS_AntiCheatClient_AddNotifyMessageToServer);
    (void)anticheat; (void)options; (void)client_data; (void)handler;
    return 0;
}

void EOS_AntiCheatClient_RemoveNotifyMessageToServer(eos_handle anticheat, uint64_t id)
{
    NOTE(EOS_AntiCheatClient_RemoveNotifyMessageToServer);
    (void)anticheat; (void)id;
}

eos_result EOS_AntiCheatClient_BeginSession(eos_handle anticheat, const void *options)
{
    NOTE(EOS_AntiCheatClient_BeginSession);
    (void)anticheat; (void)options;
    return EOS_R_NOT_CONFIGURED;
}

eos_result EOS_AntiCheatClient_EndSession(eos_handle anticheat, const void *options)
{
    NOTE(EOS_AntiCheatClient_EndSession);
    (void)anticheat; (void)options;
    return EOS_R_SUCCESS;
}

/* Taken and dropped unread. */
eos_result EOS_AntiCheatClient_ReceiveMessageFromServer(eos_handle anticheat, const void *options)
{
    NOTE(EOS_AntiCheatClient_ReceiveMessageFromServer);
    (void)anticheat; (void)options;
    return EOS_R_SUCCESS;
}
