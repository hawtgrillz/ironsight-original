/* SPDX-License-Identifier: AGPL-3.0-only */
/* Copyright (C) 2026 the contributors of this project, AGPL-3.0-only */
/*
 * Test program for the EOS stand-in, for a real Windows PC.
 *
 * Put test_standin.exe and EOSSDK-Win64-Shipping.dll together into an empty
 * folder, open a console window there and start test_standin.exe. It calls the
 * library in the order the game does and prints OK or FAIL for each point. The
 * exit code is the number of failures. For a moment it makes log files in the
 * temp folder and deletes them again.
 */
#define WIN32_LEAN_AND_MEAN
#define PSAPI_VERSION 2
#include <windows.h>
#include <psapi.h>
#include <stdio.h>
#include <string.h>
#include "eos_standin.h"

static int failures;

static void check(int good, const char *what)
{
    printf("%s  %s\n", good ? "OK  " : "FAIL", what);
    if (!good) failures++;
}

/* The functions are fetched by name, as Windows does it for the game. */
#define DECLARE(name) static __typeof__(&name) p_##name;
EOS_ALL_FUNCTIONS(DECLARE)

static HMODULE dll;

static int load(void)
{
    static wchar_t path[32768];
    int missing = 0;
    DWORD n = GetModuleFileNameW(NULL, path, 32000);
    while (n && path[n - 1] != L'\\') n--;
    wcscpy(path + n, L"EOSSDK-Win64-Shipping.dll");
    dll = LoadLibraryW(path);
    if (!dll) { printf("      Windows error %lu\n", GetLastError()); return 0; }
#define FETCH(name) p_##name = (__typeof__(&name))(void *)GetProcAddress(dll, #name); \
    if (!p_##name) { printf("      missing: %s\n", #name); missing++; }
    EOS_ALL_FUNCTIONS(FETCH)
    return missing == 0;
}

static int is_loaded(void) { return GetModuleHandleW(L"EOSSDK-Win64-Shipping.dll") != NULL; }

/* ---- The game's start and its step with Steam ---- */

static int never_calls;
static void on_never(const void *info) { (void)info; never_calls++; }

static eos_handle platform, auth, connect, anticheat;

static void start_like_the_game(void)
{
    char options[0x90] = { 0 };     /* larger than any options the game passes */
    eos_handle container = NULL;
    check(p_EOS_Initialize(options) == 0, "must: EOS_Initialize gives 0");
    check(p_EOS_Logging_SetCallback(on_never) == 0, "must: EOS_Logging_SetCallback gives 0");
    check(p_EOS_Logging_SetLogLevel(0x7fffffff, 500) == 0, "EOS_Logging_SetLogLevel gives 0");
    check(p_EOS_IntegratedPlatform_CreateIntegratedPlatformOptionsContainer(options, &container) == 0 && !container, "container: 0, and nothing to release");
    platform = p_EOS_Platform_Create(options);
    check(platform != NULL, "must: EOS_Platform_Create is not null");
    auth = p_EOS_Platform_GetAuthInterface(platform);
    connect = p_EOS_Platform_GetConnectInterface(platform);
    anticheat = p_EOS_Platform_GetAntiCheatClientInterface(platform);
    check(auth && connect, "the two sign-in interfaces are not null");
    check(anticheat != NULL, "must: the anti-cheat interface is not null");
}

static int answers;
static eos_sign_in_info answer_1, answer_2;

static void on_sign_in(const eos_sign_in_info *info)
{
    answers++;
    if (answers == 1) answer_1 = *info; else answer_2 = *info;
}

/* Asks again each time it is answered. */
static void on_sign_in_again(const eos_sign_in_info *info)
{
    answers++;
    p_EOS_Connect_Login(connect, NULL, info->client_data, on_sign_in_again);
}

#define TICKET "5EC4E7715EC4E7715EC4E771"

static void steam_step(void)
{
    struct { int64_t version; const char *token; int64_t type; } credentials = { 1, TICKET, 18 };
    struct { int64_t version; const void *credentials; void *user_info; } options = { 2, &credentials, NULL };
    int mine = 0, other = 0;
    char id[33];
    int32_t size = sizeof(id);

    answers = 0;
    p_EOS_Connect_Login(connect, &options, &mine, on_sign_in);
    check(answers == 0, "sign-in: no answer during the call");
    p_EOS_Platform_Tick(platform);
    check(answers == 1, "sign-in: the answer comes with the tick");
    p_EOS_Platform_Tick(platform);
    check(answers == 1, "sign-in: and only once");
    check(answer_1.result == 0 && answer_1.client_data == &mine && answer_1.user && !answer_1.continuance, "sign-in: success, own pointer back, a user");

    memset(id, 'x', sizeof(id));
    check(p_EOS_ProductUserId_ToString(answer_1.user, id, &size) == 0 && memchr(id, 0, sizeof(id))
          && strlen(id) > 0 && size == (int32_t)strlen(id) + 1, "user id: at most 32 characters");
    check(p_EOS_ProductUserId_FromString(id) == answer_1.user, "user id: the text gives the same user again");
    size = (int32_t)strlen(id);
    char small[33] = "untouched";
    check(p_EOS_ProductUserId_ToString(answer_1.user, small, &size) != 0 && !strcmp(small, "untouched"), "user id: too little room is refused");

    answers = 0;
    p_EOS_Connect_Login(connect, &options, &mine, on_sign_in);
    p_EOS_Connect_CreateUser(connect, &options, &other, on_sign_in);
    p_EOS_Platform_Tick(platform);
    check(answers == 2 && answer_1.client_data == &mine && answer_2.client_data == &other, "two requests before one tick: two answers in order");

    answers = 0;
    p_EOS_Connect_Login(connect, &options, &mine, on_sign_in_again);
    for (int i = 0; i < 5; i++) p_EOS_Platform_Tick(platform);
    check(answers == 5, "a request from inside an answer waits for the next tick");
}

static void bytes_to_text(void)
{
    static uint8_t bytes[1024];
    static char text[2050];
    static const uint32_t counts[] = { 0, 1, 1024 };
    for (int i = 0; i < 1024; i++) bytes[i] = (uint8_t)(i * 7 + 0xAB);
    for (int c = 0; c < 3; c++) {
        uint32_t count = counts[c], room = 2 * count + 1, size = room;
        int good;
        memset(text, '#', sizeof(text));
        good = p_EOS_ByteArray_ToString(bytes, count, text, &size) == 0 && size == room && text[room] == '#' && strlen(text) == 2 * count;
        for (uint32_t i = 0; i < count && good; i++) {
            char two[3];
            sprintf(two, "%02X", bytes[i]);
            good = !memcmp(two, text + 2 * i, 2);
        }
        size = room - 1;
        memset(text, '#', sizeof(text));
        good = good && p_EOS_ByteArray_ToString(bytes, count, text, &size) != 0 && text[0] == '#' && text[room] == '#';
        printf("      %u bytes\n", (unsigned)count);
        check(good, "bytes to text: exact room works, one less is refused");
    }
    uint32_t size = 100;
    check(p_EOS_ByteArray_ToString(NULL, 1, text, &size) && p_EOS_ByteArray_ToString(bytes, 1, NULL, &size)
          && p_EOS_ByteArray_ToString(bytes, 1, text, NULL), "bytes to text: null is refused");
}

/* ---- What must not happen ---- */

static void no_session(void)
{
    void *token = &failures;
    int mine = 0;
    check(p_EOS_Connect_CopyIdToken(connect, "", &token) != 0 && !token, "there is no id token");
    check(p_EOS_AntiCheatClient_AddNotifyMessageToServer(anticheat, "", &mine, on_never) == 0, "anti-cheat: no message handler is taken");
    check(p_EOS_AntiCheatClient_BeginSession(anticheat, "") != 0, "anti-cheat: no session begins");
    check(p_EOS_AntiCheatClient_ReceiveMessageFromServer(anticheat, "") == 0 && p_EOS_AntiCheatClient_EndSession(anticheat, "") == 0, "anti-cheat: message and end are ignored");
    p_EOS_AntiCheatClient_RemoveNotifyMessageToServer(anticheat, 0);
    token = &failures;
    check(p_EOS_Auth_CopyUserAuthToken(auth, "", NULL, &token) != 0 && !token, "there is no Epic token");
    p_EOS_Auth_LinkAccount(auth, "", &mine, on_never);
    p_EOS_Auth_Logout(auth, "", &mine, on_never);
    p_EOS_Auth_DeletePersistentAuth(auth, "", &mine, on_never);
    p_EOS_Platform_Tick(platform);
    check(p_EOS_Connect_GetLoggedInUsersCount(connect) == 0 && !p_EOS_Connect_GetLoggedInUserByIndex(connect, 0)
          && p_EOS_Connect_GetLoginStatus(connect, NULL) == 0 && p_EOS_Auth_GetLoggedInAccountsCount(auth) == 0
          && !p_EOS_Auth_GetLoggedInAccountByIndex(auth, 0) && p_EOS_Auth_GetLoginStatus(auth, NULL) == 0, "nobody is listed as signed in");
    check(p_EOS_EResult_ToString(0) && p_EOS_EResult_ToString(3) && p_EOS_EResult_ToString(-1) && p_EOS_EResult_IsOperationComplete(3) == 1, "every result has a text");
    check(never_calls == 0, "none of the unused callbacks was called");
}

static void null_everywhere(void)
{
    p_EOS_Initialize(NULL); p_EOS_Logging_SetCallback(NULL); p_EOS_Logging_SetLogLevel(0, 0);
    p_EOS_EResult_ToString(0); p_EOS_EResult_IsOperationComplete(0); p_EOS_ByteArray_ToString(NULL, 0, NULL, NULL);
    p_EOS_IntegratedPlatform_CreateIntegratedPlatformOptionsContainer(NULL, NULL);
    p_EOS_IntegratedPlatformOptionsContainer_Release(NULL); p_EOS_Platform_Create(NULL); p_EOS_Platform_Tick(NULL);
    p_EOS_Platform_GetAuthInterface(NULL); p_EOS_Platform_GetConnectInterface(NULL); p_EOS_Platform_GetAntiCheatClientInterface(NULL);
    p_EOS_ProductUserId_ToString(NULL, NULL, NULL); p_EOS_ProductUserId_FromString(NULL); p_EOS_EpicAccountId_ToString(NULL, NULL, NULL);
    p_EOS_Connect_Login(NULL, NULL, NULL, NULL); p_EOS_Connect_CreateUser(NULL, NULL, NULL, NULL);
    p_EOS_Connect_GetLoggedInUsersCount(NULL); p_EOS_Connect_GetLoggedInUserByIndex(NULL, 0); p_EOS_Connect_GetLoginStatus(NULL, NULL);
    p_EOS_Connect_CopyIdToken(NULL, NULL, NULL); p_EOS_Connect_IdToken_Release(NULL);
    p_EOS_Auth_GetLoggedInAccountsCount(NULL); p_EOS_Auth_GetLoggedInAccountByIndex(NULL, 0); p_EOS_Auth_GetLoginStatus(NULL, NULL);
    p_EOS_Auth_CopyUserAuthToken(NULL, NULL, NULL, NULL); p_EOS_Auth_Token_Release(NULL);
    p_EOS_Auth_LinkAccount(NULL, NULL, NULL, NULL); p_EOS_Auth_Logout(NULL, NULL, NULL, NULL); p_EOS_Auth_DeletePersistentAuth(NULL, NULL, NULL, NULL);
    p_EOS_AntiCheatClient_AddNotifyMessageToServer(NULL, NULL, NULL, NULL); p_EOS_AntiCheatClient_RemoveNotifyMessageToServer(NULL, 0);
    p_EOS_AntiCheatClient_BeginSession(NULL, NULL); p_EOS_AntiCheatClient_EndSession(NULL, NULL); p_EOS_AntiCheatClient_ReceiveMessageFromServer(NULL, NULL);
    p_EOS_Platform_Tick(NULL);
    check(1, "null for every pointer in all 36 functions: no crash");
}

static SIZE_T memory_used(void)
{
    PROCESS_MEMORY_COUNTERS_EX m = { .cb = sizeof(m) };
    GetProcessMemoryInfo(GetCurrentProcess(), (PROCESS_MEMORY_COUNTERS *)&m, sizeof(m));
    return m.PrivateUsage;
}

static void many_ticks(void)
{
    LARGE_INTEGER a, b, f;
    SIZE_T before = memory_used();
    double ns;
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&a);
    for (int i = 0; i < 10000000; i++) p_EOS_Platform_Tick(platform);
    QueryPerformanceCounter(&b);
    ns = (double)(b.QuadPart - a.QuadPart) * 1e9 / (double)f.QuadPart / 1e7;
    printf("      %.1f nanoseconds per tick\n", ns);
    check(ns < 500, "10 million ticks: well under a microsecond each");
    check(memory_used() <= before + 1024 * 1024, "10 million ticks: memory does not grow");
}

