/* Steam 9460a6411699 only. Opt-in kit catalogue, never a replacement for the generic Hire wizard.
 * The menu entry and overlay are passive outside the Recruiter's top-level screen. Bank moves are requests only. */
#include "d5recruit.h"
#if defined(D5_BUILD_9460A6411699)
static void crect(int,int,int,int,COLORREF);
static void ctext(int,int,COLORREF,HFONT,const char *);
static void cimage(int,int,int,const unsigned char *,int);
static HFONT g_cfont, g_cfont_b;
static int rc_configured(void) {
    char path[MAX_PATH];
    return snprintf(path,sizeof path,"%sd5recruit.tsv",g_dir)<(int)sizeof path &&
        GetFileAttributesA(path)!=INVALID_FILE_ATTRIBUTES;
}
static RcList rc;
static int rc_here, rc_ready, rc_close, rc_letter, rc_confirm, rc_space, rc_box;
static int rc_actions, rc_bank_trial, rc_request, rc_loaded, rc_slot;
static unsigned int rc_sequence;
static unsigned long long rc_serial;
static char rc_note[152], rc_path[MAX_PATH], rc_ticket[MAX_PATH], rc_art_path[MAX_PATH];
static int rc_art_ok, rc_art_w, rc_art_row = -1;
static unsigned char rc_art_tile[256*256*4];
static unsigned char *rc_state(void) { return g_base + 0x4fccb00; } /* Steam SaveBlock RVA */
static unsigned char *rc_unit(int i) { return rc_state()+0x23b2b8+i*0x4750; }

static int rc_screen(void) {
    int n;
    const SMREC *s=sm_list(&n);
    for (int i=0;i<n;i++)
        if (s[i].vt==to_static((DWORD64)(g_base+0x98d0b8)) && s[i].state==0 &&
            readable(s[i].obj,0x87) && *(void **)s[i].obj==g_base+0x98d0b8 &&
            *(int *)(s[i].obj+0x14)==0 && !s[i].obj[0x84+2])
            return !s[i].obj[0x84] || s[i].obj[0x84]==2;
    return 0;
}

static int rc_refresh(void) {
    unsigned char *s=rc_state();
    return in_image(s,0x89b8c8) && rc_scan(&rc,s,&rc_space);
}
static int rc_bank_ok(void) { return rc_bank_trial && rc_loaded; }

/* Portrait art published beside the catalogue: magic, 64-byte revision, count, tile size, BGRA tiles.
 * A missing, stale or mismatched art file leaves the window text-only. */
static void rc_art_init(void) {
    rc_art_ok=0; rc_art_row=-1; rc_art_w=0;
    if (snprintf(rc_art_path,sizeof rc_art_path,"%sd5recruit.art",g_dir)>=(int)sizeof rc_art_path) return;
    FILE *f=fopen(rc_art_path,"rb");
    if (!f) return;
    unsigned char h[80];
    unsigned int count=0,tile=0;
    int ok=fread(h,1,80,f)==80 && !memcmp(h,"D5RA1\0\0\0",8) && !memcmp(h+8,rc.revision,64);
    if (ok) { memcpy(&count,h+72,4); memcpy(&tile,h+76,4); }
    if (ok && count==(unsigned)rc.n && tile>0 && tile<=256 && fseek(f,0,SEEK_END)==0) {
        long want=80L+(long)count*(long)tile*(long)tile*4L;
        ok=ftell(f)==want;
    } else ok=0;
    fclose(f);
    if (ok) { rc_art_ok=1; rc_art_w=(int)tile; }
    else logf_("Recruiter: portrait file missing or stale - text only");
}
static int rc_art_tile_for(int row) {
    if (!rc_art_ok || row<0 || row>=rc.n) return 0;
    if (rc_art_row==row) return 1;
    FILE *f=fopen(rc_art_path,"rb");
    if (!f) { rc_art_ok=0; return 0; }
    size_t n=(size_t)rc_art_w*(size_t)rc_art_w*4u;
    int ok=fseek(f,80L+(long)row*(long)n,SEEK_SET)==0 && fread(rc_art_tile,1,n,f)==n;
    fclose(f);
    if (!ok) { rc_art_ok=0; return 0; }
    rc_art_row=row;
    return 1;
}

static void rc_open(void) {
    if (!rc_refresh()) return;
    g_rc_open=1; rc_close=rc_box=rc_confirm=0;
    if (!rc_request) rc_note[0]=0;
}

