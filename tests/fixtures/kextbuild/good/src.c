// <wtl> project: kcabi | file: tests/fixtures/kextbuild/good/src.c | author: watchthelight </wtl>
// a kext that is fine: every import is a KPI that its Info.plist declares
extern int printf(const char *, ...);
extern void lck_mtx_lock(void *);
extern void *thread_call_allocate(void (*)(void *, void *), void *);

// the path of this file must not end up in the object: two checkouts give the same bytes
const char *fixture_where(void)
{
    return __FILE__;
}

// Lilu's headers read the build date; the object must not
const char *fixture_built(void)
{
    return __DATE__ " " __TIME__;
}

int fixture_start(void)
{
    printf("fixture");
    lck_mtx_lock(0);
    return thread_call_allocate(0, 0) != 0;
}
