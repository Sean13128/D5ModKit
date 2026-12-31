/* Imported unique catalogue. Pure model shared with the offline fixture tests. */
#include <ctype.h>
#include <string.h>
#include <stdlib.h>
#include <stdio.h>

enum { RC_MAX = 1024, RC_PAGE = 9, RC_FORMS = 64 };
enum { RC_READY, RC_OWNED, RC_RESERVE, RC_COMPLETE, RC_PENDING, RC_LOCKED, RC_FULL, RC_BANK };
static const char *rc_states[] = {"Available", "In army", "Reserve", "Claimed", "Quest active",
                                 "Clear stage 101", "Army full", "In Bank"};
static const char *rc_sources[] = {"All games", "D1C", "D4", "DD2", "DRPG", "Other"};
static const char *rc_filters[] = {"All", "Available", "Owned", "Bank", "Unavailable"};
typedef struct {
    int id, quest, slot, source, level, form[RC_FORMS], count, state, army_slot, current_level;
    char name[96], terms[1536], bank[33];
} RcRow;
typedef struct {
    RcRow rows[RC_MAX];
    int n, visible[RC_MAX], matches, at, source, filter;
    char query[49], revision[65];
} RcList;

static int rc_num(const char *s, int lo, int hi) {
    char *end;
    long n = strtol(s, &end, 10);
    return end == s || *end || n < lo || n > hi ? -1 : (int)n;
}
static int rc_owns(const RcRow *r, int cls) {
    if (cls == r->id) return 1;
    for (int j = 0; j < r->count; j++) if (r->form[j] == cls) return 1;
    return 0;
}
static int rc_parse(RcList *model, FILE *fp) {
    char buf[2400];
    model->n = 0;
    if (!fgets(buf,sizeof buf,fp) || strncmp(buf,"D5RC1\t",6)) return 0;
    buf[strcspn(buf,"\r\n")] = 0;
    if (strlen(buf+6)!=64 || strspn(buf+6,"0123456789abcdef")!=64) return 0;
    strcpy(model->revision,buf+6);
    while (fgets(buf,sizeof buf,fp)) {
        if (!strchr(buf,'\n') || model->n >= RC_MAX) return 0;
        buf[strcspn(buf,"\r\n")] = 0;
        char *p = buf, *v[9];
        for (int j=0; j<9; j++) {
            v[j]=p;
            char *tab=strchr(p,'\t');
            if (j==8) { if (tab) return 0; break; }
            if (!tab) return 0;
            *tab=0; p=tab+1;
        }
        RcRow *r=&model->rows[model->n];
        memset(r,0,sizeof *r);
        r->id=rc_num(v[0],1,32767); r->quest=rc_num(v[1],6,65535);
        r->slot=rc_num(v[2],0,1023); r->source=rc_num(v[3],1,5); r->level=rc_num(v[4],100,100);
        if (r->id<1 || r->quest<0 || r->slot<0 || r->source<0 || r->level<0 ||
            !*v[5] || strlen(v[5])>=sizeof r->name || strlen(v[6])>=sizeof r->terms ||
            (*v[8] && (strlen(v[8])!=32 || strspn(v[8],"0123456789abcdef")!=32))) return 0;
        strcpy(r->name,v[5]); strcpy(r->terms,v[6]); strcpy(r->bank,v[8]);
        p=v[7];
        while (*p) {
            char *next=strchr(p,',');
            if (next) *next++=0;
            int cls=rc_num(p,1,32767);
            if (cls<1 || rc_owns(r,cls) || r->count==RC_FORMS) return 0;
            r->form[r->count++]=cls;
            if (!next) break;
            p=next;
        }
        for (int i=0; i<model->n; i++) {
            RcRow *a=&model->rows[i];
            if (a->quest==r->quest || a->slot==r->slot || rc_owns(a,r->id)) return 0;
            for (int j=0;j<r->count;j++) if (rc_owns(a,r->form[j])) return 0;
        }
        model->n++;
    }
    return !ferror(fp) && model->n>0;
}
static int rc_match(const char *terms,const char *query) {
    char word[49]; int n=0;
    for (;;) {
        unsigned char ch=(unsigned char)*query++;
        if (!ch || ch==' ') {
            word[n]=0;
            if (n && !strstr(terms,word)) return 0;
            if (!ch) return 1;
            n=0;
        } else if (n<48) word[n++]=(char)tolower(ch);
    }
}
static void rc_filter(RcList *m) {
    m->matches=0;
    for (int i=0;i<m->n;i++) {
        RcRow *r=&m->rows[i];
        if (m->source && m->source!=r->source) continue;
        int group=r->state==RC_READY?1:r->state==RC_OWNED||r->state==RC_RESERVE?2:r->state==RC_BANK?3:4;
        if (m->filter && m->filter!=group) continue;
        if (rc_match(r->terms,m->query)) m->visible[m->matches++]=i;
    }
    if (m->at>=m->matches) m->at=m->matches-1;
    if (m->at<0) m->at=0;
}
static RcRow *rc_selected(RcList *m) {
    return m->at>=0 && m->at<m->matches?&m->rows[m->visible[m->at]]:NULL;
}


/* Steam SaveBlock layout, mirrored in savegame.py. */
static unsigned char *rc_record(unsigned char *s,int i) { return s+0x23b2b8+i*0x4750; }
static int rc_scan(RcList *m,unsigned char *s,int *space) {
    int army=*(short *)(s+0x5a7f9c),reserve=*(short *)(s+0x5a7f9e);
    if (army<1 || reserve<0 || army+reserve>128) return 0;
    int clear=0;
    for (int i=0;i<400;i++) {
        unsigned char *stage=s+0x4767d8+i*128;
        if (stage[40] && *(unsigned *)stage==101 && *(unsigned short *)(stage+4)) clear=1;
    }
    *space=128-army-reserve;
    for (int i=0;i<m->n;i++) {
        RcRow *r=&m->rows[i];
        r->army_slot=-1;
        r->state=r->bank[0]?RC_BANK:s[0x87ce22+r->slot]?RC_COMPLETE:
            s[0x87d222+r->slot]?RC_PENDING:!clear?RC_LOCKED:!*space?RC_FULL:RC_READY;
        for (int j=0;j<128;j++) {
            if (j>=army && j<128-reserve) continue;
            unsigned char *u=rc_record(s,j);
            if (rc_owns(r,*(int *)(u+0x2e04))) {
                r->state=j<army?RC_OWNED:RC_RESERVE;
                r->army_slot=j;
                r->current_level=*(unsigned short *)(u+0x2dfc);
                break;
            }
        }
    }
    rc_filter(m);
    return 1;
}

typedef void *(*RcCreateUnit)(unsigned int,void *,unsigned int);
static int rc_join(RcList *m,RcRow *r,unsigned char *s,RcCreateUnit make) {
    int room;
    if (!rc_scan(m,s,&room) || !room || !r || r!=rc_selected(m) || r->state!=RC_READY) return 0;
    int old=*(short *)(s+0x5a7f9c);
    void *unit=make(r->id,NULL,r->level);
    if (!unit || unit!=rc_record(s,old) || *(short *)(s+0x5a7f9c)!=old+1 ||
        *(int *)(rc_record(s,old)+0x2e04)!=r->id ||
        *(unsigned short *)(rc_record(s,old)+0x2dfc)!=r->level) return 0;
    s[0x87ce22+r->slot]=s[0x87d222+r->slot]=s[0x87d622+r->slot]=1;
    return 1;
}