/* ---- the Recruiter menu entry (Steam 9460a6411699): append a fourth option and open the window on it. */
/* offsets from the image base (the kit's translated build shifts the base, never these RVAs) */
#define RC_MENU_ENTER 0x651030u
#define RC_MENU_ADD 0x7703d0u
#define RC_MENU_NAV_A 0x6504e7u
#define RC_MENU_NAV_B 0x650548u
#define RC_MENU_PICK 0x6506c2u
#define RC_MENU_PICK_OK 0x6506c9u
#define RC_MENU_EPILOGUE 0x650675u
#define RC_MENU_HELP 0x650090u
#define RC_UI_PTR 0xbe41b8u
#define RC_COLOR_ON 0x1df56d4u   /* the available-row colour used by Hire/Dismiss/Explanation */
#define RC_HELP_TEXT 0x1c2cu
static void (*rc_orig_enter)(long long);
static void (*rc_orig_help)(long long);
static int rc_menu_hooked;
static void rc_menu_append(long long p) {
    (void)p;
    unsigned char *ui=*(unsigned char **)(g_base+RC_UI_PTR);
    if (!ui || !readable(ui,0x6960)) return;
    int *count=(int *)(ui+0x695c);
    if (*count!=3) return;
    unsigned int color=*(unsigned int *)(g_base+RC_COLOR_ON);
    void (*add)(void *,const char *,unsigned int,int)=(void (*)(void *,const char *,unsigned int,int))(g_base+RC_MENU_ADD);
    add(ui,"Imported Characters",color,0);
}
static void rc_menu_enter_c(long long p) {
    if (rc_orig_enter) rc_orig_enter(p);
    rc_menu_append(p);
}
static void rc_menu_help_c(long long p) {
    if (rc_orig_help) rc_orig_help(p);
    if (*(int *)(p+0x80)!=3) return;
    unsigned char *ui=*(unsigned char **)(g_base+RC_UI_PTR);
    if (!ui || !readable(ui,0x1d30)) return;
    const char *s="Choose an imported character.";
    size_t n=strlen(s)+1;
    if (n<=0x100) memcpy(ui+RC_HELP_TEXT,s,n);
    ui[RC_HELP_TEXT+0x100]=1;
}
static void rc_menu_pick_c(long long p) {
    (void)p;
    if (!rc_ready) return;
    rc_open();
    logf_("Recruiter: menu entry selected (open=%d)", (int)g_rc_open);
}
static void rc_menu_install(void) {
    if (rc_menu_hooked) return;
    rc_menu_hooked=1;
    unsigned char *pg=near_page();
    if (!pg) { logf_("Recruiter: no memory near the game for the menu hook"); return; }
    unsigned char *site_enter=g_base+RC_MENU_ENTER;
    unsigned char *site_pick=g_base+RC_MENU_PICK;
    unsigned char *s1=g_base+RC_MENU_NAV_A;
    unsigned char *s2=g_base+RC_MENU_NAV_B;
    static const unsigned char ENTER_ORIG[5]={0x48,0x89,0x5c,0x24,0x10};
    static const unsigned char PICK_ORIG[7]={0x48,0x63,0x8f,0x80,0,0,0};
    static const unsigned char LEA3[4]={0x45,0x8d,0x41,0x03};
    if (memcmp(site_enter,ENTER_ORIG,5) || memcmp(site_pick,PICK_ORIG,7) ||
        memcmp(s1,LEA3,4) || memcmp(s2,LEA3,4)) {
        logf_("Recruiter: menu code not as expected - no menu entry");
        return;
    }
    /* original enter, with its first instruction displaced into a trampoline */
    unsigned char *tramp=pg+0x540;
    memcpy(tramp,ENTER_ORIG,5);
    tramp[5]=0xe9;
    *(int *)(tramp+6)=(int)((g_base+RC_MENU_ENTER+5)-(tramp+10));
    rc_orig_enter=(void (*)(long long))tramp;
    unsigned char *stub=pg+0x500;
    int k=0;
    stub[k++]=0x51;                                             /* push rcx */
    stub[k++]=0x48; stub[k++]=0x83; stub[k++]=0xec; stub[k++]=0x20; /* sub rsp, 0x20 */
    stub[k++]=0x48; stub[k++]=0xb8; void *fn=(void *)rc_menu_enter_c; memcpy(stub+k,&fn,8); k+=8;
    stub[k++]=0xff; stub[k++]=0xd0;                             /* call rax */
    stub[k++]=0x48; stub[k++]=0x83; stub[k++]=0xc4; stub[k++]=0x20; /* add rsp, 0x20 */
    stub[k++]=0x59; stub[k++]=0xc3;                             /* pop rcx; ret */
    unsigned char j[7]={0xe9};
    *(int *)(j+1)=(int)(stub-(site_enter+5));
    write_code(to_static((DWORD64)site_enter),j,5);
    /* dispatch intercept: only the confirmed selection of row 3 opens the window */
    unsigned char *cave=pg+0x580;
    k=0;
    memcpy(cave+k,PICK_ORIG,7); k+=7;                           /* movsxd rcx, [rdi+0x80] */
    cave[k++]=0x83; cave[k++]=0xf9; cave[k++]=0x03;             /* cmp ecx, 3 */
    int jne=k; cave[k++]=0x0f; cave[k++]=0x85; k+=4;            /* jne back */
    cave[k++]=0x48; cave[k++]=0x89; cave[k++]=0xf9;             /* mov rcx, rdi */
    cave[k++]=0x48; cave[k++]=0xb8; void *fn2=(void *)rc_menu_pick_c; memcpy(cave+k,&fn2,8); k+=8;
    cave[k++]=0xff; cave[k++]=0xd0;                             /* call rax */
    cave[k++]=0xe9; *(int *)(cave+k)=(int)((g_base+RC_MENU_EPILOGUE)-(cave+k+4)); k+=4;
    *(int *)(cave+jne+2)=(int)((cave+k)-(cave+jne+6));
    cave[k++]=0xe9; *(int *)(cave+k)=(int)((g_base+RC_MENU_PICK_OK)-(cave+k+4)); k+=4;
    unsigned char pj[7]={0xe9};
    *(int *)(pj+1)=(int)(cave-(site_pick+5)); pj[5]=0x90; pj[6]=0x90;
    write_code(to_static((DWORD64)site_pick),pj,7);
    static const unsigned char LEA4[4]={0x45,0x8d,0x41,0x04};
    write_code(to_static((DWORD64)s1),LEA4,4);
    write_code(to_static((DWORD64)s2),LEA4,4);
    unsigned char *site_help=g_base+RC_MENU_HELP;
    static const unsigned char HELP_ORIG[5]={0x48,0x89,0x5c,0x24,0x08};
    if (!memcmp(site_help,HELP_ORIG,5)) {
        unsigned char *htramp=pg+0x640;
        memcpy(htramp,HELP_ORIG,5);
        htramp[5]=0xe9;
        *(int *)(htramp+6)=(int)((g_base+RC_MENU_HELP+5)-(htramp+10));
        rc_orig_help=(void (*)(long long))htramp;
        unsigned char *hstub=pg+0x600;
        k=0;
        hstub[k++]=0x51;
        hstub[k++]=0x48; hstub[k++]=0x83; hstub[k++]=0xec; hstub[k++]=0x20;
        hstub[k++]=0x48; hstub[k++]=0xb8; void *hfn=(void *)rc_menu_help_c; memcpy(hstub+k,&hfn,8); k+=8;
        hstub[k++]=0xff; hstub[k++]=0xd0;
        hstub[k++]=0x48; hstub[k++]=0x83; hstub[k++]=0xc4; hstub[k++]=0x20;
        hstub[k++]=0x59; hstub[k++]=0xc3;
        unsigned char hj[5]={0xe9};
        *(int *)(hj+1)=(int)(hstub-(site_help+5));
        write_code(to_static((DWORD64)site_help),hj,5);
    } else {
        logf_("Recruiter: menu description code not as expected - using default help text");
    }
    logf_("Recruiter: menu entry installed");
}

