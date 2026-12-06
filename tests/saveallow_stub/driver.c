/* SAVEALLOW1 driver: the real save guard source (extracted by tests/test_saveallow1.py into guard.inc.c) compiled
   on the host against tiny Win32 shims.  Prints one line per case: "<verb> <path> -> PASS|BLOCK". */
#include <stdio.h>
#include <string.h>
#include <wchar.h>
#include <stdlib.h>
#include <strings.h>
typedef void *HANDLE; typedef unsigned long DWORD; typedef int BOOL; typedef const char *LPCSTR;
typedef const wchar_t *LPCWSTR; typedef void *LPSECURITY_ATTRIBUTES;
#define WINAPI
#define MAX_PATH 260
#define TRUE 1
#define GENERIC_WRITE 0x40000000UL
#define FILE_WRITE_DATA 2UL
#define FILE_APPEND_DATA 4UL
#define GENERIC_READ 0x80000000UL
#define ERROR_ACCESS_DENIED 5
#define CP_ACP 0
#define INVALID_HANDLE_VALUE ((HANDLE)-1)
#define _snwprintf swprintf
#define _wcsicmp wcscasecmp
static void SetLastError(int e) { (void)e; }
static int MultiByteToWideChar(int cp, int fl, const char *s, int n, wchar_t *w, int max) {
    (void)cp; (void)fl; (void)n; int i = 0;
    for (; s[i] && i < max - 1; i++) w[i] = (unsigned char)s[i];
    w[i] = 0; return i + 1;
}
static void logf_(const char *f, ...) { (void)f; }
#include "guard.inc.c"
static HANDLE pass_a(LPCSTR p, DWORD a, DWORD s, LPSECURITY_ATTRIBUTES sa, DWORD d, DWORD f, HANDLE t) { (void)p;(void)a;(void)s;(void)sa;(void)d;(void)f;(void)t; return (HANDLE)1; }
static HANDLE pass_w(LPCWSTR p, DWORD a, DWORD s, LPSECURITY_ATTRIBUTES sa, DWORD d, DWORD f, HANDLE t) { (void)p;(void)a;(void)s;(void)sa;(void)d;(void)f;(void)t; return (HANDLE)1; }
static void tryw(const char *tag, const char *path, DWORD acc) {
    wchar_t w[MAX_PATH]; MultiByteToWideChar(0, 0, path, -1, w, MAX_PATH);
    printf("%s W %s -> %s\n", tag, path, hkCreateFileW(w, acc, 0, 0, 0, 0, 0) == (HANDLE)1 ? "PASS" : "BLOCK");
    printf("%s A %s -> %s\n", tag, path, hkCreateFileA(path, acc, 0, 0, 0, 0, 0) == (HANDLE)1 ? "PASS" : "BLOCK");
}
int main(void) {
    oCreateFileA = pass_a; oCreateFileW = pass_w;
    char nm[24];
    printf("names:");
    const char *names[] = {"Save_010", "Save_019", "Save_015", "Save_009", "Save_002", "Save_001", "Save_020", "Save_01", "Save_0150", "save_015", "Save_01x", "", "Save_015.sav", "../Save_015", 0};
    for (int i = 0; names[i]; i++) printf(" %s=%d", names[i], save_allow_name_ok(names[i]));
    printf("\n");
    const char *ok = "C:\\Game\\SaveData/Save_015.sav";
    const char *other = "C:\\Game\\SaveData/Save_016.sav";
    const char *two = "C:\\Game\\SaveData/Save_002.sav";
    const char *cfg = "C:\\Game\\config.ini";
    const char *sub = "C:\\Game\\SaveData/Save_015.sav.tmp";
    const char *nest = "C:\\Game\\SaveData/x/Save_015.sav";
    const char *paths[] = {ok, other, two, cfg, sub, nest, 0};
    tryw("default", ok, GENERIC_WRITE);
    tryw("default-read", ok, GENERIC_READ);
    wcscpy(g_save_allow, L"Save_015");
    for (int i = 0; paths[i]; i++) tryw("allow15", paths[i], GENERIC_WRITE);
    tryw("allow15-append", ok, FILE_APPEND_DATA);
    wcscpy(g_save_allow, L"Save_002");     /* the command refuses this name; even if the buffer held it ... */
    tryw("buffer002", two, GENERIC_WRITE);
    g_save_allow[0] = 0;
    tryw("cleared", ok, GENERIC_WRITE);
    (void)nm;
    return 0;
}