/* ---- The log ---- */

static char log_text[65536];

static int read_log(const wchar_t *path)
{
    DWORD size = 0;
    HANDLE f = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
    log_text[0] = 0;
    if (f == INVALID_HANDLE_VALUE) return 0;
    ReadFile(f, log_text, sizeof(log_text) - 1, &size, NULL);
    log_text[size] = 0;
    CloseHandle(f);
    return 1;
}

static int times_in_log(const char *what)
{
    int n = 0;
    for (const char *p = log_text; (p = strstr(p, what)) != NULL; p++) n++;
    return n;
}

/* Stands for the game's own handling of errors: continues after ours. */
static LONG CALLBACK carry_on(EXCEPTION_POINTERS *e)
{
    if (e->ExceptionRecord->ExceptionCode == EXCEPTION_ILLEGAL_INSTRUCTION) {
        e->ContextRecord->Rip += 2;             /* behind the two bytes of "ud2" */
        return EXCEPTION_CONTINUE_EXECUTION;
    }
    if (e->ExceptionRecord->ExceptionCode == EXCEPTION_ACCESS_VIOLATION
        || e->ExceptionRecord->ExceptionCode == 0xE0001234) return EXCEPTION_CONTINUE_EXECUTION;
    return EXCEPTION_CONTINUE_SEARCH;
}