/* Each trial is bound to the exact disposable save and published catalogue. */
static char rc_expected[65];
static int rc_matches_file(const char *path,const char *expected) {
    unsigned char *raw=NULL;
    char hash[65];
    size_t size;
    if (!lc_read_file(path,&raw,&size,hash)) return 0;
    free(raw);
    return !strcmp(hash,expected);
}
static int rc_trial(void) {
    char path[MAX_PATH], table[65], db[65];
    int slot;
    if (snprintf(path,sizeof path,"%sd5recruit.trial",g_dir)>=(int)sizeof path) return 0;
    FILE *f=fopen(path,"rb");
    if (!f) return 0;
    int count=fscanf(f,"%d %64s %64s %64s",&slot,rc_expected,table,db);
    fclose(f);
    return count==4 && slot==rc_slot && strlen(rc_expected)==64 &&
           rc_matches_file(rc_path,table) &&
           snprintf(path,sizeof path,"%sData/Database/Database_0.dat",g_dir)<(int)sizeof path &&
           rc_matches_file(path,db);
}
static int rc_load_matches(void) {
    char path[MAX_PATH];
    const char *dir=(const char *)(uintptr_t)lc_va(LC_O_SAVEDIR);
    return dir && snprintf(path,sizeof path,"%s/Save_%03d.sav",dir,rc_slot)<(int)sizeof path &&
           rc_matches_file(path,rc_expected);
}

