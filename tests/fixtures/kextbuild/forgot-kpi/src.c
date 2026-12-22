// <wtl> project: kcabi | file: tests/fixtures/kextbuild/forgot-kpi/src.c | author: watchthelight </wtl>
// thread_call_allocate comes from com.apple.kpi.mach, which this Info.plist does not declare
extern int printf(const char *, ...);
extern void *thread_call_allocate(void (*)(void *, void *), void *);

int fixture_start(void)
{
    printf("fixture");
    return thread_call_allocate(0, 0) != 0;
}
