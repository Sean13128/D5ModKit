/* SNDREC1 driver: the real rec_sound_mgr source (cut out by tests/test_sndrec1.py into snd.inc.c) compiled on the host
   against a fake SE manager with known slots.  argv[1] = output file, argv[2] = "off" writes nothing (no file open). */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
typedef long LONG; typedef unsigned long long SIZE_T_;
#define SIZE_T size_t
static int readable(const void *p, SIZE_T n) { (void)n; return p != 0; }
#include "snd.inc.c"
static unsigned char mgr[0x820];
static unsigned char obj[8][0x40];
static void chan(int slot, int o, unsigned id, float vol, unsigned mode, unsigned state) {
    unsigned char *s = obj[o] + 0x10;                       /* slot = object + 0x10 */
    memset(obj[o], 0, 0x40);
    memcpy(s + 0x10, &id, 4); memcpy(s + 0x14, &vol, 4); memcpy(s + 0x20, &mode, 4); memcpy(s + 0x24, &state, 4);
    unsigned char *p = s; memcpy(mgr + 0x10 + (size_t)slot * 0x10, &p, sizeof p);
}
int main(int argc, char **argv) {
    FILE *f = fopen(argv[1], "wb");
    int off = argc > 2 && !strcmp(argv[2], "off");
    chan(0, 0, 2046, 1.0f, 0, 2);
    chan(3, 1, 2082, 0.5f, 0, 1);
    chan(7, 2, 0x14098aeb, 0.0f, 0, 2);                     /* stale: id is half a pointer -> dropped */
    chan(126, 3, 30, 0.25f, 1, 2);
    if (!off) { rec_sound_mgr(f, 5, mgr); rec_sound_mgr(f, 6, 0); }   /* second frame: no manager -> n = 0 */
    fclose(f);
    return 0;
}