static int rc_init(void) {
    char ini[MAX_PATH];
    if (snprintf(ini,sizeof ini,"%sd5auto.ini",g_dir)>=(int)sizeof ini ||
        snprintf(rc_path,sizeof rc_path,"%sd5recruit.tsv",g_dir)>=(int)sizeof rc_path ||
        snprintf(rc_ticket,sizeof rc_ticket,"%sd5bank.request",g_dir)>=(int)sizeof rc_ticket) return 0;
    FILE *fp=fopen(rc_path,"rb");
    if (!fp) return 0;
    int ok=rc_parse(&rc,fp);
    fclose(fp);
    if (!ok) { logf_("Recruiter: invalid catalogue"); return 0; }
    /* Recruitment is on in normal play; harness sessions need the explicit remote opt-in.
     * Bank requests remain confined to a matched trial token and disposable test slot. */
    rc_slot=GetPrivateProfileIntA("recruiter","test_slot",0,ini);
    int remote_trial=GetPrivateProfileIntA("recruiter","remote_trial",0,ini);
    rc_actions=!g_remote || remote_trial;
    rc_bank_trial=rc_slot>=10 && rc_slot<=19 && (!g_remote || remote_trial) && rc_trial();
    rc_art_init();
    rc_menu_install();
    return 1;
}

/* Bind a request to exactly one successful manual save, after the learned companion tick.
 * Do not change a roster, grant ownership or write into SaveData from this path. */
static void rc_monitor(int loading, unsigned int slot, int ok) {
    if (!rc_ready || !rc_bank_trial || !g_lc) return;
    if (loading) {
        rc_loaded=ok && (int)slot==rc_slot && rc_load_matches();
        rc_request=0;
        rc_confirm=0;
    }
    unsigned int now=g_lc_saveseq;
    if (now==rc_sequence) return;
    unsigned int prev=rc_sequence;
    rc_sequence=now;
    if (lcu(g_lc_ev)!=(unsigned)rc_slot) rc_loaded=0;
    if (!rc_request) return;
    int req=rc_request;
    rc_request=0;
    if (now!=prev+1 || lcu(g_lc_ev)!=(unsigned)rc_slot || !rc_loaded ||
        !learn_guard_ok() || lcuv(g_lc_ev+4)!=now) goto failed;
    const char *dir=(const char *)(uintptr_t)lc_va(LC_O_SAVEDIR);
    char file[MAX_PATH],sha[65];
    unsigned char *raw=NULL;
    size_t length=0;
    if (!dir || snprintf(file,sizeof file,"%s/Save_%03u.sav",dir,rc_slot)>=(int)sizeof file ||
        !lc_read_file(file,&raw,&length,sha)) goto failed;
    int valid=lc_is_slot_file(raw,length);
    free(raw);
    if (!valid || lcuv(g_lc_ev+4)!=now) goto failed;
    RcRow *r=&rc.rows[abs(req)-1];
    char ticket[512];
    int n=snprintf(ticket,sizeof ticket,"%s %d %s %s %d %llu %s %u\n",rc.revision,rc_slot,sha,
                   req>0?"deposit":"withdraw",r->id,rc_serial,*r->bank?r->bank:"-",lcu(LC_O_USED));
    HANDLE h=CreateFileA(rc_ticket,GENERIC_WRITE,0,NULL,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,NULL);
    if (h==INVALID_HANDLE_VALUE) goto failed;
    DWORD done=0;
    int written=WriteFile(h,ticket,(DWORD)n,&done,NULL) && done==(DWORD)n && FlushFileBuffers(h);
    CloseHandle(h);
    if (!written) goto failed;
    strcpy(rc_note,"Bank request saved. Exit and finish in the kit.");
    return;
failed:
    strcpy(rc_note,"Bank cancelled. Save to the selected slot only.");
}

