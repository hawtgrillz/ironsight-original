/* SPDX-License-Identifier: AGPL-3.0-only */
/* Copyright (C) 2026 the contributors of this project, AGPL-3.0-only */
/*
 * The 36 functions which ironsight.exe imports from EOSSDK-Win64-Shipping.dll.
 *
 * This is not Epic's header and was not made from it. The names come from the
 * game's import table, the parameters and layouts from its machine code; the
 * places are listed in WHAT_THE_GAME_CALLS.md. Where the stand-in does not look
 * at something, the type is a plain "const void *": in particular the options
 * of EOS_Platform_Create (keys of the game's makers) and of EOS_Connect_Login
 * (the player's Steam ticket) are never read.
 */
#ifndef EOS_STANDIN_H
#define EOS_STANDIN_H

#include <stddef.h>
#include <stdint.h>

#ifdef EOS_STANDIN_BUILD
#define EOS_API __declspec(dllexport)
#else
#define EOS_API
#endif

typedef void *eos_handle;        /* points to something only the library knows */
typedef int32_t eos_result;      /* 0 = success, everything else = no */

/* Numbers other than 0 and 3 make no difference to the game. */
enum {
    EOS_R_SUCCESS            = 0,
    EOS_R_INVALID_PARAMETERS = 10,
    EOS_R_NOT_CONFIGURED     = 14,
    EOS_R_NOT_FOUND          = 18,
    EOS_R_LIMIT_EXCEEDED     = 22
};

/* The game gives room for 33 bytes (0x21, at 14034A0FF): 32 characters and a 0. */
#define EOS_USER_ID_TEXT_MAX 32

/* What the game's handler for a sign-in reads (14034A0C0, 14034B2A0). */
typedef struct {
    eos_result result;           /* +0x00 */
    void *client_data;           /* +0x08 the game's own pointer, untouched */
    eos_handle user;             /* +0x10 */
    eos_handle continuance;      /* +0x18 only read after result 3; always null here */
} eos_sign_in_info;

_Static_assert(offsetof(eos_sign_in_info, client_data) == 0x08, "layout differs from the game");
_Static_assert(offsetof(eos_sign_in_info, user) == 0x10, "layout differs from the game");
_Static_assert(offsetof(eos_sign_in_info, continuance) == 0x18, "layout differs from the game");
_Static_assert(sizeof(eos_sign_in_info) == 0x20, "layout differs from the game");

typedef void (*eos_sign_in_fn)(const eos_sign_in_info *);
typedef void (*eos_any_fn)(const void *);

/* Start and helpers */
EOS_API eos_result EOS_Initialize(const void *options);
EOS_API eos_result EOS_Logging_SetCallback(eos_any_fn callback);
EOS_API eos_result EOS_Logging_SetLogLevel(int32_t category, int32_t level);
EOS_API const char *EOS_EResult_ToString(eos_result result);
EOS_API int32_t EOS_EResult_IsOperationComplete(eos_result result);
EOS_API eos_result EOS_ByteArray_ToString(const uint8_t *bytes, uint32_t count, char *out, uint32_t *size);

/* Platform */
EOS_API eos_result EOS_IntegratedPlatform_CreateIntegratedPlatformOptionsContainer(const void *options, eos_handle *out);
EOS_API void EOS_IntegratedPlatformOptionsContainer_Release(eos_handle container);
EOS_API eos_handle EOS_Platform_Create(const void *options);
EOS_API void EOS_Platform_Tick(eos_handle platform);
EOS_API eos_handle EOS_Platform_GetAuthInterface(eos_handle platform);
EOS_API eos_handle EOS_Platform_GetConnectInterface(eos_handle platform);
EOS_API eos_handle EOS_Platform_GetAntiCheatClientInterface(eos_handle platform);

/* User ids */
EOS_API eos_result EOS_ProductUserId_ToString(eos_handle user, char *out, int32_t *size);
EOS_API eos_handle EOS_ProductUserId_FromString(const char *text);
EOS_API eos_result EOS_EpicAccountId_ToString(eos_handle account, char *out, int32_t *size);