static void with_log(const wchar_t *folder)
{
    wchar_t path[MAX_PATH + 64];
    PVOID handler;

    swprintf(path, MAX_PATH + 64, L"%lseos standin \u0442\u0435\u0441\u0442 \u00e9 %lu.txt", folder, GetCurrentProcessId());
    DeleteFileW(path);
    SetEnvironmentVariableW(L"IRONSIGHT_EOS_LOG", path);
    check(load(), "log: the library loads again");
    if (!dll) return;
    check(!read_log(path), "log: loading alone writes nothing");
    start_like_the_game();
    steam_step();
    for (int i = 0; i < 1000; i++) p_EOS_Platform_Tick(platform);
    check(read_log(path), "log: a file name with letters outside ASCII works");
    check(strstr(log_text, "stand-in 1.0") && strstr(log_text, "no EasyAntiCheat"), "log: name, version and what it is not");
    check(times_in_log("EOS_Platform_Tick") == 1 && times_in_log("EOS_Connect_Login") == 1, "log: one line per function, not per call");
    check(times_in_log(TICKET) == 0, "log: the ticket is not in it");

    handler = AddVectoredExceptionHandler(0, carry_on);
    __asm__ volatile("ud2");
    RaiseException(0xE0001234, 0, 0, NULL);     /* a kind that is not to be noted */
    for (int i = 0; i < 24; i++) RaiseException(EXCEPTION_ACCESS_VIOLATION, 0, 0, NULL);
    SetLastError(1234);
    RaiseException(EXCEPTION_ACCESS_VIOLATION, 0, 0, NULL);
    RemoveVectoredExceptionHandler(handler);
    read_log(path);
    check(times_in_log("crash#1 code=C000001D at=test_standin.exe+") == 1, "log: crash line names program and place");
    check(times_in_log("crash#") == 20 && times_in_log("code=C0000005") == 19, "log: at most 20 crash lines, only the wanted kinds");
    printf("---- the log ----\n%s-----------------\n", log_text);

    FreeLibrary(dll);
    check(!is_loaded(), "log: the library unloads");
    handler = AddVectoredExceptionHandler(0, carry_on);
    RaiseException(EXCEPTION_ACCESS_VIOLATION, 0, 0, NULL);
    RemoveVectoredExceptionHandler(handler);
    check(1, "log: an error after unloading does no harm");
    check(DeleteFileW(path), "log: the file is closed and can be deleted");

    swprintf(path, MAX_PATH + 64, L"%lsno such folder %lu\\log.txt", folder, GetCurrentProcessId());
    SetEnvironmentVariableW(L"IRONSIGHT_EOS_LOG", path);
    if (load()) {
        check(p_EOS_Initialize("") == 0 && p_EOS_Platform_Create("") != NULL, "log: a folder that does not exist does no harm");
        FreeLibrary(dll);
    }
    SetEnvironmentVariableW(L"IRONSIGHT_EOS_LOG", NULL);
}

int main(void)
{
    static wchar_t folder[MAX_PATH + 1];
    setvbuf(stdout, NULL, _IONBF, 0);           /* the last line stays visible if something crashes */
    SetEnvironmentVariableW(L"IRONSIGHT_EOS_LOG", NULL);

    check(load(), "the library loads and has all 36 functions");
    if (!dll) return 1;
    FreeLibrary(dll);
    check(!is_loaded(), "it unloads without having been used");
    if (!load()) return 1;

    start_like_the_game();
    steam_step();
    bytes_to_text();
    no_session();
    null_everywhere();
    p_EOS_Connect_Login(connect, NULL, NULL, on_sign_in);
    p_EOS_Platform_Tick(platform);
    many_ticks();
    FreeLibrary(dll);
    check(!is_loaded(), "it unloads after use");

    if (GetTempPathW(MAX_PATH, folder)) with_log(folder);

    printf("\n%s (%d failed)\n", failures ? "SOMETHING FAILED" : "ALL OK", failures);
    return failures;
}