static int rc_action(RcRow *r) {
    if (!r || !rc_actions ||
        !rc_screen() || !rc_refresh() || r!=rc_selected(&rc) || rc_request ||
        GetFileAttributesA(rc_ticket)!=INVALID_FILE_ATTRIBUTES) return 0;
    if (r->state==RC_OWNED || r->state==RC_BANK) {
        if (!rc_bank_ok() || !g_lc || !learn_guard_ok() ||
            !rc_state()[0x87ce22+r->slot] || (r->state==RC_OWNED && *(short *)(rc_state()+0x5a7f9c)<=1) ||
            (r->state==RC_BANK && !rc_space) || (r->state==RC_OWNED && *r->bank)) return 0;
        rc_serial=r->state==RC_OWNED?*(unsigned long long *)(rc_unit(r->army_slot)+0x3060):0;
        rc_request=(int)(r-rc.rows+1)*(r->state==RC_OWNED?1:-1);
        snprintf(rc_note,sizeof rc_note,"Queued. Save to slot %d, then exit. Delete cancels.",rc_slot);
        return 1;
    }
    if (r->state!=RC_READY) return 0;
    if (!rc_join(&rc,r,rc_state(),(RcCreateUnit)(g_base+0x2ea3e0))) {
        rc_actions=0;
        strcpy(rc_note,"Unexpected roster result. Reload without saving.");
        return 1;
    }
    snprintf(rc_note,sizeof rc_note,"%.78s joined at Lv %d. Save to keep changes.",r->name,r->level);
    rc_refresh();
    return 1;
}

static int rc_key_down(int vk) {
    if (GetAsyncKeyState(vk)&0x8000) return 1;
    UINT sc=MapVirtualKeyA((UINT)vk,0)&0xff;
    if (!sc) return 0;
    return g_dik[sc] || g_dik[sc|0x80] || g_hold_dik[sc] || g_hold_dik[sc|0x80];
}
static WORD rc_stick_bits(SHORT lx,SHORT ly) {
    const int dz=12000;
    WORD b=0;
    if (ly>dz||ly<-dz) b|=ly>0?1:2;
    if (lx>dz||lx<-dz) b|=lx>0?8:4;
    return b;
}
static WORD rc_stick_edges(SHORT lx,SHORT ly) {
    static WORD old;
    static unsigned char hold[4];
    static const WORD bits[4]={1,2,4,8};
    WORD now=rc_stick_bits(lx,ly),out=0;
    for (int i=0;i<4;i++) {
        WORD b=bits[i];
        if (now&b) {
            if (!(old&b)) { out|=b; hold[i]=0; }
            else { if (hold[i]<255) hold[i]++; if (hold[i]>=14 && ((hold[i]-14)%8)==0) out|=b; }
        } else hold[i]=0;
    }
    old=now;
    return out;
}