/* Connect */
EOS_API void EOS_Connect_Login(eos_handle connect, const void *options, void *client_data, eos_sign_in_fn done);
EOS_API void EOS_Connect_CreateUser(eos_handle connect, const void *options, void *client_data, eos_sign_in_fn done);
EOS_API int32_t EOS_Connect_GetLoggedInUsersCount(eos_handle connect);
EOS_API eos_handle EOS_Connect_GetLoggedInUserByIndex(eos_handle connect, int32_t index);
EOS_API int32_t EOS_Connect_GetLoginStatus(eos_handle connect, eos_handle user);
EOS_API eos_result EOS_Connect_CopyIdToken(eos_handle connect, const void *options, void **out);
EOS_API void EOS_Connect_IdToken_Release(void *token);

/* Epic accounts */
EOS_API int32_t EOS_Auth_GetLoggedInAccountsCount(eos_handle auth);
EOS_API eos_handle EOS_Auth_GetLoggedInAccountByIndex(eos_handle auth, int32_t index);
EOS_API int32_t EOS_Auth_GetLoginStatus(eos_handle auth, eos_handle account);
EOS_API eos_result EOS_Auth_CopyUserAuthToken(eos_handle auth, const void *options, eos_handle account, void **out);
EOS_API void EOS_Auth_Token_Release(void *token);
EOS_API void EOS_Auth_LinkAccount(eos_handle auth, const void *options, void *client_data, eos_any_fn done);
EOS_API void EOS_Auth_Logout(eos_handle auth, const void *options, void *client_data, eos_any_fn done);
EOS_API void EOS_Auth_DeletePersistentAuth(eos_handle auth, const void *options, void *client_data, eos_any_fn done);

/* Anti-cheat session (there is none) */
EOS_API uint64_t EOS_AntiCheatClient_AddNotifyMessageToServer(eos_handle anticheat, const void *options, void *client_data, eos_any_fn handler);
EOS_API void EOS_AntiCheatClient_RemoveNotifyMessageToServer(eos_handle anticheat, uint64_t id);
EOS_API eos_result EOS_AntiCheatClient_BeginSession(eos_handle anticheat, const void *options);
EOS_API eos_result EOS_AntiCheatClient_EndSession(eos_handle anticheat, const void *options);
EOS_API eos_result EOS_AntiCheatClient_ReceiveMessageFromServer(eos_handle anticheat, const void *options);

/* The same 36 names as a list, for the log and for the test program. */
#define EOS_ALL_FUNCTIONS(X) \
    X(EOS_Initialize) X(EOS_Logging_SetCallback) X(EOS_Logging_SetLogLevel) \
    X(EOS_EResult_ToString) X(EOS_EResult_IsOperationComplete) X(EOS_ByteArray_ToString) \
    X(EOS_IntegratedPlatform_CreateIntegratedPlatformOptionsContainer) \
    X(EOS_IntegratedPlatformOptionsContainer_Release) X(EOS_Platform_Create) X(EOS_Platform_Tick) \
    X(EOS_Platform_GetAuthInterface) X(EOS_Platform_GetConnectInterface) \
    X(EOS_Platform_GetAntiCheatClientInterface) X(EOS_ProductUserId_ToString) \
    X(EOS_ProductUserId_FromString) X(EOS_EpicAccountId_ToString) X(EOS_Connect_Login) \
    X(EOS_Connect_CreateUser) X(EOS_Connect_GetLoggedInUsersCount) \
    X(EOS_Connect_GetLoggedInUserByIndex) X(EOS_Connect_GetLoginStatus) X(EOS_Connect_CopyIdToken) \
    X(EOS_Connect_IdToken_Release) X(EOS_Auth_GetLoggedInAccountsCount) \
    X(EOS_Auth_GetLoggedInAccountByIndex) X(EOS_Auth_GetLoginStatus) X(EOS_Auth_CopyUserAuthToken) \
    X(EOS_Auth_Token_Release) X(EOS_Auth_LinkAccount) X(EOS_Auth_Logout) \
    X(EOS_Auth_DeletePersistentAuth) X(EOS_AntiCheatClient_AddNotifyMessageToServer) \
    X(EOS_AntiCheatClient_RemoveNotifyMessageToServer) X(EOS_AntiCheatClient_BeginSession) \
    X(EOS_AntiCheatClient_EndSession) X(EOS_AntiCheatClient_ReceiveMessageFromServer)

#endif