static void rc_tick(void) {
    static int init, was[256];
    static WORD oldpad;
    if (!init) { init=1; rc_ready=rc_init(); }
    if (!rc_ready) return;
    rc_here=!g_cc_open && !g_menu_open && rc_screen();
    if (!rc_here) { g_rc_open=rc_close=rc_confirm=rc_box=0; return; }
    if (!game_focused()) return;
    SHORT lx,ly,rx,ry;
    pad_axes(&lx,&ly,&rx,&ry);
    WORD pad=pad_buttons(), edge=pad & ~oldpad;
    oldpad=pad;
    WORD dirs=edge | rc_stick_edges(lx,ly);
    int pressed[256]={0},any=0;
    for (int i=8;i<=VK_F10;i++) {
        int key=rc_key_down(i);
        pressed[i]=key && !was[i]; was[i]=key;
        any|=key;
    }
    if (rc_close) {
        if (!any && !pad) rc_close=g_rc_open=0;
        return;
    }
    if (!g_rc_open) {
        if (pressed[VK_F9]) rc_open();
        return;
    }
    int accept=pressed[VK_RETURN] || (edge&0x1000), cancel=pressed[VK_ESCAPE] || (edge&0x2000);
    int dx=(pressed[VK_RIGHT] || (dirs&8))-(pressed[VK_LEFT] || (dirs&4));
    int dy=(pressed[VK_DOWN] || (dirs&2))-(pressed[VK_UP] || (dirs&1));
    if (cancel || pressed[VK_F9]) {
        if (rc_box) rc_box=0;
        else if (rc_confirm) rc_confirm=0;
        else rc_close=1;
        return;
    }
    RcRow *r=rc_selected(&rc);
    if (rc_confirm) {
        if (accept) {
            int state=rc_confirm-1;
            rc_confirm=0;
            if (!rc_refresh() || r!=rc_selected(&rc) || !r || state!=r->state || !rc_action(r))
                strcpy(rc_note,"Selection changed or unavailable. Reopen to refresh.");
        }
        return;
    }
    if (pressed[VK_DELETE] && rc_request) {
        rc_request=0; strcpy(rc_note,"Pending Bank request cancelled."); return;
    }
    if (edge&0x8000) { rc_box=!rc_box; return; }
    size_t len=strlen(rc.query);
    int changed=0, letter=0;
    if (rc_box) {
        rc_letter=(rc_letter+dx+dy*9+36)%36;
        if (accept) letter="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"[rc_letter];
    } else {
        for (int i='0';i<='Z';i++) if (pressed[i] && (i<='9' || i>='A')) letter=i;
        if (pressed[VK_SPACE]) letter=' ';
        if (pressed[VK_TAB] || (edge&0x4000)) {rc.filter=(rc.filter+1)%5; changed=1;}
        if (dx) {rc.source=(rc.source+dx+6)%6; changed=1;}
        rc.at+=dy+RC_PAGE*((pressed[VK_NEXT] || (edge&512))-(pressed[VK_PRIOR] || (edge&256)));
        if (pressed[VK_HOME]) rc.at=0;
        if (pressed[VK_END]) rc.at=rc.matches-1;
        if (accept && r && rc.at>=0 && rc.at<rc.matches && rc_selected(&rc)==r && !changed) {
            if (!rc_actions) strcpy(rc_note,"Imported characters are disabled in this session.");
            else if (rc_request) strcpy(rc_note,"Save or cancel the pending Bank request first.");
            else if (r->state==RC_READY) rc_confirm=1;
            else if (r->state==RC_OWNED || r->state==RC_BANK) {
                if (rc_bank_ok()) rc_confirm=r->state+1;
                else if (rc_bank_trial) strcpy(rc_note,"Trial is bound to another save: load the configured test slot.");
                else strcpy(rc_note,"Character Bank moves use the Character Bank page in the kit.");
            } else strcpy(rc_note,"Check ownership, quest status and army capacity.");
            return;
        }
    }
    if (letter && len<sizeof rc.query-1) {
        rc.query[len]=(char)letter; rc.query[len+1]=0;changed=1;
    } else if ((pressed[VK_BACK] || (edge&0x20)) && len) {rc.query[len-1]=0;changed=1;}
    else if (pressed[VK_DELETE] || (edge&0x80)) {rc.query[0]=0;rc.filter=rc.source=0;changed=1;}
    if (changed) {rc.at=0;rc_note[0]=0;}
    rc_filter(&rc);
}

static void rc_paint(int w,int h,int row) {
    const COLORREF ink=RGB(246,243,255),muted=RGB(195,192,222),gold=RGB(255,214,119);
    int x=row/2, y=row/5;
    char text[256];
    crect(0,0,w,h,RGB(109,85,159));
    crect(2,2,w-2,h-2,RGB(26,21,48));
    if (!g_rc_open) return;
    int pw=row*8, lw=w-pw-x-row/3;
    if (lw<row*8) { pw=row*5; lw=w-pw-x-row/3; }
    if (lw<1) lw=w-2*x;
    snprintf(text,sizeof text,"IMPORTED CHARACTERS   %d matches   /   %d slots free",rc.matches,rc_space);
    ctext(x,y,gold,g_cfont_b,text);
    snprintf(text,sizeof text,"Find   %.32s_      < %s >      %s",rc.query,rc_sources[rc.source],rc_filters[rc.filter]);
    ctext(x,y+row,ink,g_cfont,text);
    int start=rc.at/RC_PAGE*RC_PAGE;
    if (!rc.matches) ctext(x,3*row,muted,g_cfont,"No matches. Delete / R3 resets filters.");
    int state_x=x+lw-row*6;
    if (state_x<x+row*14) state_x=x+row*14;
    for (int j=0;j<RC_PAGE && start+j<rc.matches;j++) {
        int i=start+j,top=(j+2)*row;
        RcRow *r=&rc.rows[rc.visible[i]];
        if (i==rc.at) crect(5,top,x+lw,top+row,RGB(84,57,134));
        ctext(x,top+y,muted,g_cfont,rc_sources[r->source]);
        snprintf(text,sizeof text,"%.32s",r->name);
        ctext(x+row*2,top+y,ink,i==rc.at?g_cfont_b:g_cfont,text);
        ctext(state_x,top+y,r->state==RC_READY?gold:muted,g_cfont,rc_states[r->state]);
    }
    RcRow *r=rc_selected(&rc);
    int x0=w-pw-x/2;
    if (x0<x+lw+x) x0=x+lw+x;
    if (x0+pw>w-2) x0=w-2-pw;
    crect(x0-2,2*row,x0,11*row,RGB(90,70,130));
    int size=row*31/5, px0=x0+(pw-size)/2, py0=2*row+row/5;
    if (r) {
        int ridx=(int)(r-rc.rows);
        if (rc_art_tile_for(ridx)) {
            crect(px0-3,py0-3,px0+size+3,py0+size+3,RGB(109,85,159));
            cimage(px0,py0,size,rc_art_tile,rc_art_w);
        } else {
            crect(px0,py0,px0+size,py0+size,RGB(42,36,68));
            ctext(px0+size/4,py0+size/2,RGB(70,60,100),g_cfont,"No portrait");
        }
        int ty=py0+size+row/4;
        snprintf(text,sizeof text,"%.34s",r->name);
        ctext(x0+row/5,ty,gold,g_cfont_b,text);
        snprintf(text,sizeof text,"#%d   Lv %d   %d outfits",r->id,
                 r->army_slot>=0?r->current_level:r->level,r->count);
        ctext(x0+row/5,ty+row*4/5,ink,g_cfont,text);
        snprintf(text,sizeof text,"%s   Quest %d",rc_sources[r->source],r->quest);
        ctext(x0+row/5,ty+row*8/5,muted,g_cfont,text);
        snprintf(text,sizeof text,"%.40s    #%d    Lv %d    %d outfits    Quest %d",r->name,r->id,
                 r->army_slot>=0?r->current_level:r->level,r->count,r->quest);
        ctext(x,11*row+y,gold,g_cfont,text);
    }
    if (rc_box) {
        int l=w/4;
        crect(l,3*row,w-l,9*row,RGB(42,36,68));
        for (int i=0;i<36;i++) {
            int a=l+x+(i%9)*(w/20), b=4*row+i/9*row;
            if (i==rc_letter) crect(a-3,b-3,a+row*2/3,b+row*3/4,RGB(99,64,151));
            text[0]="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"[i];text[1]=0;
            ctext(a,b,i==rc_letter?gold:ink,g_cfont_b,text);
        }
    }
    if (rc_confirm && r) {
        snprintf(text,sizeof text,"%s %.34s?   Enter/A confirms   Esc/B cancels",
            r->state==RC_OWNED?"Deposit":r->state==RC_BANK?"Withdraw":"Recruit",r->name);
        ctext(x,12*row+y,gold,g_cfont_b,text);
        ctext(x,13*row+y,ink,g_cfont,r->state==RC_READY?"Claims this recruit quest. Save to keep the unit.":
              "Save and exit to finish. Gear stays in the bag. Squad and group reset.");
    } else {
        const char *note=*rc_note?rc_note:
            !rc_actions?"Imported characters are disabled in this session.":
            rc_bank_ok()?"Trial actions are enabled for the loaded disposable save.":
                        "Select an Available character with Enter/A to recruit. Save to keep changes.";
        ctext(x,12*row+y,ink,g_cfont,note);
        ctext(x,13*row+y,muted,g_cfont,"Up-down select (D-pad/stick)   PgUp/PgDn or LB/RB   Enter/A choose   Esc/B back");
    }
}
#else
#define rc_here 0
#define rc_configured() 0
#define rc_tick() ((void)0)
#define rc_paint(w,h,row) ((void)0)
#define rc_monitor(a,b,c) ((void)0)
#endif
